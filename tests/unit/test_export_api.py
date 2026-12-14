"""CSV réel en mémoire : encodage, sécurité tableur et limites d'export."""
import csv
import io
from unittest.mock import MagicMock

import pytest
from flask import Flask

from app import log_export as export


@pytest.fixture
def export_api(monkeypatch):
    app = Flask(__name__)
    app.config['TESTING'] = True
    backend = MagicMock()
    backend.__enter__.return_value = backend
    monkeypatch.setattr(export, 'elasticsearch_client', lambda: backend)
    export.register_log_export(app)
    return app.test_client(), backend


def response_data(total=1):
    return {'hits': {'total': {'value': total}, 'hits': [{
        '_id': 'export-1', '_index': 'loganalyzer-logs-2026.11.04',
        '_source': {'message': '=1+1;échec\nseconde ligne',
                    'event': {'duration': 125000000},
                    'service': {'name': 'task-service'}},
    }] if total else []}}


@pytest.mark.parametrize('value,expected', [
    ('=1+1', "'=1+1"), (' +1', "' +1"), ('-cmd', "'-cmd"),
    ('@sum', "'@sum"), ('\ttext', "'\ttext"), ('\rtext', "'\rtext"),
    ('\ntext', "'\ntext"), ('normal', 'normal'), (125, 125), ('', ''),
])
def test_formula_protection(value, expected):
    assert export.csv_value(value) == expected


def test_export_roundtrip_preserves_columns_and_protects_formula(export_api):
    client, backend = export_api
    backend.search.return_value = response_data()
    response = client.get('/api/v1/logs/export?level=ERROR')
    assert response.status_code == 200
    assert response.data.startswith(b'\xef\xbb\xbf')
    rows = list(csv.DictReader(io.StringIO(response.data.decode('utf-8-sig')), delimiter=';'))
    assert len(rows) == 1
    assert rows[0]['message'] == "'=1+1;échec\nseconde ligne"
    assert rows[0]['event.duration'] == '125000000'
    assert rows[0]['error.message'] == ''
    assert rows[0]['_id'] == 'export-1'
    assert response.headers['X-Export-Count'] == '1'
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert 'attachment;' in response.headers['Content-Disposition']
    assert backend.search.call_args.kwargs['query']['bool']['filter'] == [
        {'term': {'log.level': 'ERROR'}}]


def test_empty_export_still_has_header(export_api):
    client, backend = export_api
    backend.search.return_value = response_data(0)
    response = client.get('/api/v1/logs/export')
    rows = list(csv.reader(io.StringIO(response.data.decode('utf-8-sig')), delimiter=';'))
    assert response.status_code == 200
    assert rows == [list(export.CSV_COLUMNS)]


@pytest.mark.parametrize('query', ['page=1', 'level=BAD', 'unknown=1'])
def test_invalid_export_does_not_search(export_api, query):
    client, backend = export_api
    assert client.get('/api/v1/logs/export?' + query).status_code == 400
    backend.search.assert_not_called()


@pytest.mark.parametrize('kind,status,code', [
    ('rows', 422, 'EXPORT_LIMIT'), ('bytes', 422, 'EXPORT_SIZE_LIMIT'),
    ('incomplete', 503, 'EXPORT_UNAVAILABLE'), ('timeout', 503, 'EXPORT_UNAVAILABLE'),
    ('shard', 503, 'EXPORT_UNAVAILABLE'), ('transport', 503, 'EXPORT_UNAVAILABLE'),
])
def test_export_limits_and_failures(export_api, monkeypatch, kind, status, code):
    from elastic_transport import TransportError
    client, backend = export_api
    data = response_data()
    if kind == 'rows':
        data['hits']['total']['value'] = export.EXPORT_MAX_ROWS + 1
    elif kind == 'bytes':
        monkeypatch.setattr(export, 'EXPORT_MAX_BYTES', 1)
    elif kind == 'incomplete':
        data['hits']['total']['value'] = 2
    elif kind == 'timeout':
        data['timed_out'] = True
    elif kind == 'shard':
        data['_shards'] = {'failed': 1}
    elif kind == 'transport':
        backend.search.side_effect = TransportError('test unavailable')
    backend.search.return_value = data
    response = client.get('/api/v1/logs/export')
    assert response.status_code == status
    assert response.json['error']['code'] == code
    assert response.headers['Cache-Control'] == 'no-store'


def test_nested_value_missing_or_wrong_type():
    assert export.document_value({'event': 'invalid'}, 'event.duration') == ''
    assert export.document_value({}, 'event.duration') == ''
