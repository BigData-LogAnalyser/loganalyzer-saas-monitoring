"""Contrat du cache via une route Flask réelle et un client Redis simulé."""
import copy
import json
from datetime import datetime, timedelta, timezone

from flask import Flask
import pytest
from redis.exceptions import RedisError

from app import stats_cache as cache


@pytest.fixture
def clock(monkeypatch):
    current = [datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)]

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return current[0].astimezone(tz) if tz else current[0].replace(tzinfo=None)

    monkeypatch.setattr(cache, "datetime", FrozenDateTime)
    return current


def payload(now, parameters=None):
    return {
        "timezone": "UTC", "duration_unit": "ms", "period_bounds": "[start,end)",
        "cards": {"total_logs": 4, "today_logs": 4, "error_logs": 1, "imported_files": 1},
        "today": {"date": now.date().isoformat(),
                  "end": (now.replace(hour=0, minute=0, second=0) + timedelta(days=1)).isoformat()},
        "saas": {"http_latency_by_endpoint": [], "http_5xx_by_service": [], "feature_usage": [],
                 "slow_sql": {"slowest": [], "execution_count": 0},
                 "active_users": 2, "active_users_exact": True},
        "filters": parameters or {"start": "a", "end": "b", "service": None, "organization": None},
        "generated_at": now.isoformat(),
    }


class MemoryRedis:
    def __init__(self):
        self.values, self.writes, self.closed = {}, [], 0
        self.read_error = self.write_error = False

    def get(self, key):
        if self.read_error:
            raise RedisError("lecture indisponible")
        return self.values.get(key)

    def set(self, key, value, *, pxat):
        if self.write_error:
            raise RedisError("écriture indisponible")
        self.values[key] = value
        self.writes.append((key, pxat))

    def close(self):
        self.closed += 1


@pytest.fixture
def cache_route(monkeypatch, clock):
    def build(ttl=60, status=200, valid=True):
        monkeypatch.setenv("STATS_CACHE_TTL_SECONDS", str(ttl))
        backend, calls = MemoryRedis(), []
        monkeypatch.setattr(cache, "redis_client", lambda: backend)
        app = Flask(__name__)
        app.config["TESTING"] = True

        def parse(args, now):
            if args.get("service") == "invalid":
                raise ValueError("Filtre invalide")
            return {"start": args.get("start") or (now - timedelta(days=1)).isoformat(),
                    "end": args.get("end") or now.isoformat(),
                    "service": args.get("service"), "organization": args.get("organization")}

        @app.get("/stats")
        @cache.cache_stats(parse, "UTC", 1000)
        def view():
            from flask import request
            calls.append(dict(request.args))
            if request.args.get("service") == "invalid":
                return {"error": "Filtre invalide"}, 400
            data = payload(clock[0], parse(request.args, clock[0])) if valid else {"wrong": True}
            return data, status

        return app.test_client(), backend, calls
    return build


def test_miss_then_hit_reuses_result_without_second_calculation(cache_route, clock):
    client, backend, calls = cache_route()
    first = client.get("/stats")
    clock[0] += timedelta(seconds=1)
    second = client.get("/stats")
    assert first.headers["X-Cache"] == "MISS"
    assert second.headers["X-Cache"] == "HIT"
    assert second.json == first.json
    assert len(calls) == len(backend.writes) == 1
    assert backend.closed == 2
    assert second.headers["Cache-Control"] == "no-store"


def test_expired_entry_causes_new_calculation(cache_route, clock):
    client, backend, calls = cache_route(ttl=60)
    first = client.get("/stats")
    clock[0] += timedelta(seconds=61)
    second = client.get("/stats")
    assert second.headers["X-Cache"] == "MISS"
    assert second.json["generated_at"] != first.json["generated_at"]
    assert len(calls) == 2
    assert len(backend.writes) == 2


@pytest.mark.parametrize("query", ["service=report-service", "organization=ORG2",
                                   "start=2026-11-01T00:00:00Z", "end=2026-11-29T00:00:00Z"])
def test_different_filters_never_share_cached_response(cache_route, query):
    client, backend, calls = cache_route()
    client.get("/stats")
    result = client.get("/stats?" + query)
    assert result.headers["X-Cache"] == "MISS"
    assert len(calls) == len(backend.values) == 2


@pytest.mark.parametrize("operation", ["read", "write"])
def test_redis_failure_keeps_source_calculation_available(cache_route, operation):
    client, backend, calls = cache_route()
    setattr(backend, operation + "_error", True)
    result = client.get("/stats")
    assert result.status_code == 200
    assert result.json["cards"]["total_logs"] == 4
    assert result.headers["X-Cache"] == "BYPASS"
    assert len(calls) == 1
    assert backend.closed == 1


def test_zero_ttl_disables_cache(cache_route):
    client, backend, calls = cache_route(ttl=0)
    for _ in range(2):
        assert client.get("/stats").headers["X-Cache"] == "BYPASS"
    assert len(calls) == 2
    assert backend.writes == []


@pytest.mark.parametrize("ttl", [-1, 3601, "bad"])
def test_invalid_ttl_is_configuration_error(monkeypatch, ttl):
    monkeypatch.setenv("STATS_CACHE_TTL_SECONDS", str(ttl))
    with pytest.raises(ValueError):
        cache.cache_stats(lambda *args: {}, "UTC", 1000)


@pytest.mark.parametrize("status,valid", [(503, True), (200, False)])
def test_error_or_invalid_payload_is_not_cached(cache_route, status, valid):
    client, backend, _ = cache_route(status=status, valid=valid)
    response = client.get("/stats")
    assert response.status_code == status
    assert backend.writes == []


def test_invalid_filters_remain_route_errors(cache_route):
    client, backend, calls = cache_route()
    result = client.get("/stats?service=invalid")
    assert result.status_code == 400
    assert "X-Cache" not in result.headers
    assert len(calls) == 1
    assert backend.writes == []


def test_corrupted_cache_is_recomputed(cache_route):
    client, backend, calls = cache_route()
    client.get("/stats")
    key = next(iter(backend.values))
    backend.values[key] = b"{bad-json"
    assert client.get("/stats").headers["X-Cache"] == "MISS"
    assert len(calls) == 2


@pytest.mark.parametrize("field,value", [
    ("timezone", "Africa/Tunis"), ("duration_unit", "ns"), ("period_bounds", "closed"),
    ("cards", []), ("saas", None), ("filters", []), ("today", {}),
])
def test_incompatible_cached_payload_is_rejected(clock, field, value):
    data = payload(clock[0])
    data[field] = value
    assert not cache.valid_data(data, "UTC", "2026-11-30")


def test_booleans_are_not_valid_card_counts(clock):
    data = payload(clock[0])
    data["cards"]["total_logs"] = True
    assert not cache.valid_data(data, "UTC", "2026-11-30")


@pytest.mark.parametrize("kind", ["empty", "large", "list", "wrong-key", "missing", "future", "expired", "too-long"])
def test_invalid_entries_are_cache_misses(clock, kind):
    now = clock[0]
    data = payload(now)
    entry = {"key": "k", "data": data, "expires_at": (now + timedelta(seconds=60)).isoformat()}
    if kind == "wrong-key":
        entry["key"] = "other"
    elif kind == "missing":
        del entry["data"]
    elif kind == "future":
        data["generated_at"] = (now + timedelta(seconds=5)).isoformat()
    elif kind == "expired":
        entry["expires_at"] = now.isoformat()
    elif kind == "too-long":
        entry["expires_at"] = (now + timedelta(seconds=61)).isoformat()
    raw = json.dumps(entry).encode()
    if kind == "empty":
        raw = b""
    elif kind == "large":
        raw = b"x" * (cache.MAX_VALUE_BYTES + 1)
    elif kind == "list":
        raw = b"[]"
    assert cache.decode_entry(raw, "k", now, "UTC", 60) is None


def test_cache_expiry_is_limited_by_local_midnight(cache_route, clock):
    clock[0] = clock[0].replace(hour=23, minute=59, second=50)
    client, backend, _ = cache_route(ttl=60)
    client.get("/stats")
    expected = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert backend.writes[0][1] == int(expected.timestamp() * 1000)
    clock[0] = expected
    assert client.get("/stats").headers["X-Cache"] == "MISS"


def test_cache_key_depends_on_timezone_threshold_ttl_day_and_sources(monkeypatch, clock):
    params = {"start": "a", "end": "b", "service": None, "organization": None}

    def key(**kwargs):
        arguments = dict(parameters=params, args={}, now=clock[0], timezone_name="UTC", threshold=1000, ttl=60)
        arguments.update(kwargs)
        return cache.build_cache_key(**arguments)
    original = key()
    assert key(now=clock[0] + timedelta(seconds=1)) == original
    assert key(timezone_name="Africa/Tunis") != original
    assert key(threshold=2000) != original
    assert key(ttl=120) != original
    assert key(now=clock[0] + timedelta(days=1)) != original
    monkeypatch.setenv("MONGODB_DATABASE", "other-source")
    assert key() != original


def test_valid_decode_preserves_payload(clock):
    now = clock[0]
    data = payload(now)
    original = copy.deepcopy(data)
    raw = json.dumps({"key": "k", "data": data, "expires_at": (now + timedelta(seconds=30)).isoformat()})
    assert cache.decode_entry(raw, "k", now, "UTC", 60) == original
