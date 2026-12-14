"""Historique : critères conservés, pagination et panne MongoDB sans perte de recherche."""
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from flask import Flask
from pymongo.errors import PyMongoError
from werkzeug.datastructures import MultiDict

from app import search_history as history
from app.search import parse_parameters


@pytest.fixture
def history_api():
    app = Flask(__name__)
    app.config['TESTING'] = True
    mongo = MagicMock()
    mongo.__enter__.return_value = mongo
    collection = mongo.__getitem__.return_value.__getitem__.return_value
    factory = MagicMock(return_value=mongo)
    history.register_search_history(app, factory, lambda row: row)
    return app, app.test_client(), collection, factory


def test_first_page_recorded_with_exact_criteria(history_api):
    app, _, collection, _ = history_api
    params = parse_parameters(MultiDict({'q': 'échec', 'service': 'task-service'}))
    now = datetime(2026, 11, 4, tzinfo=timezone.utc)
    with app.app_context():
        result = history.record_search(params, 4, now)
    row = collection.insert_one.call_args.args[0]
    assert result == {'recorded': True, 'id': row['_id']}
    assert row['criteria']['q'] == 'échec'
    assert row['criteria']['service'] == 'task-service'
    assert 'page' not in row['criteria']
    assert row['result_count'] == 4 and row['executed_at'] == now


def test_pagination_not_recorded(history_api):
    app, _, collection, factory = history_api
    with app.app_context():
        result = history.record_search({'page': 2}, 4, datetime.now(timezone.utc))
    assert result == {'recorded': False, 'reason': 'pagination'}
    factory.assert_not_called()


def test_recording_failure_is_reported_without_raising(history_api):
    app, _, collection, _ = history_api
    collection.insert_one.side_effect = PyMongoError('test unavailable')
    with app.app_context():
        result = history.record_search(
            parse_parameters(MultiDict()), 4, datetime.now(timezone.utc))
    assert not result['recorded'] and result['reason'] == 'unavailable'


@pytest.mark.parametrize('query,field', [
    ('unknown=1', 'unknown'), ('page=1&page=2', 'page'), ('page=0', 'page'),
    ('page=1000001', 'page'), ('page=abc', 'page'), ('order=bad', 'order'),
    ('order=asc&order=desc', 'order'),
])
def test_history_invalid_filters(history_api, query, field):
    _, client, _, factory = history_api
    response = client.get('/api/v1/search-history?' + query)
    assert response.status_code == 400
    assert response.json['error']['field'] == field
    factory.assert_not_called()


@pytest.mark.parametrize('order,direction', [('asc', 1), ('desc', -1)])
def test_history_pagination(history_api, order, direction):
    _, client, collection, _ = history_api
    collection.count_documents.return_value = 41
    cursor = collection.find.return_value
    cursor.sort.return_value = cursor
    cursor.skip.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.max_time_ms.return_value = cursor
    cursor.__iter__.return_value = iter([{
        '_id': 'history-1', 'executed_at': '2026-11-04T00:00:00Z',
        'criteria': {'q': 'échec'}, 'result_count': 4,
    }])
    response = client.get('/api/v1/search-history?page=2&order=' + order)
    assert response.status_code == 200
    data = response.json
    assert data['total_pages'] == 3 and data['has_next'] and data['has_previous']
    assert data['items'][0]['id'] == 'history-1'
    assert data['scope'] == 'application'
    cursor.sort.assert_called_once_with([('executed_at', direction), ('_id', direction)])
    cursor.skip.assert_called_once_with(20)
    cursor.limit.assert_called_once_with(20)


def test_history_unavailable(history_api):
    _, client, collection, _ = history_api
    collection.count_documents.side_effect = PyMongoError('test unavailable')
    response = client.get('/api/v1/search-history')
    assert response.status_code == 503
    assert response.json['error']['code'] == 'HISTORY_UNAVAILABLE'


def test_statistics_use_all_recorded_days(history_api):
    _, client, collection, _ = history_api
    days = [{'_id': '2026-12-09', 'count': 3, 'empty': 1, 'with_results': 2}]
    collection.aggregate.return_value = iter(days)
    response = client.get('/api/v1/search-history/statistics')
    assert response.status_code == 200 and response.json == {'days': days}
    stages = collection.aggregate.call_args.args[0]
    assert stages[0]['$group']['_id']['$dateToString']['timezone'] == 'UTC'
    assert stages[-1] == {'$sort': {'_id': 1}}


def test_statistics_report_unavailable_history(history_api):
    _, client, collection, _ = history_api
    collection.aggregate.side_effect = PyMongoError('unavailable')
    response = client.get('/api/v1/search-history/statistics')
    assert response.status_code == 503 and response.json['error']['message']
