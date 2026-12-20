"""Programme NLP ponctuel du laboratoire, séparé de Flask.

Démarrer avec le Python venv-nlp-semantic. Un verrou empêche deux instances
sur le même poste. Une demande interrompue est reprise au redémarrage.
"""
import argparse
import os
import re
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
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

EXPECTED_CLUSTER = os.environ.get(
    "NLP_EXPECTED_CLUSTER", "loganalyzer-ml"
)
QUEUES = {
    "loganalyzer-ml": "loganalyzer-ml-nlp-requests-v1",
    "loganalyzer-staging": "loganalyzer-staging-nlp-requests-v1",
    "loganalyzer-production": "loganalyzer-production-nlp-requests-v1",
}
if EXPECTED_CLUSTER not in QUEUES:
    raise RuntimeError("Environnement NLP non autorisé.")
QUEUE = QUEUES[EXPECTED_CLUSTER]
INDEX = "loganalyzer-logs-2099.01.02"
BASE = Path(os.environ.get(
    "NLP_ASSETS_DIR", str(Path.home() / ".local/state/loganalyzer/ml")
))
RUN_DIR = Path(os.environ.get("NLP_RUN_DIR", str(BASE)))


def now():
    return datetime.now(timezone.utc).isoformat()


def verify_worker_environment():
    """Contrôler le cluster sans dépendre d’un ancien index de démonstration."""
    if call("/").get("cluster_name") != EXPECTED_CLUSTER:
        raise RuntimeError("Cluster différent de l’environnement NLP autorisé.")


def ensure_queue():
    if call("/").get("cluster_name") != EXPECTED_CLUSTER:
        raise RuntimeError("Cluster différent de l’environnement NLP autorisé.")
    try:
        mapping = call(f"/{QUEUE}/_mapping")
    except HTTPError as exc:
        if exc.code != 404:
            raise
        try:
            call(f"/{QUEUE}", {
                "settings": {"number_of_shards": 1, "number_of_replicas": 0},
                "mappings": {
                    "dynamic": "strict",
                    "_meta": {"purpose": "scrum39-nlp-requests"},
                    "properties": {
                        "status": {"type": "keyword"},
                        "target_index": {"type": "keyword"},
                        "log_id": {"type": "keyword"},
                        "requested_at": {"type": "date"},
                        "started_at": {"type": "date"},
                        "finished_at": {"type": "date"},
                        "error": {"type": "keyword", "index": False},
                    },
                },
            }, "PUT")
        except HTTPError as create_error:
            if create_error.code != 400:
                raise
        mapping = call(f"/{QUEUE}/_mapping")
    if mapping[QUEUE]["mappings"].get("_meta", {}).get("purpose") != "scrum39-nlp-requests":
        raise RuntimeError("Index de demandes non reconnu.")


def save_job(hit, job):
    key = quote(hit["_id"], safe="")
    return call(
        f"/{QUEUE}/_doc/{key}?if_seq_no={hit['_seq_no']}"
        f"&if_primary_term={hit['_primary_term']}&refresh=wait_for",
        job, "PUT",
    )


# SCRUM39_AUTO_IMPORTS_V1


def verify_request_target(index):
    if call("/").get("cluster_name") != EXPECTED_CLUSTER:
        raise RuntimeError("Cluster différent de l’environnement NLP autorisé.")
    if index != INDEX and not re.fullmatch(r"loganalyzer-logs-\d{4}\.\d{2}\.\d{2}", index):
        raise RuntimeError("Index NLP non autorisé.")
    mapping = call(f"/{index}/_mapping")[index]["mappings"]
    properties = (mapping.get("properties", {}).get("loganalyzer", {})
                  .get("properties", {}).get("nlp", {}).get("properties", {}))
    if "policy_id" not in properties or "source_sha256" not in properties:
        raise RuntimeError("Mapping NLP absent de l’index demandé.")


def auto_import_start():
    """Conserver la première activation, sans la déplacer au redémarrage."""
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    path = RUN_DIR / "auto-imports-start.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {"cluster": EXPECTED_CLUSTER, "start": now()}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8",
        )
        temporary.replace(path)
    if not isinstance(data, dict) or data.get("cluster") != EXPECTED_CLUSTER:
        raise ValueError("État d’automatisation incompatible avec ce cluster.")
    start = data.get("start")
    if not isinstance(start, str):
        raise ValueError("Date d’activation incorrecte.")
    if datetime.fromisoformat(start.replace("Z", "+00:00")).utcoffset() is None:
        raise ValueError("La date d’activation doit préciser son fuseau.")
    return start


def auto_enqueue(service=None, *, ingested_since=None, max_new=100):
    """Découvrir les nouveaux logs importés, sans les analyser ici.

    Le parcours scroll visite toutes les pages. Une demande existante, y compris
    une erreur, n'est pas recréée automatiquement. Cela évite les boucles d'échec.
    """
    if call("/").get("cluster_name") != EXPECTED_CLUSTER:
        raise RuntimeError("Cluster différent de l’environnement NLP autorisé.")
    if service is None and ingested_since is None:
        raise ValueError("Une date d’activation est requise pour tous les services.")
    if type(max_new) is not int or not 1 <= max_new <= 1000:
        raise ValueError("La limite doit être un entier entre 1 et 1000.")
    filters = [
        {"exists": {"field": "loganalyzer.upload_id"}},
        {"exists": {"field": "message"}},
    ]
    if service is not None:
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", service):
            raise ValueError("Nom de service incorrect.")
        filters.append({"term": {"service.name": service}})
    if ingested_since is not None:
        moment = datetime.fromisoformat(ingested_since.replace("Z", "+00:00"))
        if moment.utcoffset() is None:
            raise ValueError("La date de départ doit préciser son fuseau.")
        filters.append({"range": {"event.ingested": {"gte": ingested_since}}})

    scroll_id = None
    created = 0
    verified = set()
    try:
        response = call(
            "/loganalyzer-logs-*/_search?scroll=1m&allow_partial_search_results=false",
            {"size": 100, "sort": ["_doc"], "_source": False,
             "query": {"bool": {
                 "filter": filters,
                 "must_not": [{"exists": {"field": "loganalyzer.nlp.policy_id"}}],
             }}}, "POST",
        )
        while True:
            scroll_id = response.get("_scroll_id", scroll_id)
            if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
                raise RuntimeError("Découverte des logs importés incomplète.")
            hits = response["hits"]["hits"]
            if not hits:
                break
            for hit in hits:
                target = hit["_index"]
                if not re.fullmatch(r"loganalyzer-logs-\d{4}\.\d{2}\.\d{2}", target):
                    continue
                if target not in verified:
                    verify_request_target(target)
                    verified.add(target)
                identifier = hit["_id"]
                key = hashlib.sha256((target + "\0" + identifier).encode()).hexdigest()
                job = {"status": "queued", "target_index": target,
                       "log_id": identifier, "requested_at": now()}
                try:
                    call(f"/{QUEUE}/_create/{key}?refresh=wait_for", job, "PUT")
                    created += 1
                    if created >= max_new:
                        break
                except HTTPError as error:
                    if error.code != 409:
                        raise
            if created >= max_new:
                break
            if not scroll_id:
                raise RuntimeError("Pagination Elasticsearch absente.")
            response = call("/_search/scroll", {
                "scroll": "1m", "scroll_id": scroll_id,
            }, "POST")
    finally:
        if scroll_id:
            try:
                call("/_search/scroll", {"scroll_id": [scroll_id]}, "DELETE")
            except HTTPError as error:
                if error.code != 404:
                    raise
    if created:
        scope = service or "tous les services"
        print(f"Import automatique — {created} demande(s) ajoutée(s) pour {scope}.", flush=True)
    return created


def process(hit, enricher, canonical, verify_target):
    job = dict(hit["_source"])
    target_index = job.get("target_index", "")
    verify_request_target(target_index)
    expected_key = hashlib.sha256((target_index + "\0" + job["log_id"]).encode()).hexdigest()
    if hit["_id"] != expected_key:
        raise RuntimeError("Identifiant de demande incorrect.")
    verify_target()
    job.update(status="running", started_at=now())
    claimed = save_job(hit, job)
    hit = {**hit, "_seq_no": claimed["_seq_no"],
           "_primary_term": claimed["_primary_term"]}
    try:
        key = quote(job["log_id"], safe="")
        document = call(f"/{target_index}/_doc/{key}")
        source = document["_source"]
        enriched = enricher.enrich(source)
        # L'analyse ne doit modifier que loganalyzer.nlp.
        original = deepcopy(source)
        original.setdefault("loganalyzer", {}).pop("nlp", None)
        checked = deepcopy(enriched)
        checked["loganalyzer"].pop("nlp", None)
        if canonical(original) != canonical(checked):
            raise RuntimeError("Les données sources ont changé pendant l’analyse.")
        call(
            f"/{target_index}/_update/{key}?if_seq_no={document['_seq_no']}"
            f"&if_primary_term={document['_primary_term']}&refresh=wait_for",
            {"doc": {"loganalyzer": {"nlp": enriched["loganalyzer"]["nlp"]}}},
            "POST",
        )
        stored = call(f"/{target_index}/_doc/{key}")["_source"]
        if canonical(without_search_fields(stored)) != canonical(without_search_fields(enriched)):
            raise RuntimeError("Vérification après écriture échouée.")
        job.update(status="completed", finished_at=now())
        print("Analysé :", job["log_id"], flush=True)
    except Exception as exc:
        job.update(status="error", finished_at=now(),
                   error="Analyse échouée. Consultez le terminal NLP puis réessayez.")
        print(f"Erreur pour {job['log_id']} : {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
    save_job(hit, job)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init-only", action="store_true",
                        help="Créer uniquement la file de demandes")
    parser.add_argument("--once", action="store_true",
                        help="Traiter au plus dix demandes puis quitter")
    automatic = parser.add_mutually_exclusive_group()
    automatic.add_argument(
        "--auto-service",
        help="Analyser automatiquement les imports du service choisi",
    )
    automatic.add_argument(
        "--auto-imports", action="store_true",
        help="Analyser les nouveaux imports de tous les services",
    )
    args = parser.parse_args()
    if args.auto_service and not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", args.auto_service):
        parser.error("Nom de service incorrect.")
    ensure_queue()
    if args.init_only:
        print("File de demandes prête.")
        return
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with (RUN_DIR / "nlp-request-worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Un programme de demandes NLP fonctionne déjà sur ce poste.")
        from ml.enrichment import NlpEnricher, canonical
        verify_target = verify_worker_environment
        verify_target()
        activation = auto_import_start() if args.auto_imports else None
        if activation:
            print("Automatisation des imports depuis :", activation, flush=True)
        enricher = NlpEnricher(BASE)
        print("Programme NLP prêt — Ctrl+C pour arrêter.", flush=True)
        try:
            while True:
                if args.auto_imports:
                    auto_enqueue(ingested_since=activation)
                elif args.auto_service:
                    auto_enqueue(args.auto_service)
                response = call(f"/{QUEUE}/_search", {
                    "size": 10, "seq_no_primary_term": True,
                    "query": {"terms": {"status": ["queued", "running"]}},
                    "sort": [{"requested_at": "asc"}],
                }, "POST")
                if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
                    raise RuntimeError("Lecture de la file incomplète.")
                for hit in response["hits"]["hits"]:
                    process(hit, enricher, canonical, verify_target)
                if args.once:
                    return
                time.sleep(2)
        except KeyboardInterrupt:
            print("\nProgramme NLP arrêté. Les demandes seront reprises au redémarrage.")


if __name__ == "__main__":
    main()
