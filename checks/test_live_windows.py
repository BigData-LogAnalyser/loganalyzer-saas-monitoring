"""Fenêtres live : le temps continue à avancer sans nouveaux événements."""
import ast
import json
import time
import unittest
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


def extract(path, name, namespace):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


class FakeRedis:
    def __init__(self, metrics, **state):
        self.state = {"metrics": json.dumps(metrics), **state}
    def hgetall(self, _): return dict(self.state)
    def zremrangebyscore(self, *_): return 0
    def exists(self, _): return True
    def zcard(self, _): return 1


class LiveWindows(unittest.TestCase):
    def setUp(self):
        self.clock = 1000.0
        clock = SimpleNamespace(time=lambda: self.clock, monotonic=lambda: self.clock + 5000)
        ns = {"time": clock, "deque": deque}
        self.metrics = extract("/worker-source/main.py", "Metrics", ns)()
        snapshot_ns = {"json": json, "time": clock, "datetime": datetime,
                       "PREFIX": "test:", "STATE": "test:state"}
        self.snapshot = extract("/app/live.py", "snapshot", snapshot_ns)
        doc = {"log": {"level": "ERROR"}, "loganalyzer": {"live": {"phase": "event"}}}
        self.metrics.add(doc, 75)
        self.redis = FakeRedis(self.metrics.snapshot(), status="finished",
                               finished_at=datetime.fromtimestamp(1000, timezone.utc).isoformat())

    def test_initial_confirmation_counted(self):
        self.clock = 1000.2
        m = self.snapshot(self.redis)["metrics"]
        self.assertEqual((m["logs_per_second"], m["errors_per_minute"]), (1, 1))

    def test_rate_expires_without_new_event(self):
        self.clock = 1001.2
        m = self.snapshot(self.redis)["metrics"]
        self.assertEqual((m["logs_per_second"], m["errors_per_minute"]), (0, 1))

    def test_error_expires_after_one_minute(self):
        self.clock = 1060.2
        m = self.snapshot(self.redis)["metrics"]
        self.assertEqual((m["logs_per_second"], m["errors_per_minute"]), (0, 0))

    def test_totals_and_latency_preserved(self):
        self.clock = 1060.2
        m = self.snapshot(self.redis)["metrics"]
        self.assertEqual((m["indexed"], m["errors"], m["latency_p50_ms"]), (1, 1, 75))

    def test_private_window_not_sent_to_client(self):
        self.assertNotIn("_recent_confirmations", self.snapshot(self.redis)["metrics"])
        self.assertIn("_recent_confirmations", json.loads(self.redis.state["metrics"]))

    def test_old_finished_snapshot_expires(self):
        old = FakeRedis({"logs_per_second": 8, "errors_per_minute": 4, "indexed": 36},
                        status="finished", finished_at="1970-01-01T00:16:40+00:00")
        self.clock = 1061
        m = self.snapshot(old)["metrics"]
        self.assertEqual((m["logs_per_second"], m["errors_per_minute"], m["indexed"]), (0, 0, 36))


if __name__ == "__main__":
    unittest.main(verbosity=2)
