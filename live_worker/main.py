"""Source continue de démonstration et publication après indexation confirmée."""
import json
import logging
import os
import random
import signal
import time
from collections import deque
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from faker import Faker
from kafka import KafkaProducer
from redis import Redis
from redis.exceptions import RedisError, LockError
from generate import make_event

PREFIX = "loganalyzer:live:v1:"
STATE, ACTIVE = PREFIX + "state", PREFIX + "active"
TOPIC = "loganalyzer.live.v1"
STOP = False
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def redis_client():
    return Redis(host=os.getenv("REDIS_HOST", "redis"),
                 port=int(os.getenv("REDIS_PORT", "6379")),
                 decode_responses=True, socket_connect_timeout=2, socket_timeout=3)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def http_json(url, body=None, *, expect_json=True, method=None, timeout=2):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(2 * 1024 * 1024)
        return json.loads(raw) if expect_json and raw else {}


def prepare_live_index(es, index):
    """Préparer la destination avant génération, sans log de chauffe ni réglage imposé."""
    began = time.monotonic()
    try:
        result = http_json(es + "/" + index +
                           "?wait_for_active_shards=1&timeout=3s&master_timeout=3s",
                           {}, method="PUT", timeout=4)
        if not result.get("acknowledged") or not result.get("shards_acknowledged"):
            raise RuntimeError("Création de l'index live non confirmée")
    except HTTPError as exc:
        raw = exc.read()
        try:
            detail = json.loads(raw)
        except (ValueError, UnicodeError):
            raise exc
        if exc.code != 400 or detail.get("error", {}).get("type") != "resource_already_exists_exception":
            raise exc
    health = http_json(es + "/_cluster/health/" + index +
                       "?wait_for_status=yellow&timeout=3s", timeout=4)
    if health.get("timed_out") or health.get("status") not in ("yellow", "green"):
        raise RuntimeError("Shard primaire de l'index live indisponible")
    logging.info("LIVE_PREPARATION index=%s elapsed_ms=%.2f", index,
                 (time.monotonic() - began) * 1000)


class Source:
    """Événements métier + cycles explicites de sessions et requêtes synthétiques."""

    def __init__(self, scenario):
        self.scenario, self.rng = scenario, random.Random()
        self.fake = Faker("fr_FR")
        self.sessions, self.requests = {}, {}

    def event(self, stopping=False):
        now = time.monotonic()
        due = [k for k, v in self.requests.items() if stopping or v[0] <= now]
        if due:
            key = due[0]
            _, start, sid = self.requests.pop(key)
            user = self.sessions[sid]
            failed = self.rng.random() < (.4 if self.scenario == "erreurs" else .05)
            value = {"timestamp": utc(), "level": "ERROR" if failed else "INFO",
                     "service": "api-gateway", "message": "Réponse HTTP synthétique",
                     "event_type": "http", "endpoint": "/api/tasks", "http_method": "GET",
                     "request_id": key, "status_code": 503 if failed else 200,
                     "response_time_ms": int((now - start) * 1000),
                     "user_id": user, "organization_id": "ORG-DEMO"}
            return value, {"phase": "request_finished", "request_id": key, "session_id": sid}
        if stopping:
            if not self.sessions:
                return None
            sid, user = self.sessions.popitem()
            phase = "session_ended"
        elif not self.sessions or (len(self.sessions) < 4 and self.rng.random() < .15):
            sid, user = str(uuid4()), "DEMO-" + str(uuid4())[:8]
            self.sessions[sid] = user
            phase = "session_started"
        elif len(self.requests) < 32 and self.rng.random() < .55:
            sid = self.rng.choice(list(self.sessions))
            user, key = self.sessions[sid], str(uuid4())
            duration = self.rng.uniform(3.1, 5) if self.scenario == "lenteurs" else self.rng.uniform(.1, 1)
            self.requests[key] = (now + duration, now, sid)
            value = self.application("request_started", user)
            return value, {"phase": "request_started", "request_id": key, "session_id": sid}
        else:
            value = make_event(0, datetime.now(timezone.utc), 1, self.scenario, self.rng, self.fake)
            sid = self.rng.choice(list(self.sessions))
            value.update(user_id=self.sessions[sid], organization_id="ORG-DEMO")
            return value, {"phase": "event", "session_id": sid}
        return self.application(phase, user), {"phase": phase, "session_id": sid}

    @staticmethod
    def application(phase, user):
        return {"timestamp": utc(), "level": "INFO", "service": "task-service",
                "message": "Simulation SaaS : " + phase, "event_type": "application",
                "action": phase, "user_id": user, "organization_id": "ORG-DEMO"}


class Metrics:
    def __init__(self):
        self.total = self.errors = self.unconfirmed = 0
        self.recent = deque()
        self.requests, self.sessions = set(), set()
        self.latencies = deque(maxlen=1000)

    def add(self, doc, observed_ms):
        self.total += 1
        error = doc["log"]["level"] in ("ERROR", "CRITICAL")
        self.errors += error
        self.recent.append((time.time(), error))
        live = doc["loganalyzer"]["live"]
        phase = live["phase"]
        if phase == "request_started":
            self.requests.add(live["request_id"])
        if phase == "request_finished":
            self.requests.discard(live["request_id"])
        if phase == "session_started":
            self.sessions.add(live["session_id"])
        if phase == "session_ended":
            self.sessions.discard(live["session_id"])
        self.latencies.append(observed_ms)

    def snapshot(self):
        now = time.time()
        while self.recent and self.recent[0][0] < now - 60:
            self.recent.popleft()
        values = sorted(self.latencies)

        def pct(q):
            return round(values[max(0, int(len(values) * q + .999999) - 1)], 2) if values else None
        return {"_recent_confirmations": list(self.recent),
                "indexed": self.total, "errors": self.errors,
                "logs_per_second": sum(t >= now - 1 for t, _ in self.recent),
                "errors_per_minute": sum(e for _, e in self.recent),
                "active_requests": len(self.requests), "connected_users": len(self.sessions),
                "unconfirmed": self.unconfirmed, "complete": self.unconfirmed == 0,
                "latency_p50_ms": pct(.5), "latency_p95_ms": pct(.95),
                "latency_max_ms": round(max(values), 2) if values else None,
                "latency_samples": len(values),
                "below_target": sum(v < 1000 for v in values)}


def confirmed_message(doc, index, latency):
    data = {k: v for k, v in doc.items() if k != "loganalyzer"}
    # Les gros tableaux de recherche sont inutiles au transport live.
    data["loganalyzer"] = {k: v for k, v in doc["loganalyzer"].items()
                           if k not in ("search_text", "search_values")}
    generated = doc["loganalyzer"]["live"]["generated_at"]
    return {"type": "log", "document": data, "index": index,
            "latency_index_observed_ms": round(latency, 2), "generated_at": generated,
            "emitted_at": utc()}


def run_simulation(r, lock, config, producer):
    stream_id = config["stream_id"]
    rate, duration = int(config["rate"]), int(config["duration"])
    source, metrics, pending = Source(config["scenario"]), Metrics(), deque()
    last_snapshot = last_lock = 0
    seq = 0
    stopping = False
    es = "http://{}:{}".format(os.getenv("ELASTICSEARCH_HOST", "elasticsearch"),
                               os.getenv("ELASTICSEARCH_PORT", "9200"))
    r.hset(STATE, "message", "Préparation de l'index avant génération")
    r.set(PREFIX + "heartbeat", utc(), ex=10)
    prepared_index = "loganalyzer-logs-" + utc()[:10].replace("-", ".")
    prepare_live_index(es, prepared_index)
    started = time.monotonic()
    next_event = started
    r.hset(STATE, mapping={"status": "running", "message": "Simulation en cours", "sent": 0,
                           "metrics": json.dumps(metrics.snapshot()), "started_at": utc()})
    while True:
        now = time.monotonic()
        if now - last_lock >= 5:
            lock.extend(30, replace_ttl=True)
            last_lock = now
        r.set(PREFIX + "heartbeat", utc(), ex=10)
        stopping = stopping or STOP or r.hget(STATE, "stop_requested") == "1" or now - started >= duration
        if stopping:
            r.hset(STATE, "status", "draining")
        if now >= next_event and len(pending) < 200:
            # Préparer aussi la destination lors d'un changement de jour UTC.
            current_index = "loganalyzer-logs-" + utc()[:10].replace("-", ".")
            if current_index != prepared_index:
                prepare_live_index(es, current_index)
                prepared_index = current_index
            generation_started = time.monotonic()
            item = source.event(stopping)
            if item:
                value, lifecycle = item
                seq += 1
                created = generation_started
                context = {"stream_id": stream_id, "sequence": seq,
                           "generated_at": value["timestamp"], **lifecycle}
                envelope = {"format": "jsonl", "raw": json.dumps(value, ensure_ascii=False),
                            "stream_context": context}
                index = "loganalyzer-logs-" + value["timestamp"][:10].replace("-", ".")
                pending.append({"_index": index, "_id": f"stream:{stream_id}:{seq}",
                                "created": created, "sent_at": value["timestamp"]})
                try:
                    http_json(os.getenv("LIVE_LOGSTASH_URL", "http://logstash:8081/"), envelope, expect_json=False)
                    r.hset(STATE, "message",
                           "Arrêt : confirmation des derniers événements" if stopping else "Simulation en cours")
                except (HTTPError, URLError, TimeoutError, OSError, ValueError):
                    # Un timeout HTTP ne prouve pas un refus : vérifier le même ID dans ES.
                    logging.exception("Envoi incertain pour %s:%s", stream_id, seq)
                    r.hset(STATE, "message", "Envoi incertain : confirmation d’indexation attendue")
                pending[-1]["send_finished"] = time.monotonic()
                r.hset(STATE, "sent", seq)
            next_event = time.monotonic() + (.05 if stopping else 1 / rate)
        if pending:
            batch = list(pending)[:100]
            try:
                result = http_json(es + "/_mget", {"docs": [{"_index": v["_index"], "_id": v["_id"]} for v in batch]})
                for expected, found in zip(batch, result.get("docs", [])):
                    if found.get("found"):
                        pending.popleft()
                        elapsed = (time.monotonic() - expected["created"]) * 1000
                        if seq == 1 or expected["_id"].endswith(":1") or elapsed >= 250:
                            send_ms = (expected["send_finished"] - expected["created"]) * 1000
                            logging.info("LIVE_LATENCY id=%s total_ms=%.2f send_ms=%.2f confirmation_ms=%.2f",
                                         expected["_id"], elapsed, send_ms, elapsed - send_ms)
                        doc = found["_source"]
                        metrics.add(doc, elapsed)
                        msg = confirmed_message(doc, expected["_index"], elapsed)
                        producer.send(
                            TOPIC, partition=0, key=expected["_id"].encode(),
                            value=json.dumps(msg, ensure_ascii=False).encode(),
                        ).get(timeout=6)
                    elif time.monotonic() - expected["created"] > 15:
                        pending.popleft()
                        metrics.unconfirmed += 1
                        logging.error("Indexation non confirmée : %s", expected["_id"])
                    else:
                        # Respecter l’ordre source, y compris pour les cycles début/fin.
                        break
            except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError):
                logging.exception("Confirmation Elasticsearch indisponible")
        if time.monotonic() - last_snapshot >= .5:
            r.hset(STATE, "metrics", json.dumps(metrics.snapshot()))
            last_snapshot = time.monotonic()
        if stopping and not source.sessions and not source.requests and not pending:
            break
        time.sleep(.05)
    r.hset(STATE, mapping={"status": "finished", "finished_at": utc(),
                           "message": ("Simulation terminée" if not metrics.unconfirmed
                                       else "Terminée avec événements non confirmés"),
                           "metrics": json.dumps(metrics.snapshot())})
    r.delete(ACTIVE)


def main():
    r = redis_client()
    if "--check" in __import__("sys").argv:
        if not r.exists(PREFIX + "heartbeat"):
            raise SystemExit("Worker live indisponible")
        return
    while not STOP:
        try:
            lock = r.lock(PREFIX + "worker-lock", timeout=30, blocking_timeout=1)
            if not lock.acquire():
                time.sleep(2)
                continue
            try:
                # Reprise explicite : ne pas simuler une continuité après perte du worker.
                if r.hget(STATE, "status") in ("running", "draining"):
                    r.hset(STATE, mapping={"status": "interrupted",
                           "message": "Worker redémarré : simulation interrompue"})
                    r.delete(ACTIVE)
                last_lock = 0
                while not STOP:
                    now = time.monotonic()
                    if now - last_lock >= 5:
                        lock.extend(30, replace_ttl=True)
                        last_lock = now
                    r.set(PREFIX + "heartbeat", utc(), ex=10)
                    config = r.hgetall(STATE)
                    if config.get("status") == "starting":
                        producer = KafkaProducer(
                            bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
                            enable_idempotence=True, acks="all", max_block_ms=3000,
                            request_timeout_ms=3000, delivery_timeout_ms=5000,
                        )
                        try:
                            run_simulation(r, lock, config, producer)
                        finally:
                            producer.close(timeout=1)
                    time.sleep(.1)
            finally:
                try:
                    lock.release()
                except LockError:
                    pass
        except Exception:
            logging.exception("Worker live en erreur ; nouvelle tentative dans 2 s")
            try:
                r.hset(STATE, mapping={"status": "interrupted", "message": "Erreur worker : redémarrer la simulation"})
                r.delete(ACTIVE)
            except RedisError:
                pass
            time.sleep(2)


def shutdown(*_):
    global STOP
    STOP = True


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    main()
