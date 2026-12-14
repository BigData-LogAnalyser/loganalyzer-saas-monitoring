"""Commandes de simulation et diffusion WebSocket native (sans polling navigateur)."""
import json
import os
import re
import time
from datetime import datetime
from uuid import uuid4
from flask import Blueprint, jsonify, render_template, request
from flask_sock import Sock
from kafka import KafkaConsumer, TopicPartition
from kafka.errors import KafkaError
from redis import Redis
from redis.exceptions import RedisError
from simple_websocket import ConnectionClosed

PREFIX = "loganalyzer:live:v1:"
STATE, ACTIVE = PREFIX + "state", PREFIX + "active"
PARTITION = TopicPartition("loganalyzer.live.v1", 0)
REPLAY_LIMIT = 5000


def client():
    return Redis(host=os.getenv("REDIS_HOST", "redis"),
                 port=int(os.getenv("REDIS_PORT", "6379")), decode_responses=True,
                 socket_connect_timeout=2, socket_timeout=3)


def kafka_reader():
    return KafkaConsumer(
        bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
        group_id=None, enable_auto_commit=False, auto_offset_reset="none",
        request_timeout_ms=12000, session_timeout_ms=6000,
        fetch_max_wait_ms=250, max_partition_fetch_bytes=1048576,
    )


def resume_position(cursor, first, end):
    """end est exclusif, le curseur désigne le dernier message reçu."""
    floor = max(first, end - REPLAY_LIMIT)
    if not cursor:
        return end, False
    if cursor.startswith("k0-"):
        following = int(cursor[3:]) + 1
        if floor <= following <= end:
            return following, False
    # Ancien curseur Redis, rétention dépassée ou topic recréé.
    return floor, True


def snapshot(r):
    value = r.hgetall(STATE)
    metrics = json.loads(value.pop("metrics", "{}"))
    # Fenêtres glissantes recalculées même si le worker ne génère plus rien.
    # La liste de dates reste interne : elle ne voyage pas dans le WebSocket.
    recent = metrics.pop("_recent_confirmations", None)
    now = time.time()
    if recent is not None:
        metrics["logs_per_second"] = sum(now - 1 <= stamp <= now for stamp, _ in recent)
        metrics["errors_per_minute"] = sum(bool(error) for stamp, error in recent if now - 60 <= stamp <= now)
    elif value.get("status") == "finished" and value.get("finished_at"):
        # Compatibilité avec les bilans de simulations déjà terminées avant ce correctif.
        elapsed = now - datetime.fromisoformat(value["finished_at"].replace("Z", "+00:00")).timestamp()
        if elapsed >= 1:
            metrics["logs_per_second"] = 0
        if elapsed >= 60:
            metrics["errors_per_minute"] = 0
    r.zremrangebyscore(PREFIX + "viewers", "-inf", time.time() - 30)
    return {"type": "snapshot", "simulation": value,
            "metrics": metrics, "worker_available": bool(r.exists(PREFIX + "heartbeat")),
            "viewers": r.zcard(PREFIX + "viewers"), "server_time_ms": time.time() * 1000}


def same_origin():
    origin = request.headers.get("Origin")
    return origin is None or origin == request.host_url.rstrip("/")


def register_live(app):
    bp = Blueprint("live", __name__)

    @bp.after_request
    def no_store(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @bp.errorhandler(RedisError)
    def unavailable(_):
        return jsonify(error={"code": "LIVE_UNAVAILABLE", "message": "Redis live indisponible."}), 503

    @bp.get("/live")
    def page():
        return render_template("live.html")

    @bp.get("/api/v1/live/status")
    def status():
        return jsonify(snapshot(client()))

    @bp.post("/api/v1/live/start")
    def start():
        if not same_origin():
            return jsonify(error={"code": "ORIGIN", "message": "Origine refusée."}), 403
        if not request.is_json or (request.content_length or 0) > 4096:
            return jsonify(error={"code": "LIVE_INPUT", "message": "Petit objet JSON attendu."}), 400
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"rate", "duration", "scenario"}:
            return jsonify(error={"code": "LIVE_INPUT", "message": "Paramètres inconnus ou objet invalide."}), 400
        rate, duration, scenario = body.get("rate", 5), body.get("duration", 120), body.get("scenario", "normal")
        if (type(rate) is not int or not 1 <= rate <= 20 or type(duration) is not int
                or not 10 <= duration <= 600 or scenario not in ("normal", "erreurs", "lenteurs")):
            return jsonify(error={
                "code": "LIVE_INPUT",
                "message": "Débit 1–20, durée 10–600 s, scénario normal/erreurs/lenteurs.",
            }), 400
        r = client()
        if not r.exists(PREFIX + "heartbeat"):
            return jsonify(error={"code": "LIVE_WORKER", "message": "Worker live indisponible."}), 503
        stream_id = str(uuid4())
        # Une seule commande de départ acceptée, même pour deux navigateurs simultanés.
        ok = r.eval("""
            if redis.call('EXISTS', KEYS[1]) == 1 then return 0 end
            redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[5])
            redis.call('DEL', KEYS[2])
            redis.call('HSET', KEYS[2], 'status','starting', 'stream_id',ARGV[1],
                       'rate',ARGV[2], 'duration',ARGV[3], 'scenario',ARGV[4],
                       'stop_requested','0', 'message','Démarrage demandé')
            return 1
        """, 2, ACTIVE, STATE, stream_id, rate, duration, scenario, duration + 120)
        if not ok:
            return jsonify(error={"code": "LIVE_RUNNING", "message": "Une simulation est déjà active."}), 409
        return jsonify(stream_id=stream_id, status="starting"), 202

    @bp.post("/api/v1/live/stop")
    def stop():
        if not same_origin():
            return jsonify(error={"code": "ORIGIN", "message": "Origine refusée."}), 403
        r = client()
        r.hset(STATE, "stop_requested", "1")
        return jsonify(status="stop_requested"), 202

    app.register_blueprint(bp)
    app.config["SOCK_SERVER_OPTIONS"] = {"ping_interval": 15, "max_message_size": 4096}
    sock = Sock(app)

    @sock.route("/ws/live")
    def live_socket(ws):
        if not same_origin():
            ws.close(reason=1008, message="Origine refusée")
            return
        cursor = request.args.get("after", "")
        if cursor and not re.fullmatch(r"(?:k0|[0-9]{1,20})-[0-9]{1,20}", cursor):
            ws.close(reason=1008, message="Curseur invalide")
            return
        r, peer = client(), str(uuid4())
        reader = None
        try:
            r.zremrangebyscore(PREFIX + "viewers", "-inf", time.time() - 30)
            if r.zcard(PREFIX + "viewers") >= 8:
                ws.send(json.dumps({"type": "error", "message": "Huit connexions live maximum."}))
                ws.close()
                return
            reader = kafka_reader()
            reader.assign([PARTITION])
            first = reader.beginning_offsets([PARTITION])[PARTITION]
            end = reader.end_offsets([PARTITION])[PARTITION]
            position, gap = resume_position(cursor, first, end)
            if gap:
                ws.send(json.dumps({"type": "gap", "message": "Reprise partielle depuis les événements disponibles."}))
            reader.seek(PARTITION, position)
            last_snapshot = 0
            while True:
                now = time.monotonic()
                if now - last_snapshot >= 1:
                    r.zadd(PREFIX + "viewers", {peer: time.time()})
                    r.expire(PREFIX + "viewers", 60)
                    ws.send(json.dumps(snapshot(r), ensure_ascii=False))
                    last_snapshot = now
                incoming = ws.receive(timeout=.01)
                if incoming:
                    try:
                        ping = json.loads(incoming)
                        if ping.get("type") == "ping" and isinstance(ping.get("client_ms"), (int, float)):
                            ws.send(json.dumps(
                                {"type": "pong", "client_ms": ping["client_ms"], "server_ms": time.time() * 1000}))
                    except (ValueError, AttributeError):
                        ws.close(reason=1008, message="Message invalide")
                        return
                batch = reader.poll(timeout_ms=500, max_records=50)
                for record in batch.get(PARTITION, []):
                    value = json.loads(record.value)
                    value["cursor"] = f"k0-{record.offset}"
                    value["replayed"] = record.offset < end
                    ws.send(json.dumps(value, ensure_ascii=False))
        except ConnectionClosed:
            pass
        except (KafkaError, RedisError, OSError, ValueError):
            app.logger.exception("Diffusion live interrompue")
            try:
                ws.send(json.dumps({"type": "error", "message": "Flux interrompu : reconnexion nécessaire."}))
                ws.close()
            except Exception:
                pass
        finally:
            if reader is not None:
                reader.close(autocommit=False)
            try:
                r.zrem(PREFIX + "viewers", peer)
            except RedisError:
                pass
