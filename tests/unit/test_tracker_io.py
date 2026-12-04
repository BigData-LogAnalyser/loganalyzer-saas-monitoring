"""Lecture, états d'import et transports : fichiers temporaires et HTTP simulé."""
import codecs
import io
import json
from pathlib import Path
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError

import pytest

from tracker import import_state, logstash_client, result_reader, source_reader


@pytest.mark.parametrize('expected,indexed,rejected,complete,failure,status', [
    (None, 0, 0, False, False, 'EN_COURS'),
    (2, 2, 0, False, False, 'EN_COURS'),
    (2, 1, 0, True, False, 'EN_COURS'),
    (2, 2, 0, True, False, 'TERMINE'),
    (2, 1, 1, True, False, 'PARTIEL'),
    (2, 0, 2, True, False, 'ECHEC'),
    (0, 0, 0, True, False, 'ECHEC'),
    (2, 1, 0, False, True, 'ECHEC'),
])
def test_status_contract(expected, indexed, rejected, complete, failure, status):
    assert import_state.determine_status(
        expected_count=expected, indexed_count=indexed, rejected_count=rejected,
        reading_complete=complete, technical_failure=failure,
    ) == status


@pytest.mark.parametrize('field,value', [
    ('expected_count', -1), ('expected_count', True), ('expected_count', '1'),
    ('indexed_count', -1), ('indexed_count', True), ('indexed_count', '1'),
    ('rejected_count', -1), ('rejected_count', True), ('rejected_count', None),
])
def test_invalid_counters_are_rejected(field, value):
    args = dict(expected_count=2, indexed_count=1, rejected_count=0, reading_complete=True)
    args[field] = value
    with pytest.raises(ValueError):
        import_state.determine_status(**args)


def test_counts_cannot_exceed_expected():
    with pytest.raises(ValueError):
        import_state.determine_status(
            expected_count=1, indexed_count=1, rejected_count=1, reading_complete=True)


@pytest.mark.parametrize('extension', ['.json', '.jsonl', '.txt', '.csv'])
def test_source_keeps_physical_lines_and_empty_rows(tmp_path, extension):
    path = tmp_path / ('logs' + extension)
    header = (';'.join(source_reader.FIELDS) + '\r\n') if extension == '.csv' else ''
    path.write_bytes((header + 'first\t\r\n\r\nlast\t\n').encode())
    assert source_reader.inspect_source(path) == 3
    rows = list(source_reader.iter_source_lines(path))
    first = 2 if extension == '.csv' else 1
    assert rows == [{'source_line': first, 'raw': 'first\t'},
                    {'source_line': first + 1, 'raw': ''},
                    {'source_line': first + 2, 'raw': 'last\t'}]


@pytest.mark.parametrize('name,data,limit,code', [
    ('a.exe', b'x', 100, 'FILE_FORMAT'),
    ('a.jsonl', b'', 100, 'FILE_EMPTY'),
    ('a.jsonl', b'xxx', 2, 'FILE_SIZE'),
    ('a.jsonl', codecs.BOM_UTF8 + b'{}', 100, 'FILE_ENCODING'),
    ('a.jsonl', b'{}\n\xff\n', 100, 'FILE_ENCODING'),
    ('a.csv', b'wrong;header\n', 100, 'CSV_HEADER'),
    ('a.csv', (';'.join(source_reader.FIELDS) + '\n').encode(), 1000, 'FILE_EMPTY'),
])
def test_source_invalid_file(tmp_path, name, data, limit, code):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(source_reader.SourceFileError) as error:
        source_reader.inspect_source(path, max_bytes=limit)
    assert error.value.code == code


def rejection(**changes):
    return dict(upload_id='test-import', source_line=1, raw='{}', failure_kind='data',
                errors=[{'code': 'INVALID_VALUE', 'message': 'test invalid'}], **changes)


def test_rejections_are_scoped_deduplicated_and_partial_write_ignored(tmp_path):
    path = tmp_path / 'rejections.jsonl'
    assert result_reader.read_rejections(path, 'test-import') == {}
    row = rejection()
    other = dict(row, upload_id='other-import')
    path.write_bytes(('\n'.join(map(json.dumps, [other, row, row])) + '\n{"partial":').encode())
    assert result_reader.read_rejections(path, 'test-import') == {1: row}


@pytest.mark.parametrize('change', [
    {'source_line': 0}, {'source_line': True}, {'failure_kind': 'unknown'},
    {'raw': None}, {'errors': []}, {'errors': 'invalid'},
    {'errors': [None]}, {'errors': [{'code': 1, 'message': 'x'}]},
    {'errors': [{'code': 'x', 'message': None}]},
])
def test_incomplete_rejection_is_not_silently_counted(tmp_path, change):
    path = tmp_path / 'reject.jsonl'
    path.write_text(json.dumps(dict(rejection(), **change)) + '\n')
    with pytest.raises(result_reader.ResultReadError):
        result_reader.read_rejections(path, 'test-import')


@pytest.mark.parametrize('content', ['not-json\n', '[]\n'])
def test_unreadable_rejection(tmp_path, content):
    path = tmp_path / 'reject.jsonl'
    path.write_text(content)
    with pytest.raises(result_reader.ResultReadError):
        result_reader.read_rejections(path, 'test-import')


def test_contradictory_rejections(tmp_path):
    path = tmp_path / 'reject.jsonl'
    path.write_text(json.dumps(rejection()) + '\n' + json.dumps(dict(rejection(), raw='changed')) + '\n')
    with pytest.raises(result_reader.ResultReadError):
        result_reader.read_rejections(path, 'test-import')


def indexed_response(numbers):
    hits = [{'_id': f'test-import:{n}', '_source': {
        'event': {'id': f'test-import:{n}'},
        'loganalyzer': {'upload_id': 'test-import', 'source_line': n},
    }} for n in numbers]
    return {'timed_out': False, '_shards': {'failed': 0},
            'hits': {'total': {'relation': 'eq', 'value': len(hits)}, 'hits': hits}}


def test_indexed_confirmation_batches_and_exact_identity(monkeypatch):
    calls = []

    def search(url, body):
        calls.append(body)
        ids = body['query']['bool']['filter'][1]['terms']['event.id']
        return indexed_response([int(value.split(':')[-1]) for value in ids])
    monkeypatch.setattr(result_reader, 'search_results', search)
    assert result_reader.read_indexed_lines('http://ci-es', 'test-import', range(1, 502)) == set(range(1, 502))
    assert len(calls) == 2
    assert calls[0]['query']['bool']['filter'][0] == {'term': {'loganalyzer.upload_id': 'test-import'}}


@pytest.mark.parametrize('kind', [
    'timeout', 'shards', 'approximate', 'count', 'too-many', 'wrong-id',
    'wrong-upload', 'wrong-line', 'boolean-line', 'missing', 'duplicate',
])
def test_bad_indexed_confirmation_rejected(monkeypatch, kind):
    data = indexed_response([1])
    if kind == 'timeout':
        data['timed_out'] = True
    elif kind == 'shards':
        data['_shards']['failed'] = 1
    elif kind == 'approximate':
        data['hits']['total']['relation'] = 'gte'
    elif kind == 'count':
        data['hits']['total']['value'] = 2
    elif kind == 'too-many':
        data = indexed_response([1, 2, 3])
    elif kind == 'wrong-id':
        data['hits']['hits'][0]['_id'] = 'wrong'
    elif kind == 'wrong-upload':
        data['hits']['hits'][0]['_source']['loganalyzer']['upload_id'] = 'other'
    elif kind == 'wrong-line':
        data['hits']['hits'][0]['_source']['loganalyzer']['source_line'] = 2
    elif kind == 'boolean-line':
        data['hits']['hits'][0]['_source']['loganalyzer']['source_line'] = True
    elif kind == 'missing':
        del data['hits']
    elif kind == 'duplicate':
        data = indexed_response([1, 1])
    monkeypatch.setattr(result_reader, 'search_results', lambda *a: data)
    with pytest.raises(result_reader.ResultReadError):
        result_reader.read_indexed_lines('http://ci-es', 'test-import', [1, 2])


def test_logstash_envelope_and_plain_ack(monkeypatch):
    doc = {'upload_id': 'test-import', 'original_filename': 'logs.jsonl'}
    row = {'raw': '{"message":"échec"}', 'source_line': 2}
    path = Path('/test/confirmed/test-import/source.jsonl')
    envelope = logstash_client.build_envelope(doc, row, path)
    assert envelope == {'format': 'jsonl', 'raw': row['raw'], 'context': {
        'upload_id': 'test-import', 'source_line': 2,
        'original_filename': 'logs.jsonl', 'source_path': str(path)}}
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'ok'
    opener = MagicMock(return_value=response)
    monkeypatch.setattr(logstash_client, 'urlopen', opener)
    logstash_client.send_event(envelope, 'http://ci-logstash:8080', timeout=3)
    request = opener.call_args.args[0]
    assert json.loads(request.data) == envelope
    assert request.get_method() == 'POST'
    assert opener.call_args.kwargs['timeout'] == 3


@pytest.mark.parametrize('error,code', [
    (HTTPError('http://ci', 503, 'test', {}, None), 'LOGSTASH_HTTP'),
    (URLError('test unavailable'), 'LOGSTASH_UNAVAILABLE'),
    (TimeoutError('test timeout'), 'LOGSTASH_UNAVAILABLE'),
])
def test_logstash_transport_errors_are_not_data_rejections(monkeypatch, error, code):
    monkeypatch.setattr(logstash_client, 'urlopen', MagicMock(side_effect=error))
    with pytest.raises(logstash_client.ImportTransportError) as caught:
        logstash_client.send_event({'raw': 'test'})
    assert caught.value.code == code


def test_logstash_oversized_request_never_sent(monkeypatch):
    opener = MagicMock()
    monkeypatch.setattr(logstash_client, 'urlopen', opener)
    monkeypatch.setattr(logstash_client, 'MAX_REQUEST_BYTES', 1)
    with pytest.raises(logstash_client.ImportTransportError) as error:
        logstash_client.send_event({'raw': 'test'})
    assert error.value.code == 'LOGSTASH_REQUEST_SIZE'
    opener.assert_not_called()


def test_elasticsearch_http_request_and_invalid_response(monkeypatch):
    opener = MagicMock(return_value=io.BytesIO(b'{"hits":{}}'))
    monkeypatch.setattr(result_reader, 'urlopen', opener)
    assert result_reader.search_results('http://ci-es/', {'size': 0}) == {'hits': {}}
    request = opener.call_args.args[0]
    assert request.full_url == 'http://ci-es/loganalyzer-logs-*/_search?allow_no_indices=true'
    assert json.loads(request.data) == {'size': 0}
    opener.return_value = io.BytesIO(b'not-json')
    with pytest.raises(result_reader.ResultReadError):
        result_reader.search_results('http://ci-es', {})
    opener.side_effect = URLError('test unavailable')
    with pytest.raises(result_reader.ResultReadError):
        result_reader.search_results('http://ci-es', {})
