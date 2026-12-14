"""Contrats de recherche et de détail ; Elasticsearch simulé, routes réelles."""
from unittest.mock import MagicMock

import pytest
from flask import Flask
from werkzeug.datastructures import MultiDict

from app import log_actions, search


@pytest.fixture
def search_api(monkeypatch):
    app = Flask(__name__)
    app.config['TESTING'] = True
    backend = MagicMock()
    backend.__enter__.return_value = backend
    monkeypatch.setattr(search, 'Elasticsearch', lambda *a, **kw: backend)
    monkeypatch.setattr(log_actions, 'elasticsearch_client', lambda: backend)
    history = MagicMock(return_value={'recorded': True, 'id': 'history-1'})
    monkeypatch.setattr(search, 'record_search', history)
    search.register_search(app)
    log_actions.register_log_actions(app)
    return app.test_client(), backend, history


def result(total=1):
    return {'hits': {'total': {'value': total}, 'hits': [{
        '_id': 'test-1', '_index': 'loganalyzer-logs-2026.11.04',
        '_source': {'message': 'Échec identifié', 'log': {'level': 'ERROR'}},
    }] if total else []}}


@pytest.mark.parametrize('query,field', [
    ('unknown=1', 'unknown'), ('page=1&page=2', 'page'),
    ('page=0', 'page'), ('page=201', 'page'), ('page=1000', 'page'),
    ('sort=message', 'sort'), ('order=random', 'order'),
    ('level=WARN', 'level'), ('service=Task', 'service'),
    ('upload_id=bad', 'upload_id'), ('q=' + 'x' * 501, 'q'),
    ('general=' + 'x' * 501, 'general'),
    ('general=' + '+'.join(['word'] * 11), 'general'),
    ('start=2026-02-30T10:00:00Z', 'start'),
    ('start=2026-01-01', 'start'),
    ('start=2026-01-01T10:00:00%2B15:00', 'start'),
    ('start=2026-02-02T00:00:00Z&end=2026-02-01T00:00:00Z', 'end'),
])
def test_invalid_search_does_not_contact_sources(search_api, query, field):
    client, backend, history = search_api
    response = client.get('/api/v1/logs?' + query)
    assert response.status_code == 400
    assert response.json['error']['field'] == field
    backend.search.assert_not_called()
    history.assert_not_called()


def test_search_filters_pagination_and_history(search_api):
    client, backend, history = search_api
    backend.search.return_value = result(10001)
    response = client.get('/api/v1/logs', query_string={
        'q': 'échec', 'general': 'task', 'level': 'ERROR',
        'service': 'task-service', 'sort': 'service', 'order': 'asc',
        'page': '2', 'start': '2026-11-04T11:00:00+01:00',
        'end': '2026-11-05T00:00:00Z',
        'upload_id': 'BF81E3E8-3DC0-4AA1-9F53-B0C42FE6828C',
    })
    assert response.status_code == 200
    data = response.json
    assert data['total_pages'] == 201 and data['accessible_pages'] == 200
    assert data['pagination_limited'] and data['has_previous'] and data['has_next']
    assert data['items'][0]['id'] == 'test-1'
    assert data['filters']['start'] == '2026-11-04T10:00:00.000Z'
    assert data['filters']['upload_id'].startswith('bf81')
    call = backend.search.call_args.kwargs
    assert call['from_'] == 50 and call['size'] == 50
    assert call['sort'] == [
        {'service.name': {'order': 'asc'}},
        {'@timestamp': {'order': 'desc'}}, {'event.id': {'order': 'asc'}},
    ]
    filters = call['query']['bool']['filter']
    assert {'term': {'log.level': 'ERROR'}} in filters
    assert {'term': {'service.name': 'task-service'}} in filters
    assert len(call['query']['bool']['must']) == 2
    history.assert_called_once()
    assert history.call_args.args[1] == 10001
    assert response.headers['Cache-Control'] == 'no-store'


def test_empty_search(search_api):
    client, backend, _ = search_api
    backend.search.return_value = result(0)
    response = client.get('/api/v1/logs')
    assert response.status_code == 200
    assert response.json['items'] == []
    assert response.json['total_pages'] == 0
    assert not response.json['has_next']


def test_general_search_treats_wildcards_as_literals():
    query = search.build_general_query(r'a*b c?d e\f')
    values = [term['bool']['should'][0]['wildcard']
              ['loganalyzer.search_values']['value']
              for term in query['bool']['must']]
    assert values == [r'*a\*b*', r'*c\?d*', r'*e\\f*']


@pytest.mark.parametrize('failure', ['timeout', 'shard', 'transport'])
def test_search_failure_never_records_success(search_api, failure):
    from elastic_transport import TransportError
    client, backend, history = search_api
    if failure == 'transport':
        backend.search.side_effect = TransportError('test unavailable')
    else:
        backend.search.return_value = dict(
            result(), **({'timed_out': True} if failure == 'timeout'
                         else {'_shards': {'failed': 1}}))
    response = client.get('/api/v1/logs')
    assert response.status_code == 503
    assert response.json['error']['code'] == 'SEARCH_UNAVAILABLE'
    history.assert_not_called()


@pytest.mark.parametrize('suffix,status,code', [
    ('?other=1', 400, 'INVALID_PARAMETER'),
    ('?index=a&index=b', 400, 'INVALID_PARAMETER'),
    ('?index=other-index', 400, 'INVALID_PARAMETER'),
])
def test_detail_rejects_invalid_index(search_api, suffix, status, code):
    client, backend, _ = search_api
    response = client.get('/api/v1/logs/test-1' + suffix)
    assert response.status_code == status
    assert response.json['error']['code'] == code
    backend.search.assert_not_called()


@pytest.mark.parametrize('total,status,code', [
    (0, 404, 'LOG_NOT_FOUND'), (2, 409, 'AMBIGUOUS_LOG'), (1, 200, None),
])
def test_detail_presence_and_ambiguity(search_api, total, status, code):
    client, backend, _ = search_api
    backend.search.return_value = result(total)
    response = client.get('/api/v1/logs/test-1?index=loganalyzer-logs-2026.11.04')
    assert response.status_code == status
    if code:
        assert response.json['error']['code'] == code
    else:
        assert response.json['document']['message'] == 'Échec identifié'
    assert backend.search.call_args.kwargs['query'] == {'ids': {'values': ['test-1']}}


def test_detail_unavailable_and_oversized_id(search_api):
    client, backend, _ = search_api
    assert client.get('/api/v1/logs/' + 'x' * 201).status_code == 404
    backend.search.assert_not_called()
    backend.search.return_value = {'timed_out': True}
    response = client.get('/api/v1/logs/test-1')
    assert response.status_code == 503
    assert response.json['error']['code'] == 'DETAIL_UNAVAILABLE'


def test_elasticsearch_factory_uses_configured_url(monkeypatch):
    constructor = MagicMock()
    monkeypatch.setenv('ELASTICSEARCH_URL', 'http://ci-elasticsearch:9200')
    monkeypatch.setattr(log_actions, 'Elasticsearch', constructor)
    log_actions.elasticsearch_client()
    constructor.assert_called_once_with(
        'http://ci-elasticsearch:9200', request_timeout=10, max_retries=0)


def test_defaults_for_search():
    params = search.parse_parameters(MultiDict())
    assert params['page'] == 1 and params['sort'] == 'date'
    assert search.build_query(params) == {'bool': {'must': [], 'filter': []}}
