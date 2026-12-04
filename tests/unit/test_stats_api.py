"""KPI : formules, unités, périodes, agrégations paginées et route HTTP réelle."""
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from flask import Flask
from pymongo.errors import PyMongoError
from werkzeug.datastructures import MultiDict

from app import stats
from app.search import InvalidFilter


NOW = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)


def group_page(buckets, after=None):
    page = {'buckets': buckets}
    if after is not None:
        page['after_key'] = after
    return {'aggregations': {'groups': page}}


def dashboard_responses():
    """Réponses ES identifiées : les calculs applicatifs ne sont pas simulés."""
    return [
        {'hits': {'total': {'value': 40}}, 'aggregations': {
            'today': {'doc_count': 12}, 'errors': {'doc_count': 3},
            'slow_sql': {'doc_count': 1, 'executions': {'hits': {'hits': [{
                '_id': 'sql-1', '_index': 'loganalyzer-logs-2026.11.04',
                '_source': {'event': {'duration': 1200000000},
                            'saas': {'database': {'query_name': 'list_tasks'}}},
            }]}}},
        }},
        group_page([{'key': {'endpoint': '/api/tasks'}, 'doc_count': 4,
                     'duration': {'value': 125000000}}]),
        group_page([{'key': {'service': 'task-service'}, 'doc_count': 4,
                     'errors': {'doc_count': 1}}]),
        group_page([{'key': {'user': 'U1'}}, {'key': {'user': 'U2'}}]),
        group_page([{'key': {'feature': 'reports'}, 'doc_count': 1},
                    {'key': {'feature': 'tasks'}, 'doc_count': 5}]),
        {'hits': {'total': {'value': 12}}, 'aggregations': {
            'timeline': {'buckets': [{'key_as_string': '2026-11-04T10:00:00Z',
                                      'doc_count': 4}]},
            'levels': {'buckets': {level: {'doc_count': count} for level, count in
                                   [('INFO', 9), ('ERROR', 2), ('CRITICAL', 1)]}},
            'recent': {'hits': {'hits': [{
                '_id': 'recent-1', '_index': 'loganalyzer-logs-2026.11.04',
                '_source': {'message': 'Dernier événement'},
            }]}},
        }},
        group_page([{'key': {'service': 'z-service'}, 'doc_count': 1},
                    {'key': {'service': 'task-service'}, 'doc_count': 2}]),
    ]


@pytest.fixture
def stats_api(monkeypatch):
    monkeypatch.setenv('STATS_CACHE_TTL_SECONDS', '0')
    monkeypatch.setenv('SQL_SLOW_THRESHOLD_MS', '1000')
    app = Flask(__name__)
    app.config['TESTING'] = True
    backend = MagicMock()
    backend.__enter__.return_value = backend
    backend.search.side_effect = dashboard_responses()
    monkeypatch.setattr(stats, 'Elasticsearch', lambda *a, **kw: backend)
    mongo = MagicMock()
    mongo.__enter__.return_value = mongo
    mongo.__getitem__.return_value.imports.count_documents.return_value = 3
    stats.register_stats(app, lambda: mongo)
    return app.test_client(), backend, mongo


def test_default_period_and_tunis_day():
    params = stats.parse_stats_parameters(MultiDict(), NOW)
    assert params['end'] == '2026-11-04T12:00:00.000Z'
    assert params['start'] == '2026-11-03T12:00:00.000Z'
    backend = MagicMock()
    backend.search.side_effect = dashboard_responses()
    data = stats.collect_stats(backend, params, NOW, 1000)
    assert data['today'] == {
        'date': '2026-11-04', 'start': '2026-11-03T23:00:00.000Z',
        'end': '2026-11-04T23:00:00.000Z',
    }


@pytest.mark.parametrize('values,field', [
    ([('x', '1')], 'x'), ([('service', 'a'), ('service', 'b')], 'service'),
    ([('service', 'Task Service')], 'service'),
    ([('organization', 'x' * 129)], 'organization'),
    ([('organization', 'bad\nvalue')], 'organization'),
    ([('organization', 'bad\x7fvalue')], 'organization'),
    ([('start', '2026-11-04T12:00:00Z'), ('end', '2026-11-04T12:00:00Z')], 'end'),
])
def test_invalid_stats_parameters(values, field):
    with pytest.raises(InvalidFilter) as error:
        stats.parse_stats_parameters(MultiDict(values), NOW)
    assert error.value.field == field


def test_kpi_formulas_and_query_boundaries():
    backend = MagicMock()
    backend.search.side_effect = dashboard_responses()
    params = stats.parse_stats_parameters(MultiDict({
        'service': 'task-service', 'organization': 'ORG1',
        'start': '2026-11-04T10:00:00Z', 'end': '2026-11-04T11:00:00Z',
    }), NOW)
    data = stats.collect_stats(backend, params, NOW, 1000)
    assert data['cards'] == {
        'total_logs': 40, 'today_logs': 12, 'error_logs': 3, 'critical_logs': 1}
    saas = data['saas']
    assert saas['http_latency_by_endpoint'] == [
        {'endpoint': '/api/tasks', 'request_count': 4, 'average_ms': 125}]
    assert saas['http_5xx_by_service'][0]['error_rate_percent'] == 25
    assert saas['active_users'] == 2 and saas['active_users_exact'] is True
    assert saas['slow_sql']['slowest'][0]['duration_ms'] == 1200
    assert saas['feature_usage'][0] == {'feature': 'tasks', 'usage_count': 5}
    overview = data['overview']
    assert overview['period_total'] == 12
    assert overview['interval_seconds'] == 60
    assert overview['logs_over_time'][0]['count'] == 4
    assert overview['errors_by_service'][0]['service'] == 'task-service'
    assert overview['recent_events'][0]['message'] == 'Dernier événement'
    calls = backend.search.call_args_list
    common = calls[0].kwargs['query']['bool']['filter']
    assert {'term': {'organization.id': 'ORG1'}} in common
    assert {'term': {'service.name': 'task-service'}} in common
    period = calls[1].kwargs['query']['bool']['filter']
    assert {'range': {'@timestamp': {'gte': params['start'], 'lt': params['end']}}} in period
    slow = calls[0].kwargs['aggs']['slow_sql']['filter']['bool']['filter']
    assert {'range': {'event.duration': {'gt': 1000000000}}} in slow


def test_composite_pagination_visits_each_group():
    backend = MagicMock()
    backend.search.side_effect = [
        group_page([{'key': {'user': 'U1'}}], {'user': 'U1'}),
        group_page([{'key': {'user': 'U2'}}]),
    ]
    rows = list(stats.grouped(backend, 'ci-index', [], []))
    assert [row['key']['user'] for row in rows] == ['U1', 'U2']
    assert backend.search.call_args.kwargs['aggs']['groups']['composite']['after'] == {'user': 'U1'}


@pytest.mark.parametrize('kind', ['stuck', 'limit'])
def test_composite_pagination_cannot_loop_forever(monkeypatch, kind):
    backend = MagicMock()
    backend.search.return_value = group_page([{'key': {'user': 'U1'}}], {'user': 'U1'})
    if kind == 'limit':
        monkeypatch.setattr(stats, 'MAX_GROUP_PAGES', 1)
    with pytest.raises(RuntimeError):
        list(stats.grouped(backend, 'ci-index', [], []))


@pytest.mark.parametrize('failure', [{'timed_out': True}, {'_shards': {'failed': 1}}])
def test_incomplete_aggregation_is_rejected(failure):
    backend = MagicMock()
    backend.search.return_value = failure
    with pytest.raises(RuntimeError):
        stats.checked_search(backend, 'ci-index')


def test_stats_route_returns_sources_and_units(stats_api):
    client, backend, mongo = stats_api
    response = client.get('/api/v1/stats')
    assert response.status_code == 200
    assert response.json['cards']['imported_files'] == 3
    assert response.json['saas']['http_latency_by_endpoint'][0]['average_ms'] == 125
    assert response.json['duration_unit'] == 'ms'
    assert response.json['period_bounds'] == '[start,end)'
    assert response.json['timezone'] == 'Africa/Tunis'
    assert response.headers['Cache-Control'] == 'no-store'
    mongo.__getitem__.return_value.imports.count_documents.assert_called_once_with(
        {'confirmed_at': {'$type': 'date'}}, maxTimeMS=5000)


def test_stats_route_rejects_invalid_filters_before_sources(stats_api):
    client, backend, _ = stats_api
    response = client.get('/api/v1/stats?service=BAD')
    assert response.status_code == 400
    assert response.json['error']['field'] == 'service'
    backend.search.assert_not_called()


@pytest.mark.parametrize('source', ['elasticsearch', 'mongodb'])
def test_stats_route_reports_source_failure(stats_api, source):
    from elastic_transport import TransportError
    client, backend, mongo = stats_api
    if source == 'elasticsearch':
        backend.search.side_effect = TransportError('test unavailable')
    else:
        mongo.__getitem__.return_value.imports.count_documents.side_effect = PyMongoError('test unavailable')
    response = client.get('/api/v1/stats')
    assert response.status_code == 503
    assert response.json['error']['code'] == 'STATS_UNAVAILABLE'


def test_sql_threshold_configuration_is_validated(monkeypatch):
    monkeypatch.setenv('SQL_SLOW_THRESHOLD_MS', '-1')
    with pytest.raises(ValueError):
        stats.register_stats(Flask(__name__), MagicMock())
