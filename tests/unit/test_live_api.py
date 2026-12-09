"""Routes live et logique de diffusion ; sockets, Kafka et Redis simulés, aucun réseau."""
from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from flask import Flask
import pytest
from redis.exceptions import RedisError
from simple_websocket import ConnectionClosed

from app import live


@pytest.fixture
def live_api(monkeypatch):
    handlers = {}

    class Sock:
        def __init__(self, app):
            pass

        def route(self, url):
            def register(function):
                handlers[url] = function
                return function
            return register
    monkeypatch.setattr(live, 'Sock', Sock)
    app = Flask(__name__)
    app.config['TESTING'] = True
    backend = MagicMock()
    backend.hgetall.return_value = {'status': 'finished', 'metrics': '{}'}
    backend.exists.return_value = True
    backend.eval.return_value = 1
    backend.zcard.return_value = 1
    monkeypatch.setattr(live, 'client', lambda: backend)
    live.register_live(app)
    return app, app.test_client(), backend, handlers['/ws/live']


@pytest.fixture
def reader(monkeypatch):
    consumer = MagicMock()
    consumer.beginning_offsets.return_value = {live.PARTITION: 10}
    consumer.end_offsets.return_value = {live.PARTITION: 21}
    consumer.poll.return_value = {}
    monkeypatch.setattr(live, 'kafka_reader', lambda: consumer)
    return consumer


def test_live_status_and_stop(live_api):
    _, client, backend, _ = live_api
    response = client.get('/api/v1/live/status')
    assert response.status_code == 200
    assert response.json['worker_available'] is True
    assert response.json['viewers'] == 1
    response = client.post('/api/v1/live/stop')
    assert response.status_code == 202
    backend.hset.assert_called_once_with(live.STATE, 'stop_requested', '1')
    assert response.headers['Cache-Control'] == 'no-store'


@pytest.mark.parametrize('path', ['/api/v1/live/start', '/api/v1/live/stop'])
def test_live_commands_refuse_other_origin(live_api, path):
    _, client, backend, _ = live_api
    response = client.post(path, json={}, headers={'Origin': 'https://other.example'})
    assert response.status_code == 403
    backend.eval.assert_not_called()
    backend.hset.assert_not_called()


@pytest.mark.parametrize('body', [
    [], None, {'unknown': 1}, {'rate': True}, {'rate': 0}, {'rate': 21},
    {'duration': False}, {'duration': 9}, {'duration': 601}, {'scenario': 'pic'},
])
def test_invalid_start_never_contacts_redis(live_api, body):
    _, client, backend, _ = live_api
    response = client.post('/api/v1/live/start', data=json.dumps(body), content_type='application/json')
    assert response.status_code == 400
    assert response.json['error']['code'] == 'LIVE_INPUT'
    backend.eval.assert_not_called()
    backend.exists.assert_not_called()


@pytest.mark.parametrize('data,content_type', [
    ('{}', 'text/plain'), ('{invalid', 'application/json'),
    (' ' * 4097, 'application/json'),
])
def test_invalid_json_or_large_body(live_api, data, content_type):
    _, client, backend, _ = live_api
    assert client.post('/api/v1/live/start', data=data, content_type=content_type).status_code == 400
    backend.eval.assert_not_called()


@pytest.mark.parametrize('body,expected', [
    ({}, (5, 120, 'normal', 240)),
    ({'rate': 20, 'duration': 600, 'scenario': 'lenteurs'}, (20, 600, 'lenteurs', 720)),
])
def test_start_passes_validated_configuration_to_atomic_command(live_api, body, expected):
    _, client, backend, _ = live_api
    response = client.post('/api/v1/live/start', json=body, headers={'Origin': 'http://localhost'})
    assert response.status_code == 202
    args = backend.eval.call_args.args
    assert args[1:4] == (2, live.ACTIVE, live.STATE)
    assert args[4] == response.json['stream_id']
    assert args[5:] == expected


def test_start_requires_worker_and_refuses_duplicate(live_api):
    _, client, backend, _ = live_api
    backend.exists.return_value = False
    response = client.post('/api/v1/live/start', json={})
    assert response.status_code == 503 and response.json['error']['code'] == 'LIVE_WORKER'
    backend.eval.assert_not_called()
    backend.exists.return_value = True
    backend.eval.return_value = 0
    response = client.post('/api/v1/live/start', json={})
    assert response.status_code == 409 and response.json['error']['code'] == 'LIVE_RUNNING'


def test_live_reports_redis_failure(live_api):
    _, client, backend, _ = live_api
    backend.hgetall.side_effect = RedisError('test unavailable')
    response = client.get('/api/v1/live/status')
    assert response.status_code == 503
    assert response.json['error']['code'] == 'LIVE_UNAVAILABLE'


@pytest.mark.parametrize('elapsed,rate,errors', [(0.2, 1, 1), (1.2, 0, 1), (60.2, 0, 0)])
def test_snapshot_sliding_windows_after_finish(worker_module, monkeypatch, elapsed, rate, errors):
    clock = SimpleNamespace(time=lambda: 1000.0)
    monkeypatch.setattr(worker_module, 'time', clock)
    metrics = worker_module.Metrics()
    metrics.add({'log': {'level': 'ERROR'}, 'loganalyzer': {'live': {'phase': 'event'}}}, 75)
    saved = metrics.snapshot()
    r = MagicMock()
    r.hgetall.return_value = {'status': 'finished', 'metrics': json.dumps(saved)}
    monkeypatch.setattr(live, 'time', SimpleNamespace(time=lambda: 1000 + elapsed))
    value = live.snapshot(r)['metrics']
    assert (value['logs_per_second'], value['errors_per_minute']) == (rate, errors)
    assert value['indexed'] == 1 and value['latency_p50_ms'] == 75
    assert '_recent_confirmations' not in value
    assert '_recent_confirmations' in saved


def test_legacy_finished_snapshot_expires(monkeypatch):
    r = MagicMock()
    r.hgetall.return_value = {
        'status': 'finished', 'finished_at': datetime.fromtimestamp(1000, timezone.utc).isoformat(),
        'metrics': json.dumps({'logs_per_second': 8, 'errors_per_minute': 4, 'indexed': 36})}
    monkeypatch.setattr(live, 'time', SimpleNamespace(time=lambda: 1061))
    value = live.snapshot(r)['metrics']
    assert (value['logs_per_second'], value['errors_per_minute'], value['indexed']) == (0, 0, 36)


@pytest.mark.parametrize('url,headers,message', [
    ('/ws/live', {'Origin': 'http://other.example'}, 'Origine refusée'),
    ('/ws/live?after=invalid', {}, 'Curseur invalide'),
])
def test_socket_rejects_invalid_origin_or_cursor(live_api, reader, url, headers, message):
    app, _, backend, handler = live_api
    ws = MagicMock()
    with app.test_request_context(url, headers=headers):
        handler(ws)
    ws.close.assert_called_once_with(reason=1008, message=message)
    reader.poll.assert_not_called()


def test_socket_connection_limit(live_api):
    app, _, backend, handler = live_api
    backend.zcard.return_value = 8
    ws = MagicMock()
    with app.test_request_context('/ws/live'):
        handler(ws)
    assert json.loads(ws.send.call_args.args[0])['type'] == 'error'
    ws.close.assert_called_once()
    backend.zrem.assert_called_once()


def test_socket_replays_and_advances_cursor(live_api, reader):
    app, _, backend, handler = live_api
    reader.poll.return_value = {live.PARTITION: [
        SimpleNamespace(offset=16, value=b'{"type":"log","id":"old"}'),
        SimpleNamespace(offset=21, value=b'{"type":"log","id":"new"}'),
    ]}
    ws = MagicMock()
    ws.receive.side_effect = [json.dumps({'type': 'ping', 'client_ms': 12}), ConnectionClosed()]
    with app.test_request_context('/ws/live?after=k0-15'):
        handler(ws)
    sent = [json.loads(call.args[0]) for call in ws.send.call_args_list]
    logs = [value for value in sent if value['type'] == 'log']
    assert [(value['cursor'], value['replayed']) for value in logs] == [('k0-16', True), ('k0-21', False)]
    assert any(value['type'] == 'pong' and value['client_ms'] == 12 for value in sent)
    reader.seek.assert_called_once_with(live.PARTITION, 16)
    reader.close.assert_called_once_with(autocommit=False)
    backend.zrem.assert_called_once()


def test_socket_warns_if_cursor_older_than_retention(live_api, reader):
    app, _, backend, handler = live_api
    ws = MagicMock()
    ws.receive.side_effect = [None, ConnectionClosed()]
    with app.test_request_context('/ws/live?after=k0-5'):
        handler(ws)
    assert json.loads(ws.send.call_args_list[0].args[0])['type'] == 'gap'
    reader.seek.assert_called_once_with(live.PARTITION, 10)


@pytest.mark.parametrize('incoming', ['not-json', '[]'])
def test_socket_invalid_message_closes_connection(live_api, reader, incoming):
    app, _, backend, handler = live_api
    ws = MagicMock()
    ws.receive.return_value = incoming
    with app.test_request_context('/ws/live'):
        handler(ws)
    ws.close.assert_called_once_with(reason=1008, message='Message invalide')
    reader.poll.assert_not_called()


def test_socket_kafka_failure_reports_interruption(live_api, reader):
    app, _, backend, handler = live_api
    ws = MagicMock()
    ws.receive.return_value = None
    reader.poll.side_effect = live.KafkaError('test unavailable')
    with app.test_request_context('/ws/live'):
        handler(ws)
    assert json.loads(ws.send.call_args.args[0])['type'] == 'error'
    ws.close.assert_called_once()
    backend.zrem.assert_called_once()


@pytest.mark.parametrize('cursor,expected', [
    ('', (9010, False)), ('k0-9009', (9010, False)),
    ('k0-4009', (4010, False)), ('k0-4008', (4010, True)),
    ('1700000000000-0', (4010, True)), ('k0-9900', (4010, True)),
])
def test_resume_window(cursor, expected):
    assert live.resume_position(cursor, 10, 9010) == expected
