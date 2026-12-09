"""Contrôles ciblés, sans dépendance tierce et sans service modifié."""
import ast
import io
import json
import logging
import os
from pathlib import Path
import time
import unittest
from collections import deque
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

WORKER = next((p for p in (Path('/worker-source/main.py'), Path('live_worker/main.py')) if p.exists()), None)
if WORKER is None:
    raise SystemExit('Monter live_worker dans /worker-source ou lancer depuis le dépôt.')
TREE = ast.parse(WORKER.read_text(encoding='utf-8'))
NODES = {n.name: n for n in TREE.body if isinstance(n, ast.FunctionDef)}


def load(name, **extra):
    env = dict(json=json, logging=logging, time=time, HTTPError=HTTPError,
               Request=Request, urlopen=urlopen, os=os, deque=deque,
               URLError=OSError, STATE='state', ACTIVE='active', TOPIC='topic',
               PREFIX='test:', STOP=True)
    env.update(extra)
    exec(compile(ast.Module(body=[NODES[name]], type_ignores=[]), str(WORKER), 'exec'), env)
    return env[name]


def error(code, kind):
    return HTTPError('http://es/index', code, kind, {},
                     io.BytesIO(json.dumps({'error': {'type': kind}}).encode()))


class Preparation(unittest.TestCase):
    def test_new_index_uses_template_without_overrides(self):
        http = Mock(side_effect=[{'acknowledged': True, 'shards_acknowledged': True},
                                 {'status': 'yellow', 'timed_out': False}])
        load('prepare_live_index', http_json=http)('http://es', 'loganalyzer-logs-2026.11.30')
        args, kwargs = http.call_args_list[0]
        self.assertEqual(args[1], {})
        self.assertEqual(kwargs['method'], 'PUT')
        self.assertIn('wait_for_active_shards=1', args[0])
        self.assertEqual(len(http.call_args_list), 2)

    def test_existing_index_still_checks_primary(self):
        http = Mock(side_effect=[error(400, 'resource_already_exists_exception'),
                                 {'status': 'green', 'timed_out': False}])
        load('prepare_live_index', http_json=http)('http://es', 'index')
        self.assertIn('/_cluster/health/index', http.call_args_list[1].args[0])

    def test_other_400_is_not_ignored(self):
        http = Mock(side_effect=error(400, 'mapper_parsing_exception'))
        with self.assertRaises(HTTPError):
            load('prepare_live_index', http_json=http)('http://es', 'index')

    def test_service_failure_is_not_ignored(self):
        http = Mock(side_effect=error(503, 'unavailable_shards_exception'))
        with self.assertRaises(HTTPError):
            load('prepare_live_index', http_json=http)('http://es', 'index')

    def test_unacknowledged_creation_blocks_generation(self):
        http = Mock(return_value={'acknowledged': True, 'shards_acknowledged': False})
        with self.assertRaises(RuntimeError):
            load('prepare_live_index', http_json=http)('http://es', 'index')

    def test_unavailable_primary_blocks_generation(self):
        http = Mock(side_effect=[error(400, 'resource_already_exists_exception'),
                                 {'status': 'red', 'timed_out': True}])
        with self.assertRaises(RuntimeError):
            load('prepare_live_index', http_json=http)('http://es', 'index')

    def test_plain_logstash_ack_and_explicit_put(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'ok'
        opener = Mock(return_value=response)
        http = load('http_json', urlopen=opener)
        self.assertEqual(http('http://logstash/', {}, expect_json=False), {})
        response.read.return_value = b'{"acknowledged":true}'
        self.assertTrue(http('http://es/index', {}, method='PUT', timeout=4)['acknowledged'])
        self.assertEqual(opener.call_args.args[0].get_method(), 'PUT')
        self.assertEqual(opener.call_args.kwargs['timeout'], 4)

    def test_first_event_is_measured_from_generation(self):
        class Clock:
            now = 100.0
            def monotonic(self): return self.now
            def sleep(self, seconds): self.now += seconds
        clock = Clock()
        measures, generated = [], []

        class Source:
            def __init__(self, _): self.sessions, self.requests = {}, {}

            def event(self, stopping):
                generated.append(clock.now)
                clock.now += .01
                return {'timestamp': '2026-11-30T20:00:00.000Z'}, {'phase': 'event'}

        class Metrics:
            unconfirmed = 0
            def add(self, doc, elapsed): measures.append(elapsed)
            def snapshot(self): return {'latency_samples': len(measures)}

        def prepare(es, index): clock.now += 2

        def http(url, body=None, **kwargs):
            if url.endswith('/_mget'):
                clock.now += .03
                return {'docs': [{'found': True, '_source': {}}]}
            clock.now += .02
            return {}
        redis = Mock()
        redis.hget.return_value = None
        runner = load('run_simulation', time=clock, Source=Source, Metrics=Metrics,
                      prepare_live_index=prepare, http_json=http,
                      confirmed_message=lambda *args: {}, utc=lambda: '2026-11-30T20:00:00.000Z')
        producer = Mock()
        runner(redis, Mock(), {'stream_id': 'test', 'rate': '5', 'duration': '10', 'scenario': 'normal'}, producer)
        self.assertEqual(generated, [102.0])
        self.assertEqual(len(measures), 1)
        self.assertAlmostEqual(measures[0], 60, places=5)
        producer.send.assert_called_once()
        producer.send.return_value.get.assert_called_once()
        finished = [call.kwargs['mapping'] for call in redis.hset.call_args_list
                    if 'mapping' in call.kwargs and call.kwargs['mapping'].get('status') == 'finished']
        self.assertEqual(json.loads(finished[0]['metrics'])['latency_samples'], 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
