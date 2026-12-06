"""Préparation CI : refuser les données existantes avant toute installation."""
import io
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ci import bootstrap_integration as bootstrap


RUN_ID = 'a' * 32


@pytest.fixture
def isolated_env(monkeypatch):
    monkeypatch.setenv('CI_ISOLATED_RUN', '1')
    monkeypatch.setenv('CI_RUN_ID', RUN_ID)
    monkeypatch.setenv('MONGODB_DATABASE', 'loganalyzer_ci')


def test_run_marker_and_database_accepted(isolated_env):
    assert bootstrap.require_run() == RUN_ID


@pytest.mark.parametrize('name,value', [
    ('CI_ISOLATED_RUN', None), ('CI_ISOLATED_RUN', '0'),
    ('CI_RUN_ID', None), ('CI_RUN_ID', 'a' * 31),
    ('CI_RUN_ID', 'g' * 32), ('CI_RUN_ID', 'A' * 32),
    ('MONGODB_DATABASE', 'loganalyzer'), ('MONGODB_DATABASE', None),
])
def test_wrong_environment_refused_before_network(monkeypatch, isolated_env, name, value):
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)
    call = MagicMock()
    monkeypatch.setattr(bootstrap, 'call', call)
    with pytest.raises(RuntimeError):
        bootstrap.main()
    call.assert_not_called()


@pytest.mark.parametrize('payload,method', [(None, 'GET'), ({'key': 'value'}, 'PUT')])
def test_es_request_encodes_payload_and_closes_response(monkeypatch, payload, method):
    response = MagicMock()
    stream = io.BytesIO(b'{"acknowledged":true}')
    response.__enter__.return_value = stream
    opener = MagicMock(return_value=response)
    monkeypatch.setattr(bootstrap, 'urlopen', opener)
    assert bootstrap.call('/fixture', payload, method) == {'acknowledged': True}
    request = opener.call_args.args[0]
    assert request.full_url == bootstrap.ES + '/fixture'
    assert request.get_method() == method
    assert request.get_header('Content-type') == 'application/json'
    assert request.data == (None if payload is None else json.dumps(payload).encode())
    assert opener.call_args.kwargs == {'timeout': 20}
    response.__exit__.assert_called_once()


@pytest.fixture
def fake_services(monkeypatch, isolated_env):
    mongo = MagicMock()
    database = mongo.__enter__.return_value.__getitem__.return_value
    database.imports.count_documents.return_value = 0
    database.search_history.count_documents.return_value = 0
    database.ci_metadata.find_one.return_value = None
    mongo_factory = MagicMock(return_value=mongo)
    monkeypatch.setattr(bootstrap, 'MongoClient', mongo_factory)
    redis = MagicMock()
    redis.set.return_value = True
    redis_factory = MagicMock(return_value=redis)
    monkeypatch.setattr(bootstrap, 'Redis', redis_factory)
    call = MagicMock(side_effect=[{'cluster_name': 'loganalyzer-ci'}, [],
                                  {'acknowledged': True}, {'acknowledged': True}])
    monkeypatch.setattr(bootstrap, 'call', call)
    # Données de configuration réelles du dépôt, aucun appel aux services réels.
    monkeypatch.chdir(Path(__file__).resolve().parents[2])
    return call, mongo_factory, database, redis_factory, redis


def test_empty_stack_installs_expected_configs_then_records_markers(fake_services, capsys):
    call, mongo_factory, database, redis_factory, redis = fake_services
    bootstrap.main()
    mongo_factory.assert_called_once_with('mongodb', 27017, serverSelectionTimeoutMS=5000)
    database.imports.count_documents.assert_called_once_with({})
    database.search_history.count_documents.assert_called_once_with({})
    database.ci_metadata.insert_one.assert_called_once_with({'_id': 'run', 'run_id': RUN_ID})
    operations = call.call_args_list
    assert operations[0].args == ('/',)
    assert operations[1].args == ('/_cat/indices?format=json&h=index',)
    for operation, endpoint, path in [
        (operations[2], '/_ingest/pipeline/loganalyzer-ingested-v1',
         'elasticsearch/pipelines/loganalyzer-ingested.json'),
        (operations[3], '/_index_template/loganalyzer-logs-v1',
         'elasticsearch/templates/loganalyzer-logs.json'),
    ]:
        assert operation.args == (endpoint, json.loads(Path(path).read_text()), 'PUT')
    redis_factory.assert_called_once_with(host='redis', port=6379, socket_timeout=5, decode_responses=True)
    redis.set.assert_called_once_with(bootstrap.MARKER, RUN_ID, nx=True)
    redis.close.assert_called_once()
    assert 'bases CI vides vérifiées' in capsys.readouterr().out


@pytest.mark.parametrize('stage', ['cluster', 'index', 'imports', 'history', 'metadata'])
def test_existing_data_prevents_installation_and_markers(fake_services, stage):
    call, mongo_factory, database, redis_factory, redis = fake_services
    if stage == 'cluster':
        call.side_effect = [{'cluster_name': 'production'}]
    elif stage == 'index':
        call.side_effect = [{'cluster_name': 'loganalyzer-ci'}, [{'index': 'loganalyzer-logs-2026.12.06'}]]
    elif stage == 'imports':
        database.imports.count_documents.return_value = 1
    elif stage == 'history':
        database.search_history.count_documents.return_value = 1
    else:
        database.ci_metadata.find_one.return_value = {'_id': 'run'}
    with pytest.raises(RuntimeError):
        bootstrap.main()
    assert all(len(operation.args) == 1 for operation in call.call_args_list)
    database.ci_metadata.insert_one.assert_not_called()
    redis_factory.assert_not_called()
    if stage in {'cluster', 'index'}:
        mongo_factory.assert_not_called()


@pytest.mark.parametrize('index', [0, 1])
def test_es_installation_must_be_acknowledged_before_recording_run(fake_services, index):
    call, _, database, redis_factory, _ = fake_services
    replies = [{'cluster_name': 'loganalyzer-ci'}, [], {'acknowledged': True}, {'acknowledged': True}]
    replies[2 + index] = {'acknowledged': False}
    call.side_effect = replies
    with pytest.raises(RuntimeError, match='Installation Elasticsearch non confirmée'):
        bootstrap.main()
    database.ci_metadata.insert_one.assert_not_called()
    redis_factory.assert_not_called()


@pytest.mark.parametrize('failure', [False, RuntimeError('Redis unavailable')])
def test_redis_marker_collision_or_outage_closes_connection(fake_services, failure):
    _, _, _, _, redis = fake_services
    if isinstance(failure, Exception):
        redis.set.side_effect = failure
    else:
        redis.set.return_value = failure
    with pytest.raises(RuntimeError):
        bootstrap.main()
    redis.close.assert_called_once()
