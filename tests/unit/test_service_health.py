"""Santé des services : interprétation, pannes et réponse HTTP du dashboard."""
import io
from unittest.mock import MagicMock
from urllib.error import HTTPError

from flask import Flask
import pytest

from app import service_health as health


@pytest.mark.parametrize('raw,valid', [
    (b'{"status":"green"}', True), (b'not-json', False), (b'x' * 262145, False),
])
def test_health_response_size_and_json(monkeypatch, raw, valid):
    response = MagicMock()
    response.__enter__.return_value.read.return_value = raw
    monkeypatch.setattr(health, 'urlopen', MagicMock(return_value=response))
    if valid:
        assert health.read_json('http://ci') == {'status': 'green'}
    else:
        with pytest.raises(ValueError):
            health.read_json('http://ci')


@pytest.mark.parametrize('state,expected', [
    ('green', 'available'), ('yellow', 'degraded'), ('red', 'unavailable'),
    ('other', 'unknown'),
])
def test_cluster_health_interpretation(monkeypatch, state, expected):
    reader = MagicMock(return_value={'status': state})
    monkeypatch.setattr(health, 'read_json', reader)
    monkeypatch.setenv('ELASTICSEARCH_URL', 'http://ci-es:9200/')
    assert health.check_elasticsearch()['status'] == expected
    reader.assert_called_once_with('http://ci-es:9200/_cluster/health')


def test_mongo_health_uses_ping(monkeypatch):
    constructor = MagicMock()
    monkeypatch.setattr(health, 'MongoClient', constructor)
    assert health.check_mongodb()['status'] == 'available'
    constructor.return_value.__enter__.return_value.admin.command.assert_called_once_with('ping')


@pytest.mark.parametrize('answer', [True, False, RuntimeError('test unavailable')])
def test_redis_connection_closed_on_success_or_failure(monkeypatch, answer):
    client = MagicMock()
    monkeypatch.setattr(health, 'Redis', lambda **kw: client)
    if isinstance(answer, Exception):
        client.ping.side_effect = answer
    else:
        client.ping.return_value = answer
    if answer is True:
        assert health.check_redis()['status'] == 'available'
    else:
        with pytest.raises(RuntimeError):
            health.check_redis()
    client.close.assert_called_once()


@pytest.mark.parametrize('data,expected', [
    ({'pipelines': {'main': {}}}, 'available'),
    ({'pipelines': {}}, 'degraded'), ({'pipelines': []}, 'degraded'),
])
def test_logstash_health_requires_main_pipeline(monkeypatch, data, expected):
    monkeypatch.setattr(health, 'read_json', lambda url: data)
    assert health.check_logstash()['status'] == expected


@pytest.mark.parametrize('level,expected', [
    ('available', 'available'), ('degraded', 'degraded'),
    ('unavailable', 'unavailable'), ('critical', 'unavailable'), ('other', 'unknown'),
])
def test_kibana_status_interpretation(monkeypatch, level, expected):
    monkeypatch.setattr(health, 'read_json', lambda url: {'status': {'overall': {'level': level}}})
    assert health.check_kibana()['status'] == expected


@pytest.mark.parametrize('code,raw,expected', [
    (503, b'{"status":{"overall":{"level":"degraded"}}}', 'degraded'),
    (401, b'{}', HTTPError), (503, b'x' * 262145, ValueError),
])
def test_kibana_error_response_handling(monkeypatch, code, raw, expected):
    error = HTTPError('http://ci', code, 'test error', {}, io.BytesIO(raw))
    monkeypatch.setattr(health, 'read_json', MagicMock(side_effect=error))
    if isinstance(expected, str):
        assert health.check_kibana()['status'] == expected
    else:
        with pytest.raises(expected):
            health.check_kibana()


def test_service_route_keeps_other_results_when_one_service_fails(monkeypatch):
    for name in ['elasticsearch', 'mongodb', 'redis', 'logstash', 'kibana']:
        monkeypatch.setattr(health, 'check_' + name, lambda: {'status': 'available', 'message': 'test ok'})
    monkeypatch.setattr(health, 'check_redis', MagicMock(side_effect=RuntimeError('test down')))
    app = Flask(__name__)
    health.register_service_health(app)
    response = app.test_client().get('/api/v1/services/status')
    assert response.status_code == 200
    values = {item['name']: item for item in response.json['services']}
    assert len(values) == 6
    assert values['Redis']['status'] == 'unavailable'
    assert values['Elasticsearch']['status'] == 'available'
    assert values['Webapp Flask']['status'] == 'available'
    assert response.headers['Cache-Control'] == 'no-store'
    assert values['Redis']['duration_ms'] >= 0
