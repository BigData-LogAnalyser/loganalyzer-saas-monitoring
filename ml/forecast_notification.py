"""Notification HTTP locale avec journal persistant contre les doublons."""
from http.client import HTTPConnection
import json
import math
import time
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit


def send_local_warning(
    alert, endpoint, journal, *, cooldown_seconds=0,
    incident_key=None, now_seconds=None,
):
    if alert.get("status") != "warning":
        return {"status": "not_sent"}

    identifier = alert.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("Identifiant d’alerte requis.")

    url = urlsplit(endpoint)
    if (
        url.scheme != "http"
        or url.hostname != "127.0.0.1"
        or url.username or url.password or url.fragment
    ):
        raise ValueError("Récepteur HTTP local 127.0.0.1 requis.")

    if (
        type(cooldown_seconds) not in (int, float)
        or not math.isfinite(cooldown_seconds) or cooldown_seconds < 0
    ):
        raise ValueError("Délai entre alertes incorrect.")
    if cooldown_seconds and (not isinstance(incident_key, str) or not incident_key):
        raise ValueError("Clé de regroupement requise.")
    current_time = time.time() if now_seconds is None else now_seconds
    if type(current_time) not in (int, float) or not math.isfinite(current_time):
        raise ValueError("Heure incorrecte.")

    payload = json.dumps(alert, ensure_ascii=False, allow_nan=False).encode()
    path = Path(journal)
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as database:
        database.execute(
            "CREATE TABLE IF NOT EXISTS deliveries "
            "(alert_id TEXT, endpoint TEXT, status TEXT, "
            "PRIMARY KEY(alert_id, endpoint))"
        )

        database.execute(
            "CREATE TABLE IF NOT EXISTS cooldowns "
            "(incident_key TEXT, endpoint TEXT, reserved_at REAL, "
            "PRIMARY KEY(incident_key, endpoint))"
        )
        database.execute("BEGIN IMMEDIATE")
        existing = database.execute(
            "SELECT status FROM deliveries WHERE alert_id=? AND endpoint=?",
            (identifier, endpoint),
        ).fetchone()
        if existing:
            return {"status": "already_recorded"}

        if cooldown_seconds:
            previous = database.execute(
                "SELECT reserved_at FROM cooldowns WHERE incident_key=? AND endpoint=?",
                (incident_key, endpoint),
            ).fetchone()
            if previous and current_time - previous[0] < cooldown_seconds:
                return {"status": "cooldown"}

        inserted = database.execute(
            "INSERT OR IGNORE INTO deliveries VALUES (?, ?, ?)",
            (identifier, endpoint, "sending"),
        ).rowcount
        if inserted and cooldown_seconds:
            database.execute(
                "INSERT OR REPLACE INTO cooldowns VALUES (?, ?, ?)",
                (incident_key, endpoint, current_time),
            )
        database.commit()
        if not inserted:
            return {"status": "already_recorded"}

        connection = HTTPConnection("127.0.0.1", url.port or 80, timeout=3)
        try:
            target = url.path or "/"
            if url.query:
                target += "?" + url.query
            connection.request(
                "POST", target, body=payload,
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            status = "delivered" if 200 <= response.status < 300 else "failed"
            response.close()
        except (OSError, TimeoutError):
            status = "uncertain"
        finally:
            connection.close()

        database.execute(
            "UPDATE deliveries SET status=? WHERE alert_id=? AND endpoint=?",
            (status, identifier, endpoint),
        )
        database.commit()
        return {"status": status}
