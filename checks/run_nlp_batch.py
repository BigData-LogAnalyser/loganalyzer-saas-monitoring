"""Lot pilote SCRUM-39 : au plus 20 logs d'un index précis du laboratoire ML.

Depuis le dépôt : python checks/run_nlp_batch.py (préparer/relire la sélection)
Puis : python checks/run_nlp_batch.py --apply (avec venv-nlp-semantic).
La sélection est conservée ; les logs déjà analysés sont ignorés à la reprise.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "checks"))
from setup_ml import call  # noqa: E402 - import après préparation de sys.path
from ml.source_document import without_search_fields  # noqa: E402 - import après préparation de sys.path

INDEX = "loganalyzer-logs-ml-test-volume-v1"
LIMIT = 20
PLAN = ROOT / "docs/ml/preuves/nlp/batch-pilot-plan.json"
REPORT = ROOT / "docs/ml/preuves/nlp/batch-pilot-result.json"
BASE = Path.home() / ".local/state/loganalyzer/ml"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def source_hash(document):
    source = without_search_fields(document)
    source.setdefault("loganalyzer", {}).pop("nlp", None)
    return hashlib.sha256(canonical(source)).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def verify_lab():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Le laboratoire ML est requis.")
    call(f"/{INDEX}/_mapping")


def valid_plan(plan):
    if plan.get("environment") != "laboratoire-ml" or plan.get("index") != INDEX:
        raise RuntimeError("Plan différent du périmètre pilote autorisé.")
    rows = plan.get("documents", [])
    if not 1 <= len(rows) <= LIMIT:
        raise RuntimeError("Le lot doit contenir entre 1 et 20 logs.")
    if len({row["id"] for row in rows}) != len(rows):
        raise RuntimeError("Identifiants dupliqués dans le lot.")
    for row in rows:
        if not isinstance(row["id"], str) or not row["id"]:
            raise RuntimeError("Identifiant incorrect.")
        if not isinstance(row.get("source_sha256"), str) or len(row["source_sha256"]) != 64:
            raise RuntimeError("Empreinte source absente.")
    return rows


def prepare():
    if PLAN.exists():
        plan = json.loads(PLAN.read_text(encoding="utf-8"))
    else:
        response = call(f"/{INDEX}/_search", {
            "size": LIMIT, "sort": ["_doc"], "track_total_hits": True,
            "query": {"bool": {
                "filter": [{"exists": {"field": "message"}}],
                "must_not": [{"exists": {"field": "loganalyzer.nlp.policy_id"}}],
            }},
        }, "POST")
        if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
            raise RuntimeError("Lecture Elasticsearch incomplète.")
        plan = {
            "environment": "laboratoire-ml", "index": INDEX,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "eligible_at_selection": response["hits"]["total"]["value"],
            "documents": [
                {"id": hit["_id"], "source_sha256": source_hash(hit["_source"]),
                 "message": hit["_source"].get("message")}
                for hit in response["hits"]["hits"]
            ],
        }
        valid_plan(plan)
        save(PLAN, plan)
    rows = valid_plan(plan)
    print(f"Plan : {PLAN}\nIndex : {INDEX}\nSélection : {len(rows)} log(s)")
    for row in rows:
        print(row["id"], "—", row.get("message", ""))
    return plan


def apply(plan, reanalyze=False):
    rows = valid_plan(plan)
    mapping = json.loads((ROOT / "elasticsearch/ml/nlp-mapping.json")
                         .read_text(encoding="utf-8"))
    if not call(f"/{INDEX}/_mapping", mapping, "PUT").get("acknowledged"):
        raise RuntimeError("Mapping NLP non confirmé.")
    from ml.enrichment import NlpEnricher
    enricher = NlpEnricher(BASE)
    report = {
        "environment": "laboratoire-ml", "index": INDEX,
        "plan_sha256": hashlib.sha256(canonical(plan)).hexdigest(),
        "policy_id": enricher.policy_id,
        "started_at": datetime.now(timezone.utc).isoformat(), "results": [],
    }
    started = time.monotonic()
    save(REPORT, report)
    for row in rows:
        result = {"id": row["id"]}
        fatal = False
        try:
            key = quote(row["id"], safe="")
            hit = call(f"/{INDEX}/_doc/{key}")
            document = hit["_source"]
            if source_hash(document) != row["source_sha256"]:
                result["status"] = "source_changed"
            elif (not reanalyze and document.get("loganalyzer", {}).get("nlp", {}).get("policy_id")):
                result["status"] = "already_analyzed"
            else:
                enriched = enricher.enrich(document)
                if source_hash(enriched) != row["source_sha256"]:
                    raise RuntimeError("Modification des données sources par l’analyse.")
                call(
                    f"/{INDEX}/_update/{key}?if_seq_no={hit['_seq_no']}"
                    f"&if_primary_term={hit['_primary_term']}&refresh=wait_for",
                    {"doc": {"loganalyzer": {"nlp": enriched["loganalyzer"]["nlp"]}}},
                    "POST",
                )
                stored = call(f"/{INDEX}/_doc/{key}")["_source"]
                if canonical(without_search_fields(stored)) != canonical(without_search_fields(enriched)):
                    raise RuntimeError("Vérification après écriture échouée.")
                nlp = stored["loganalyzer"]["nlp"]
                result.update(status="analyzed", decision=nlp["decision"],
                              suggested_category=nlp.get("suggested_category"),
                              confirmed_category=nlp.get("confirmed_category"),
                              source_verified=True)
        except HTTPError as error:
            result.update(status="conflict" if error.code == 409 else "error",
                          error=f"HTTP {error.code}")
            fatal = error.code != 409
        except Exception as error:
            result.update(status="error", error=f"{type(error).__name__}: {error}")
            fatal = True
        report["results"].append(result)
        report["duration_seconds"] = round(time.monotonic() - started, 3)
        save(REPORT, report)
        print(result["id"], "—", result["status"], result.get("decision", ""), flush=True)
        if fatal:
            print("Lot interrompu après erreur ; les résultats sont conservés.")
            break
    counts = {}
    for result in report["results"]:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    report.update(counts=counts, selected=len(rows),
                  examined=len(report["results"]),
                  finished_at=datetime.now(timezone.utc).isoformat())
    save(REPORT, report)
    print("Bilan :", json.dumps(counts, ensure_ascii=False))
    print("Durée :", report["duration_seconds"], "s")
    print("Preuve :", REPORT)
    if any(key in counts for key in ("error", "conflict", "source_changed")):
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Analyser uniquement les identifiants du plan enregistré")
    parser.add_argument("--reanalyze", action="store_true",
                        help="Réanalyser les identifiants du plan existant")
    args = parser.parse_args()
    if args.reanalyze and not args.apply:
        parser.error("--reanalyze nécessite --apply.")
    verify_lab()
    if args.apply and not PLAN.exists():
        raise SystemExit("Préparez d’abord le plan sans --apply.")
    plan = prepare()
    if args.apply:
        apply(plan, reanalyze=args.reanalyze)
    else:
        print("Aucune demande créée, aucun mapping ou log modifié.")


if __name__ == "__main__":
    main()
