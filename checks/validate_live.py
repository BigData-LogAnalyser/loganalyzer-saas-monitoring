"""Contrôle réel WebSocket + source continue + confirmation ES. Conserve les logs créés."""
import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from simple_websocket import Client


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default="http://webapp:8000")
    parser.add_argument("--output", default="/results")
    args = parser.parse_args()
    api = args.api_url.rstrip("/")
    es = "http://{}:{}".format(os.getenv("ELASTICSEARCH_HOST", "elasticsearch"),
                               os.getenv("ELASTICSEARCH_PORT", "9200"))
    results, messages, ws = [], {}, None
    observer = None
    run_id = None

    def call(url, payload=None):
        req = Request(url, data=None if payload is None else json.dumps(
            payload).encode(), headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=5) as res:
                return res.status, json.load(res)
        except HTTPError as err:
            return err.code, json.load(err)

    def check(name, ok):
        results.append({"test": name, "ok": bool(ok)})
        print(("OK : " if ok else "ECHEC : ") + name, flush=True)
        if not ok:
            raise AssertionError(name)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report = {"started_at": stamp,
              "scope": ("simulation synthétique ; WebSocket natif ; "
                        "indexation confirmée par GET temps réel, pas visibilité search")}
    try:
        code, state = call(api + "/api/v1/live/status")
        check("worker disponible", code == 200 and state["worker_available"])
        check("pas de simulation déjà active", state["simulation"].get(
            "status") not in ("starting", "running", "draining"))
        code, _ = call(api + "/api/v1/live/start", {"rate": True})
        check("paramètre invalide refusé", code == 400)
        base_ws = api.replace("http://", "ws://").replace("https://", "wss://") + "/ws/live"
        ws = Client.connect(base_ws)
        check("connexion WebSocket établie", ws.connected)
        hello = json.loads(ws.receive(timeout=20))
        check("abonnement Kafka prêt", hello.get("type") == "snapshot")
        observer = Client.connect(base_ws)
        check("second abonnement Kafka prêt", json.loads(observer.receive(timeout=20)).get("type") == "snapshot")
        code, start = call(api + "/api/v1/live/start", {"rate": 10, "duration": 15, "scenario": "erreurs"})
        check("simulation démarrée", code == 202)
        run_id = start["stream_id"]
        code, _ = call(api + "/api/v1/live/start", {})
        check("double démarrage refusé", code == 409)
        deadline, reconnected, had_replay, last_snapshot = time.monotonic() + 60, False, False, None
        finished_at = None
        while time.monotonic() < deadline:
            raw = ws.receive(timeout=2)
            if raw is None:
                continue
            msg = json.loads(raw)
            if msg["type"] == "snapshot":
                last_snapshot = msg
                if msg["simulation"].get("stream_id") == run_id and msg["simulation"].get("status") == "finished":
                    finished_at = finished_at or time.monotonic()
                    if len(messages) == int(msg["simulation"]["sent"]):
                        break
            elif msg["type"] == "log" and msg["document"]["loganalyzer"]["live"]["stream_id"] == run_id:
                event_id = msg["document"]["event"]["id"]
                check("événement distinct : " + event_id.rsplit(":", 1)[-1], event_id not in messages)
                messages[event_id] = msg
                had_replay = had_replay or bool(msg.get("replayed"))
                if len(messages) == 4 and not reconnected:
                    cursor = msg["cursor"]
                    check("curseur Kafka reçu", cursor.startswith("k0-"))
                    ws.close()
                    time.sleep(.6)
                    ws = Client.connect(base_ws + "?after=" + cursor)
                    reconnected = True
        check("simulation terminée", last_snapshot and last_snapshot["simulation"].get("status") == "finished")
        metrics = last_snapshot["metrics"]
        check("reconnexion avec rattrapage", reconnected and had_replay)
        check("aucun événement non confirmé", metrics["unconfirmed"] == 0)
        check("tous les événements reçus", len(messages) == int(
            last_snapshot["simulation"]["sent"]) == metrics["indexed"])
        observed = []
        deadline = time.monotonic() + 15
        while len(observed) < len(messages) and time.monotonic() < deadline:
            raw = observer.receive(timeout=1)
            if raw:
                item = json.loads(raw)
                if item["type"] == "log" and item["document"]["loganalyzer"]["live"]["stream_id"] == run_id:
                    observed.append(item["document"]["event"]["id"])
        check("deux connexions reçoivent les mêmes événements dans le même ordre", observed == list(messages))
        check("cycles de sessions et requêtes terminés",
              metrics["active_requests"] == 0 and metrics["connected_users"] == 0)
        docs = [{"_index": m["index"], "_id": key} for key, m in messages.items()]
        code, found = call(es + "/_mget", {"docs": docs})
        check("événements présents dans Elasticsearch", code == 200 and all(d.get("found") for d in found["docs"]))
        check("aucun faux contexte de fichier importé", all(
            "upload_id" not in d["_source"]["loganalyzer"]
            and "file" not in d["_source"]["log"] for d in found["docs"]))
        values = sorted(m["latency_index_observed_ms"] for m in messages.values())
        def pct(q): return values[max(0, int(len(values) * q + .99999) - 1)]
        report["latency"] = {"samples": len(values), "p50_ms": pct(.5), "p95_ms": pct(.95), "max_ms": max(values),
                             "target_ms": 1000, "below_target": sum(v < 1000 for v in values),
                             "all_below_target": all(v < 1000 for v in values)}
        report["result"] = "OK" if report["latency"]["all_below_target"] else "FUNCTIONAL_OK_PERFORMANCE_FAIL"
        print("Latence : " + json.dumps(report["latency"]), flush=True)
        print("Interface, notifications desktop et pause/reprise : à vérifier manuellement séparément.")
    except Exception as err:
        report.update(result="FAIL", error=str(err))
        if run_id:
            try:
                call(api + "/api/v1/live/stop", {})
            except Exception:
                pass
    finally:
        for connection in (ws, observer):
            if connection:
                try:
                    connection.close()
                except Exception:
                    pass
        report.update(stream_id=run_id, tests=results, received=len(messages))
        folder = Path(args.output)
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / ("live-" + stamp + ".json")
        dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print("Bilan : " + str(dest), flush=True)
    if report["result"] != "OK":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
