"""Worker réel : fenêtres temporelles, cycles, préparation et confirmations."""
import copy
import io
import json
import random
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError

import pytest
from redis.exceptions import LockError, RedisError

from app.validation import validate_event


class Clock:
    def __init__(self):
        self.value = 1000.0

    def time(self):
        return self.value

    def monotonic(self):
        return self.value

    def sleep(self, duration):
        self.value += duration
        assert self.value < 1100, 'Boucle de test sans fin'


@pytest.fixture
def clock(worker_module, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(worker_module, 'time', clock)
    return clock


def document(phase='event', level='INFO'):
    return {'log': {'level': level}, 'message': 'test live', 'event': {'id': 'stream:test:1'},
            'loganalyzer': {'search_text': 'heavy', 'search_values': ['heavy'],
                            'live': {'phase': phase, 'session_id': 's1', 'request_id': 'r1',
                                     'generated_at': '2026-11-30T20:00:00.000Z'}}}


def test_metrics_expire_rates_but_preserve_totals_and_latency(worker_module, clock):
    metrics = worker_module.Metrics()
    assert metrics.snapshot()['latency_p50_ms'] is None
    metrics.add(document(level='ERROR'), 75)
    assert metrics.snapshot()['logs_per_second'] == 1
    clock.value += 1.2
    assert metrics.snapshot()['logs_per_second'] == 0
    assert metrics.snapshot()['errors_per_minute'] == 1
    clock.value += 60
    value = metrics.snapshot()
    assert value['errors_per_minute'] == 0
    assert value['indexed'] == value['errors'] == 1
    assert value['latency_p50_ms'] == value['latency_max_ms'] == 75


def test_metrics_lifecycle_and_percentiles(worker_module, clock):
    metrics = worker_module.Metrics()
    for phase, latency in [('session_started', 10), ('request_started', 20),
                           ('request_finished', 30), ('session_ended', 1000)]:
        metrics.add(document(phase), latency)
        if phase == 'request_started':
            assert metrics.snapshot()['active_requests'] == 1
            assert metrics.snapshot()['connected_users'] == 1
    snapshot = metrics.snapshot()
    assert snapshot['active_requests'] == snapshot['connected_users'] == 0
    assert snapshot['latency_p50_ms'] == 20
    assert snapshot['latency_p95_ms'] == snapshot['latency_max_ms'] == 1000
    assert snapshot['below_target'] == 3
    metrics.unconfirmed = 1
    assert metrics.snapshot()['complete'] is False


def test_latency_window_is_bounded(worker_module, clock):
    metrics = worker_module.Metrics()
    for n in range(1001):
        metrics.add(document(), n)
    assert metrics.total == 1001
    assert metrics.snapshot()['latency_samples'] == 1000


def test_confirmed_message_removes_search_arrays_without_mutating_document(worker_module):
    original = document()
    saved = copy.deepcopy(original)
    message = worker_module.confirmed_message(original, 'ci-index', 61.238)
    assert original == saved
    assert message['latency_index_observed_ms'] == 61.24
    assert message['document']['event']['id'] == 'stream:test:1'
    assert 'search_text' not in message['document']['loganalyzer']
    assert 'search_values' not in message['document']['loganalyzer']
    assert message['generated_at'] == original['loganalyzer']['live']['generated_at']


@pytest.mark.parametrize('scenario', ['normal', 'erreurs', 'lenteurs'])
def test_source_closes_requests_before_sessions(worker_module, clock, scenario):
    source = worker_module.Source(scenario)
    source.rng = random.Random(42)
    phases = []
    for _ in range(100):
        event, lifecycle = source.event()
        assert validate_event(event) == []
        assert event['organization_id'] == 'ORG-DEMO'
        phases.append(lifecycle['phase'])
        clock.value += .1
    assert {'session_started', 'request_started', 'request_finished', 'event'} <= set(phases)
    draining = []
    for _ in range(100):
        item = source.event(stopping=True)
        if item is None:
            break
        event, lifecycle = item
        assert validate_event(event) == []
        draining.append(lifecycle['phase'])
    assert not source.sessions and not source.requests
    if 'request_finished' in draining:
        assert draining.index('session_ended') > max(
            i for i, phase in enumerate(draining) if phase == 'request_finished')


def error(code, kind):
    return HTTPError('http://ci-es/index', code, 'test error', {},
                     io.BytesIO(json.dumps({'error': {'type': kind}}).encode()))


@pytest.mark.parametrize('creation,health,exception', [
    ({'acknowledged': True, 'shards_acknowledged': True}, {'status': 'yellow'}, None),
    (error(400, 'resource_already_exists_exception'), {'status': 'green'}, None),
    (error(400, 'mapper_parsing_exception'), {}, HTTPError),
    (error(503, 'unavailable_shards_exception'), {}, HTTPError),
    (HTTPError('http://ci', 400, 'test', {}, io.BytesIO(b'not-json')), {}, HTTPError),
    ({'acknowledged': False}, {}, RuntimeError),
    ({'acknowledged': True, 'shards_acknowledged': False}, {}, RuntimeError),
    (error(400, 'resource_already_exists_exception'), {'status': 'red'}, RuntimeError),
    (error(400, 'resource_already_exists_exception'), {'status': 'yellow', 'timed_out': True}, RuntimeError),
])
def test_index_preparation(worker_module, monkeypatch, creation, health, exception):
    http = MagicMock(side_effect=[creation, health])
    monkeypatch.setattr(worker_module, 'http_json', http)
    if exception:
        with pytest.raises(exception):
            worker_module.prepare_live_index('http://ci-es', 'ci-index')
    else:
        worker_module.prepare_live_index('http://ci-es', 'ci-index')
        call = http.call_args_list[0]
        assert call.args[1] == {}
        assert call.kwargs['method'] == 'PUT'
        assert 'wait_for_active_shards=1' in call.args[0]
        assert '/_cluster/health/ci-index' in http.call_args_list[1].args[0]


@pytest.mark.parametrize('raw,expect_json,expected', [
    (b'ok', False, {}), (b'{"acknowledged":true}', True, {'acknowledged': True}),
    (b'', True, {}),
])
def test_http_json_accepts_plain_logstash_response(worker_module, monkeypatch, raw, expect_json, expected):
    response = MagicMock()
    response.__enter__.return_value.read.return_value = raw
    opener = MagicMock(return_value=response)
    monkeypatch.setattr(worker_module, 'urlopen', opener)
    assert worker_module.http_json('http://ci', {}, expect_json=expect_json, method='PUT', timeout=4) == expected
    assert opener.call_args.args[0].get_method() == 'PUT'
    assert opener.call_args.kwargs['timeout'] == 4


@pytest.mark.parametrize('mode', ['confirmed', 'uncertain-send', 'late-confirmation', 'not-confirmed', 'day-change'])
def test_simulation_waits_for_indexing_and_measures_first_event(worker_module, clock, monkeypatch, mode):
    r, lock = MagicMock(), MagicMock()
    r.hget.return_value = '1'
    monkeypatch.setattr(worker_module, 'STOP', True)
    day = ['2026-11-30T20:00:00.000Z']
    monkeypatch.setattr(worker_module, 'utc', lambda: day[0])
    generated = []

    class Source:
        def __init__(self, scenario):
            self.sessions, self.requests = {}, {}

        def event(self, stopping):
            if generated:
                return None
            generated.append(clock.value)
            clock.value += .01
            return {'timestamp': day[0]}, {'phase': 'event'}
    monkeypatch.setattr(worker_module, 'Source', Source)
    preparations = []

    def prepare(es, index):
        preparations.append(index)
        clock.value += 2
        if mode == 'day-change':
            day[0] = '2026-12-01T00:00:00.000Z'
    monkeypatch.setattr(worker_module, 'prepare_live_index', prepare)
    confirmations = []

    def http(url, body=None, **kwargs):
        if url.endswith('/_mget'):
            confirmations.append(body)
            clock.value += .03
            if mode == 'late-confirmation' and len(confirmations) == 1:
                raise URLError('temporary read failure')
            return {'docs': [{
                'found': mode != 'not-confirmed', '_source': document(),
            }]}
        clock.value += .02
        if mode == 'uncertain-send':
            raise TimeoutError('ack lost')
        assert kwargs['expect_json'] is False
        return {}
    monkeypatch.setattr(worker_module, 'http_json', http)
    producer = MagicMock()
    worker_module.run_simulation(r, lock, {
        'stream_id': 'test', 'rate': '5', 'duration': '10', 'scenario': 'normal'}, producer)
    mappings = [call.kwargs['mapping'] for call in r.hset.call_args_list if 'mapping' in call.kwargs]
    assert mappings[-1]['status'] == 'finished'
    final = json.loads(mappings[-1]['metrics'])
    assert final['unconfirmed'] == (1 if mode == 'not-confirmed' else 0)
    assert final['indexed'] == (0 if mode == 'not-confirmed' else 1)
    if mode != 'not-confirmed':
        assert producer.send.call_args.args == (worker_module.TOPIC,)
        assert producer.send.call_args.kwargs['partition'] == 0
        producer.send.return_value.get.assert_called_once()
        message = json.loads(producer.send.call_args.kwargs['value'])
        assert message['document']['event']['id'] == 'stream:test:1'
        assert final['latency_samples'] == 1
        assert message['latency_index_observed_ms'] >= 60
    else:
        producer.send.assert_not_called()
    if mode == 'confirmed':
        assert generated == [1002.0]
        assert final['latency_p50_ms'] == 60
    if mode == 'day-change':
        assert preparations == ['loganalyzer-logs-2026.11.30', 'loganalyzer-logs-2026.12.01']
    assert confirmations[0]['docs'][0]['_id'] == 'stream:test:1'
    r.delete.assert_called_once_with(worker_module.ACTIVE)
    lock.extend.assert_called()


def test_worker_healthcheck_and_shutdown(worker_module, monkeypatch):
    r = MagicMock()
    monkeypatch.setattr(worker_module, 'redis_client', lambda: r)
    monkeypatch.setattr('sys.argv', ['worker', '--check'])
    r.exists.return_value = False
    with pytest.raises(SystemExit):
        worker_module.main()
    r.exists.return_value = True
    worker_module.main()
    monkeypatch.setattr(worker_module, 'STOP', False)
    worker_module.shutdown()
    assert worker_module.STOP is True


def test_worker_redis_factory(worker_module, monkeypatch):
    constructor = MagicMock()
    monkeypatch.setattr(worker_module, 'Redis', constructor)
    monkeypatch.setenv('REDIS_HOST', 'ci-redis')
    worker_module.redis_client()
    assert constructor.call_args.kwargs['host'] == 'ci-redis'
    assert constructor.call_args.kwargs['decode_responses'] is True


def test_worker_restart_marks_previous_run_interrupted(worker_module, clock, monkeypatch):
    r, lock = MagicMock(), MagicMock()
    r.lock.return_value = lock
    lock.acquire.return_value = True
    r.hget.return_value = 'running'
    r.hgetall.return_value = {'status': 'starting'}
    lock.release.side_effect = LockError('lock expired')
    monkeypatch.setattr(worker_module, 'STOP', False)
    monkeypatch.setattr('sys.argv', ['worker'])
    monkeypatch.setattr(worker_module, 'redis_client', lambda: r)
    monkeypatch.setattr(worker_module, 'KafkaProducer', MagicMock())
    runner = MagicMock(side_effect=lambda *args: worker_module.shutdown())
    monkeypatch.setattr(worker_module, 'run_simulation', runner)
    worker_module.main()
    runner.assert_called_once()
    r.delete.assert_called_once_with(worker_module.ACTIVE)
    assert any(call.kwargs.get('mapping', {}).get('status') == 'interrupted'
               for call in r.hset.call_args_list)
    lock.release.assert_called_once()


def test_worker_recovers_from_service_exception(worker_module, clock, monkeypatch):
    r, lock = MagicMock(), MagicMock()
    r.lock.return_value = lock
    lock.acquire.side_effect = RedisError('test unavailable')
    r.hset.side_effect = RedisError('also unavailable')
    monkeypatch.setattr(worker_module, 'STOP', False)
    monkeypatch.setattr('sys.argv', ['worker'])
    monkeypatch.setattr(worker_module, 'redis_client', lambda: r)
    clock.sleep = lambda duration: worker_module.shutdown()
    worker_module.main()
    r.delete.assert_not_called()


def test_worker_waits_when_lock_taken(worker_module, clock, monkeypatch):
    r = MagicMock()
    r.lock.return_value.acquire.return_value = False
    monkeypatch.setattr(worker_module, 'STOP', False)
    monkeypatch.setattr('sys.argv', ['worker'])
    monkeypatch.setattr(worker_module, 'redis_client', lambda: r)
    clock.sleep = lambda duration: worker_module.shutdown()
    worker_module.main()
    r.hgetall.assert_not_called()
