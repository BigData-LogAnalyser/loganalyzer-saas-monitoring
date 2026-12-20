"""Consultation des documents Elasticsearch."""

import os
import re

from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ApiError
from elastic_transport import TransportError
from flask import Blueprint, current_app, jsonify, request


INDEX_PATTERN = re.compile(r"loganalyzer-logs-(?:\d{4}\.\d{2}\.\d{2}|ml-[a-z0-9]+(?:-[a-z0-9]+)*)")


def elasticsearch_client():
    host = os.environ.get("ELASTICSEARCH_HOST", "elasticsearch")
    port = int(os.environ.get("ELASTICSEARCH_PORT", "9200"))
    url = os.environ.get("ELASTICSEARCH_URL", f"http://{host}:{port}")

    return Elasticsearch(url, request_timeout=10, max_retries=0)


def json_error(code, message, status):
    response = jsonify(error={"code": code, "message": message})
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response


def register_log_actions(app):
    actions = Blueprint("log_actions", __name__)

    @actions.get("/api/v1/logs/<string:log_id>")
    def get_log_detail(log_id):
        if set(request.args) - {"index"}:
            return json_error(
                "INVALID_PARAMETER",
                "Seul le paramètre index est accepté.",
                400,
            )

        if len(request.args.getlist("index")) > 1:
            return json_error(
                "INVALID_PARAMETER",
                "Le paramètre index ne doit être fourni qu'une seule fois.",
                400,
            )

        index = request.args.get("index")

        if index is not None and not INDEX_PATTERN.fullmatch(index):
            return json_error(
                "INVALID_PARAMETER",
                "Fournissez un index de logs daté ou un index de laboratoire ML autorisé.",
                400,
            )

        if len(log_id) > 200:
            return json_error(
                "LOG_NOT_FOUND",
                "Ce log est introuvable. Il a peut-être été supprimé.",
                404,
            )

        try:
            with elasticsearch_client() as client:
                result = client.search(
                    index=index or "loganalyzer-logs-*",
                    query={"ids": {"values": [log_id]}},
                    size=2,
                    track_total_hits=True,
                    allow_no_indices=True,
                    ignore_unavailable=True,
                    allow_partial_search_results=False,
                    timeout="5s",
                )

            if (
                result.get("timed_out")
                or result.get("_shards", {}).get("failed", 0)
            ):
                raise RuntimeError("Résultat Elasticsearch incomplet.")

        except (ApiError, TransportError, RuntimeError):
            current_app.logger.exception("Échec de consultation d'un log")
            return json_error(
                "DETAIL_UNAVAILABLE",
                "Le détail du log est temporairement indisponible.",
                503,
            )

        total = result["hits"]["total"]["value"]

        if total == 0:
            return json_error(
                "LOG_NOT_FOUND",
                "Ce log est introuvable. Il a peut-être été supprimé.",
                404,
            )

        if total > 1:
            return json_error(
                "AMBIGUOUS_LOG",
                "Cet identifiant existe dans plusieurs index. "
                "Précisez le paramètre index.",
                409,
            )

        hit = result["hits"]["hits"][0]

        response = jsonify(
            id=hit["_id"],
            index=hit["_index"],
            document=hit["_source"],
            analysis_available=(
                (
                    os.environ.get("NLP_REQUESTS_ENABLED") == "1"
                    or os.environ.get("NLP_DEMO_REQUESTS_ENABLED") == "1"
                )
                and os.environ.get(
                    "NLP_EXPECTED_CLUSTER", "loganalyzer-ml"
                ) in {"loganalyzer-ml", "loganalyzer-staging", "loganalyzer-production"}
                and re.fullmatch(
                    r"loganalyzer-logs-\d{4}\.\d{2}\.\d{2}", hit["_index"]
                ) is not None
                and isinstance(hit["_source"].get("message"), str)
                and bool(hit["_source"]["message"].strip())
                and not hit["_source"].get("loganalyzer", {}).get("nlp")
            ),
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @actions.get("/api/v1/log-groups/<string:group_id>")
    def get_log_group(group_id):
        if (
            set(request.args) - {"index", "page"}
            or any(len(request.args.getlist(key)) != 1 for key in request.args)
        ):
            return json_error(
                "INVALID_PARAMETER", "Paramètres de groupe incorrects.", 400
            )

        index = request.args.get("index", "")
        page_text = request.args.get("page", "1")
        if (
            not re.fullmatch(r"[a-f0-9]{64}", group_id)
            or not INDEX_PATTERN.fullmatch(index)
            or not re.fullmatch(r"[1-9][0-9]{0,2}", page_text)
        ):
            return json_error(
                "INVALID_PARAMETER", "Groupe, index ou page incorrect.", 400
            )

        page = int(page_text)
        page_size = 20
        if page > 500:
            return json_error(
                "INVALID_PARAMETER", "Page hors limite.", 400
            )

        try:
            with elasticsearch_client() as client:
                result = client.search(
                    index=index,
                    query={"term": {"loganalyzer.nlp.group.id": group_id}},
                    size=page_size,
                    from_=(page - 1) * page_size,
                    sort=[
                        {"@timestamp": "asc"},
                        {"event.id": {"order": "asc", "missing": "_last"}},
                    ],
                    track_total_hits=True,
                    allow_no_indices=True,
                    ignore_unavailable=True,
                    allow_partial_search_results=False,
                    timeout="5s",
                    aggs={
                        "first_seen": {"min": {"field": "@timestamp"}},
                        "last_seen": {"max": {"field": "@timestamp"}},
                    },
                )

            if (
                result.get("timed_out")
                or result.get("_shards", {}).get("failed", 0)
            ):
                raise RuntimeError("Consultation du groupe incomplète.")

        except (ApiError, TransportError, RuntimeError):
            current_app.logger.exception("Échec de consultation d'un groupe")
            return json_error(
                "GROUP_UNAVAILABLE",
                "Les messages du groupe sont temporairement indisponibles.",
                503,
            )

        total = result["hits"]["total"]["value"]
        if total == 0:
            return json_error(
                "GROUP_NOT_FOUND", "Ce groupe est introuvable dans cet index.", 404
            )

        aggregations = result.get("aggregations", {})
        response = jsonify(
            group_id=group_id,
            index=index,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size,
            accessible_pages=min(500, (total + page_size - 1) // page_size),
            first_seen=aggregations.get("first_seen", {}).get("value_as_string"),
            last_seen=aggregations.get("last_seen", {}).get("value_as_string"),
            items=[
                {
                    "id": hit["_id"],
                    "index": hit["_index"],
                    "document": hit["_source"],
                }
                for hit in result["hits"]["hits"]
            ],
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    # SCRUM39_NLP_REQUESTS_V1
    import hashlib
    from datetime import datetime, timezone
    from elasticsearch import ConflictError, NotFoundError

    queues = {
        "loganalyzer-ml": "loganalyzer-ml-nlp-requests-v1",
        "loganalyzer-staging": "loganalyzer-staging-nlp-requests-v1",
        "loganalyzer-production": "loganalyzer-production-nlp-requests-v1",
    }

    def nlp_request_key(index, log_id):
        return hashlib.sha256((index + "\0" + log_id).encode()).hexdigest()

    @actions.route("/api/v1/logs/<string:log_id>/analysis", methods=["GET", "POST"])
    def nlp_analysis_request(log_id):
        if (
            os.environ.get("NLP_REQUESTS_ENABLED") != "1"
            and os.environ.get("NLP_DEMO_REQUESTS_ENABLED") != "1"
        ):
            return json_error("NLP_DISABLED", "Analyse ponctuelle non activée.", 404)
        expected_cluster = os.environ.get(
            "NLP_EXPECTED_CLUSTER", "loganalyzer-ml"
        )
        if expected_cluster not in queues:
            return json_error("NLP_DISABLED", "Environnement NLP non autorisé.", 503)
        queue_index = queues[expected_cluster]
        target_index = request.args.get("index", "")
        if (set(request.args) != {"index"}
            or len(request.args.getlist("index")) != 1
            or not re.fullmatch(
                r"loganalyzer-logs-\d{4}\.\d{2}\.\d{2}", target_index
            )
                or not log_id.strip() or len(log_id) > 200):
            return json_error("INVALID_PARAMETER", "Un index de logs daté et un identifiant sont requis.", 400)
        if request.method == "POST":
            # Une requête JSON ne peut pas être soumise par un formulaire tiers.
            # Aucun CORS n'est ajouté pour cette route.
            if request.mimetype != "application/json":
                return json_error("INVALID_PARAMETER", "Une demande JSON est requise.", 415)
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                return json_error("INVALID_ORIGIN", "Origine de la demande refusée.", 403)
            if request.get_json(silent=True) != {}:
                return json_error("INVALID_PARAMETER", "Le corps doit être un objet JSON vide.", 400)

        try:
            with elasticsearch_client() as client:
                if client.info().get("cluster_name") != expected_cluster:
                    return json_error("WRONG_CLUSTER", "Cluster différent de l’environnement NLP autorisé.", 503)
                client.get(index=target_index, id=log_id)
                mapping = client.indices.get_mapping(index=queue_index)
                if mapping[queue_index]["mappings"].get("_meta", {}).get("purpose") != "scrum39-nlp-requests":
                    return json_error("INVALID_QUEUE", "File d’analyse non reconnue.", 503)
                key = nlp_request_key(target_index, log_id)
                try:
                    previous = client.get(index=queue_index, id=key)
                except NotFoundError:
                    previous = None

                if request.method == "GET":
                    job = previous["_source"] if previous else {"status": "not_requested"}
                elif previous and previous["_source"].get("status") in {"queued", "running"}:
                    job = previous["_source"]
                else:
                    job = {
                        "status": "queued", "target_index": target_index,
                        "log_id": log_id,
                        "requested_at": datetime.now(timezone.utc).isoformat(),
                    }
                    options = (
                        {"if_seq_no": previous["_seq_no"],
                         "if_primary_term": previous["_primary_term"]}
                        if previous else {"op_type": "create"}
                    )
                    client.index(index=queue_index, id=key, document=job,
                                 refresh="wait_for", **options)
        except ConflictError:
            return json_error("REQUEST_CONFLICT", "Une demande existe déjà. Actualisez son état.", 409)
        except (ApiError, TransportError, KeyError):
            current_app.logger.exception("Demande NLP indisponible")
            return json_error(
                "NLP_UNAVAILABLE", "Analyse indisponible : vérifiez le programme NLP et le log demandé.", 503
            )

        response = jsonify(status=job["status"], error=job.get("error"),
                           requested_at=job.get("requested_at"),
                           finished_at=job.get("finished_at"))
        response.status_code = 202 if request.method == "POST" else 200
        response.headers["Cache-Control"] = "no-store"
        return response

    # SCRUM39_ANOMALY_SOURCES

    @actions.get("/api/v1/ml/anomaly-sources")
    def anomaly_sources():
        import json
        from pathlib import Path

        if (
            set(request.args) != {"job", "record", "page"}
            or any(len(request.args.getlist(key)) != 1 for key in request.args)
        ):
            return json_error("INVALID_PARAMETER", "Paramètres incorrects.", 400)

        record_text = request.args["record"]
        page_text = request.args["page"]
        if (
            not re.fullmatch(r"[0-9]{1,6}", record_text)
            or not re.fullmatch(r"[1-9][0-9]{0,2}", page_text)
        ):
            return json_error("INVALID_PARAMETER", "Numéro incorrect.", 400)

        page = int(page_text)
        if page > 200:
            return json_error("INVALID_PARAMETER", "Page hors limites.", 400)

        try:
            catalog = json.loads(
                (Path(current_app.static_folder) / "ml/anomalies.json")
                .read_text(encoding="utf-8")
            )
            job = next(
                (item for item in catalog["jobs"]
                 if item["job_id"] == request.args["job"]),
                None,
            )
            position = int(record_text)
            if job is None or position >= len(job["records"]):
                return json_error("NOT_FOUND", "Résultat introuvable.", 404)

            if len(job["datafeeds"]) != 1:
                return json_error("SOURCE_UNAVAILABLE", "Provenance ambiguë.", 503)

            record = job["records"][position]
            feed = job["datafeeds"][0]
            if record.get("partition_field_name") != "service.name":
                return json_error("SOURCE_UNAVAILABLE", "Analyse non prise en charge.", 503)

            start = record["timestamp"]
            end = start + record["bucket_span"] * 1000
            filters = [
                feed.get("query", {"match_all": {}}),
                {"range": {"@timestamp": {"gte": start, "lt": end}}},
                {"term": {"service.name": record["partition_field_value"]}},
            ]

            with elasticsearch_client() as client:
                if client.info().get("cluster_name") != "loganalyzer-ml":
                    return json_error("WRONG_CLUSTER", "Vue réservée au laboratoire.", 503)
                result = client.search(
                    index=feed["indices"],
                    query={"bool": {"filter": filters}},
                    from_=(page - 1) * 50,
                    size=50,
                    sort=[{"@timestamp": "asc"}],
                    track_total_hits=True,
                    allow_partial_search_results=False,
                    timeout="5s",
                )

            if result.get("timed_out") or result.get("_shards", {}).get("failed", 0):
                raise RuntimeError("Lecture incomplète.")

            total = result["hits"]["total"]
            if total["relation"] != "eq":
                raise RuntimeError("Total incomplet.")
            response = jsonify(
                source_kind=(
                    "Mesures HTTP regroupées"
                    if job["job_id"] == "loganalyzer-http-error-rate-5m-v2"
                    else "Logs sources"
                ),
                start=start,
                end_exclusive=end,
                service=record["partition_field_value"],
                total=total["value"],
                page=page,
                page_size=50,
                items=[
                    {"index": hit["_index"], "id": hit["_id"], "document": hit["_source"]}
                    for hit in result["hits"]["hits"]
                ],
            )
            response.headers["Cache-Control"] = "no-store"
            return response
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ApiError, TransportError):
            current_app.logger.exception("Lecture des sources ML impossible")
            return json_error("SOURCE_UNAVAILABLE", "Sources temporairement indisponibles.", 503)

    # SCRUM39_HUMAN_REVIEW

    @actions.route("/api/v1/ml/message-review", methods=["GET", "POST"])
    def message_review():
        from datetime import datetime, timezone
        import hashlib
        from uuid import UUID

        from pymongo import MongoClient
        from pymongo.errors import DuplicateKeyError, PyMongoError

        expected_cluster = os.environ.get(
            "NLP_EXPECTED_CLUSTER", "loganalyzer-ml"
        )
        databases = {
            "loganalyzer-ml": "loganalyzer_ml",
            "loganalyzer-staging": "loganalyzer_staging",
        }
        database_name = databases.get(expected_cluster)
        enabled = (
            os.environ.get("NLP_REVIEWS_ENABLED") == "1"
            or (
                expected_cluster == "loganalyzer-ml"
                and os.environ.get("NLP_DEMO_REQUESTS_ENABLED") == "1"
            )
        )
        if (
            not enabled
            or database_name is None
            or os.environ.get("MONGODB_DATABASE") != database_name
        ):
            return json_error(
                "REVIEW_DISABLED",
                "Vérification humaine non activée dans cet environnement.",
                404,
            )

        if (
            set(request.args) != {"index", "event_id"}
            or any(len(request.args.getlist(key)) != 1 for key in request.args)
        ):
            return json_error("INVALID_PARAMETER", "Paramètres incorrects.", 400)

        index = request.args["index"]
        event_id = request.args["event_id"]
        if not INDEX_PATTERN.fullmatch(index) or not event_id.strip() or len(event_id) > 200:
            return json_error("INVALID_PARAMETER", "Index ou événement incorrect.", 400)

        payload = None
        if request.method == "POST":
            if request.mimetype != "application/json":
                return json_error("INVALID_PARAMETER", "Une demande JSON est requise.", 415)
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                return json_error("INVALID_ORIGIN", "Origine refusée.", 403)
            payload = request.get_json(silent=True)
            categories = {
                "auth_success", "auth_failure", "notification_success",
                "notification_failure", "notification_pending", "sql_normal",
                "sql_slow", "sql_cancelled", "sql_failure", "report_ready",
                "report_pending", "report_failure", "connector_success",
                "connector_retry", "connector_disabled", "undetermined",
            }
            if (
                not isinstance(payload, dict)
                or set(payload) != {"category", "source_sha256", "request_id"}
                or not isinstance(payload.get("category"), str)
                or payload["category"] not in categories
                or not isinstance(payload.get("source_sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", payload["source_sha256"])
            ):
                return json_error("INVALID_PARAMETER", "Vérification incorrecte.", 400)
            try:
                UUID(payload["request_id"])
            except (ValueError, TypeError, AttributeError):
                return json_error("INVALID_PARAMETER", "Identifiant de demande incorrect.", 400)

        try:
            import json
            from copy import deepcopy

            with elasticsearch_client() as client:
                if client.info().get("cluster_name") != expected_cluster:
                    return json_error(
                        "WRONG_CLUSTER",
                        "Cluster différent de l’environnement de vérification.",
                        503,
                    )
                result = client.search(
                    index=index, query={"term": {"event.id": event_id}},
                    size=2, track_total_hits=True,
                    allow_partial_search_results=False, timeout="5s",
                )
            if result.get("timed_out") or result.get("_shards", {}).get("failed", 0):
                raise RuntimeError("Lecture incomplète.")
            total = result["hits"]["total"]
            if total["relation"] != "eq" or total["value"] > 1:
                return json_error("AMBIGUOUS_LOG", "Événement ambigu.", 409)
            if not total["value"]:
                return json_error("LOG_NOT_FOUND", "Événement introuvable.", 404)

            hit = result["hits"]["hits"][0]
            source = deepcopy(hit["_source"])
            metadata = source.get("loganalyzer", {})
            analysis = metadata.get("nlp", {})
            if not isinstance(analysis, dict) or not analysis:
                return json_error("ANALYSIS_REQUIRED", "Analyse NLP absente.", 409)
            for field in ("nlp", "search_text", "search_values"):
                metadata.pop(field, None)
            fingerprint = hashlib.sha256(json.dumps(
                source, sort_keys=True, ensure_ascii=False,
                separators=(",", ":"), allow_nan=False,
            ).encode()).hexdigest()

            identity = {
                "index": index, "log_id": hit["_id"], "source_sha256": fingerprint,
            }
            with MongoClient(
                host=os.environ.get("MONGODB_HOST", "mongodb"),
                port=int(os.environ.get("MONGODB_PORT", "27017")),
                serverSelectionTimeoutMS=3000,
                connectTimeoutMS=3000, socketTimeoutMS=5000,
            ) as mongo:
                collection = mongo[database_name]["nlp_reviews"]
                if payload is not None:
                    if payload["source_sha256"] != fingerprint:
                        return json_error("SOURCE_CHANGED", "Le log a changé. Rouvrez sa fiche.", 409)
                    row = {
                        "_id": payload["request_id"],
                        **identity,
                        "category": payload["category"],
                        "reviewed_at": datetime.now(timezone.utc).isoformat(),
                        "model_policy_id": analysis.get("policy_id"),
                        "model_suggestion": analysis.get("suggested_category"),
                        "scope": (
                            "staging_without_authenticated_reviewer"
                            if expected_cluster == "loganalyzer-staging"
                            else "laboratory_without_authenticated_reviewer"
                        ),
                        "eligible_for_training": False,
                    }
                    try:
                        collection.insert_one(row)
                    except DuplicateKeyError:
                        previous = collection.find_one({"_id": row["_id"]})
                        if not previous or any(
                            previous.get(key) != row.get(key)
                            for key in (*identity, "category")
                        ):
                            return json_error("REQUEST_CONFLICT", "Demande déjà utilisée.", 409)

                review = collection.find_one(
                    identity, sort=[("reviewed_at", -1), ("_id", -1)],
                )
            response = jsonify(source_sha256=fingerprint, review=review)
            response.headers["Cache-Control"] = "no-store"
            return response
        except (ApiError, TransportError, PyMongoError, OSError, ValueError,
                KeyError, TypeError, RuntimeError):
            current_app.logger.exception("Vérification humaine indisponible")
            return json_error("REVIEW_UNAVAILABLE", "Vérification temporairement indisponible.", 503)

    app.register_blueprint(actions)
