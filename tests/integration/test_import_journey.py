"""Parcours HTTP réel ; exécuter exclusivement dans la stack Compose CI."""
import csv
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from elasticsearch import Elasticsearch
from pymongo import MongoClient
import pytest
from redis import Redis

from checks.validate_ingestion import ValidationSuite


pytestmark = pytest.mark.integration
API = 'http://webapp:8000'


def request(path, *, method='GET', data=None, query=None, csv_response=False):
    if query:
        path += '?' + urlencode(query)
    payload = None if data is None else json.dumps(data).encode()
    req = Request(API + path, data=payload, method=method, headers={'Content-Type': 'application/json'})
    try:
        response = urlopen(req, timeout=60)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read()
        body = raw if csv_response else json.loads(raw)
        return response.status, body, response.headers


@pytest.fixture(scope='session')
def dataset():
    if os.environ.get('CI_ISOLATED_RUN') != '1' or not os.environ.get('CI_RUN_ID'):
        pytest.skip('Services CI isolés requis : python3 checks/run_ci_integration.py')
    assert os.environ.get('MONGODB_DATABASE') == 'loganalyzer_ci'
    redis = Redis(host='redis', port=6379, decode_responses=True, socket_timeout=5)
    mongo = MongoClient('mongodb', 27017, serverSelectionTimeoutMS=5000)
    try:
        assert redis.get('loganalyzer:ci:run') == os.environ['CI_RUN_ID'], 'Marqueur Redis CI absent.'
        database = mongo['loganalyzer_ci']
        assert database.ci_metadata.find_one({'_id': 'run'})['run_id'] == os.environ['CI_RUN_ID']
        args = SimpleNamespace(api_url=API, samples='/suite/samples', output='/reports/ingestion', timeout=180)
        suite = ValidationSuite(args, database)
        assert suite.run() == 0, 'Échec ingestion : consulter /reports/ingestion/bilan-*.json.'
        yield suite, database
    finally:
        redis.close()
        mongo.close()


def valid_cases(suite):
    return [case for case in suite.report['cases'] if case['name'].startswith('valide-')]


def test_ingestion_existing_reference_scenarios(dataset):
    suite, _ = dataset
    assert suite.report['passed'] == 12
    assert suite.report['failed'] == 0
    assert {case['name'] for case in valid_cases(suite)} == {'valide-csv', 'valide-jsonl', 'valide-txt'}


def test_search_detail_export_and_history(dataset):
    suite, database = dataset
    histories = []
    expected_messages = [json.loads(line)['message'] for line in Path(
        '/suite/samples/valides/logs.jsonl').read_text().splitlines()]
    for case in valid_cases(suite):
        upload_id = case['upload_id']
        status, data, _ = request('/api/v1/logs', query={'upload_id': upload_id})
        assert status == 200 and data['total'] == 4
        items = data['items']
        assert len(items) == 4
        assert sorted(item['document']['message'] for item in items) == sorted(expected_messages)
        assert all(item['document']['loganalyzer']['upload_id'] == upload_id for item in items)
        assert data['history']['recorded'] is True
        histories.append(data['history']['id'])
        for item in items:
            status, detail, _ = request('/api/v1/logs/' + quote(item['id'], safe=''), query={'index': item['index']})
            assert status == 200 and detail['document'] == item['document']
        status, filtered, _ = request('/api/v1/logs', query={'upload_id': upload_id, 'level': 'ERROR'})
        assert status == 200 and filtered['total'] == 1
        assert filtered['items'][0]['document']['service']['name'] == 'report-service'
        status, raw, headers = request('/api/v1/logs/export', query={'upload_id': upload_id}, csv_response=True)
        assert status == 200 and raw.startswith(b'\xef\xbb\xbf')
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig')), delimiter=';'))
        assert len(rows) == 4 and headers['X-Export-Count'] == '4'
        assert {row['_id'] for row in rows} == {item['id'] for item in items}
        assert sorted(row['message'] for row in rows) == sorted(expected_messages)
    status, history, _ = request('/api/v1/search-history')
    assert status == 200
    for history_id in histories:
        row = next(item for item in history['items'] if item['id'] == history_id)
        assert row['result_count'] == 4
        stored = database.search_history.find_one({'_id': history_id})
        assert stored['criteria'] == row['criteria']
        assert stored['criteria']['upload_id'] in {case['upload_id'] for case in valid_cases(suite)}


def test_file_list_matches_confirmed_imports(dataset):
    suite, _ = dataset
    status, data, _ = request('/api/v1/files')
    assert status == 200 and data['total'] == 4
    expected = {case['upload_id']: case for case in suite.report['cases'] if 'upload_id' in case}
    assert {row['upload_id'] for row in data['items']} == set(expected)
    for row in data['items']:
        case = expected[row['upload_id']]
        assert row['status'] == case['import_record']['status']
        assert row['indexed_count'] == case['import_record']['indexed_count']
        assert row['rejected_count'] == case['import_record']['rejected_count']


def test_activity_statistics(dataset):
    _, database = dataset
    status, files, _ = request('/api/v1/files/statistics', query={'status': 'PARTIEL', 'page': 2})
    assert status == 200
    assert files['formats'] == [{'_id': 'JSON / JSONL', 'count': 1, 'indexed': 10, 'rejected': 2}]
    assert files['statuses'] == [{'_id': 'PARTIEL', 'count': 1}]
    status, empty, _ = request('/api/v1/files/statistics', query={'filename': 'zz-no-match-zz'})
    assert status == 200 and empty == {'formats': [], 'statuses': []}
    for upload_id in (valid_cases(dataset[0])[0]['upload_id'], str(uuid4())):
        assert request('/api/v1/logs', query={'upload_id': upload_id})[0] == 200
    status, history, _ = request('/api/v1/search-history/statistics')
    assert status == 200
    days = history['days']
    assert sum(row['count'] for row in days) == database.search_history.count_documents({})
    assert sum(row['empty'] for row in days) == database.search_history.count_documents({'result_count': 0})
    positive = database.search_history.count_documents({'result_count': {'$gt': 0}})
    assert sum(row['with_results'] for row in days) == positive


def test_dashboard_reference_and_real_redis_cache(dataset):
    suite, _ = dataset
    query = {'start': '2026-11-04T00:00:00Z', 'end': '2026-11-05T00:00:00Z'}
    status, data, headers = request('/api/v1/stats', query=query)
    assert status == 200 and headers['X-Cache'] == 'MISS'
    # Trois imports de 4 références + les 10 événements valides du fichier mixte.
    assert data['cards']['total_logs'] == 22
    assert data['cards']['imported_files'] == 4
    assert data['cards']['error_logs'] == 3
    assert data['cards']['critical_logs'] == 0
    assert data['saas']['active_users'] == 2
    assert data['saas']['active_users_exact'] is True
    assert data['saas']['slow_sql']['execution_count'] == 3
    assert all(row['duration_ms'] == 1200 for row in data['saas']['slow_sql']['slowest'])
    assert data['saas']['http_latency_by_endpoint'] == [
        {'endpoint': '/api/tasks', 'request_count': 13, 'average_ms': 125}]
    assert all(row['error_rate_percent'] == 0 for row in data['saas']['http_5xx_by_service'])
    assert data['saas']['feature_usage'] == [{'feature': 'tasks', 'usage_count': 3}]
    assert data['duration_unit'] == 'ms' and data['period_bounds'] == '[start,end)'
    status, cached, headers = request('/api/v1/stats', query=query)
    assert status == 200 and headers['X-Cache'] == 'HIT'
    assert cached == data
    status, empty, _ = request('/api/v1/stats', query={**query, 'organization': 'CI-NO-SUCH-ORG'})
    assert status == 200 and empty['overview']['period_total'] == 0
    assert empty['saas']['active_users'] == 0


def test_cancellation_and_http_errors(dataset):
    suite, database = dataset
    boundary = 'ci-' + uuid4().hex
    raw = Path('/suite/samples/valides/logs.jsonl').read_bytes()
    payload = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
               'filename="ci-cancel.jsonl"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    payload += raw + f'\r\n--{boundary}--\r\n'.encode()
    status, preview = suite.api('/api/imports/preview', payload, 'multipart/form-data; boundary=' + boundary)
    assert status == 201
    upload_id = preview['upload_id']
    status, result = suite.api(f'/api/imports/{upload_id}/cancel', b'')
    assert status == 200 and result['action'] == 'ANNULE'
    status, result = suite.api(f'/api/imports/{upload_id}/confirm', b'')
    assert status == 404
    assert database.imports.find_one({'_id': upload_id}) is None
    assert not (Path('/app/uploads/drafts') / upload_id).exists()
    for path in ['/api/v1/logs?level=BAD', '/api/v1/stats?service=BAD', '/api/v1/files?page=0']:
        assert request(path)[0] == 400
    assert request('/api/v1/logs/ci-no-such-log')[0] == 404
    status, empty, _ = request('/api/v1/logs', query={'upload_id': str(uuid4())})
    assert status == 200 and empty['total'] == 0


def test_general_search_compound_words(dataset):
    suite, _ = dataset
    case = valid_cases(suite)[0]
    upload_id = case['upload_id']
    # Le jeu de référence contient REPORT_TIMEOUT dans un seul des quatre logs.
    for query, total in [('timout', 1), ('REPORT_TIMEOUT', 1), ('zzzzzzzzzz', 0)]:
        status, data, _ = request('/api/v1/logs', query={'general': query, 'upload_id': upload_id})
        assert status == 200 and data['total'] == total
        if total:
            assert data['items'][0]['document']['error']['code'] == 'REPORT_TIMEOUT'

    # Tester le cas de la démo via l'API sur deux événements isolés par upload_id.
    fixture_id = str(uuid4())
    index = 'loganalyzer-logs-2099.12.31'
    with Elasticsearch([{'scheme': 'http', 'host': 'elasticsearch', 'port': 9200}]) as es:
        for phase in ('session_ended', 'request_ended'):
            es.index(index=index, id=fixture_id + phase, refresh='wait_for', document={
                '@timestamp': '2099-12-31T12:00:00Z',
                'event': {'id': fixture_id + phase},
                'message': 'Simulation SaaS : ' + phase,
                'loganalyzer': {'upload_id': fixture_id},
            })
    for query in ('sesson', 'session', 'session_ended', 'sesson SaaS'):
        status, data, _ = request('/api/v1/logs', query={'general': query, 'upload_id': fixture_id})
        assert status == 200 and data['total'] == 1
        assert data['items'][0]['document']['message'] == 'Simulation SaaS : session_ended'
