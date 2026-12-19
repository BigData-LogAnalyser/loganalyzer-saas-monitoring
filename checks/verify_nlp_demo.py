"""Vérifier la lecture des enrichissements par l'application du laboratoire."""

from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.request import urlopen


ES = "http://127.0.0.1:49200"
WEB = "http://127.0.0.1:48000"
INDEX = "loganalyzer-logs-2099.01.01"
ROOT = Path(__file__).resolve().parents[1]


def get_json(url):
    with urlopen(url, timeout=20) as response:
        return json.load(response)


def main():
    if get_json(ES + "/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Cluster différent du laboratoire : arrêt.")

    if get_json(f"{ES}/{INDEX}/_count")["count"] != 7:
        raise SystemExit("Sept documents de démonstration attendus.")

    results = []
    for number in range(1, 8):
        identifier = f"nlp-demo-{number}"
        stored = get_json(f"{ES}/{INDEX}/_doc/{identifier}")["_source"]
        response = get_json(
            f"{WEB}/api/v1/logs/{identifier}?index={INDEX}"
        )

        if response["document"] != stored:
            raise SystemExit(f"Document différent dans l'API : {identifier}")
        if response["id"] != identifier or response["index"] != INDEX:
            raise SystemExit("Identifiant ou index incorrect dans l'API.")

        nlp = stored["loganalyzer"]["nlp"]
        for field in (
            "model_id", "model_sha256", "policy_id", "source_sha256",
            "analyzed_at", "decision", "entities", "evidence",
        ):
            if field not in nlp:
                raise SystemExit(f"Champ NLP absent : {field}")

        if number in (4, 5):
            expected_category = "auth_success" if number == 4 else "auth_failure"
            if (
                nlp["decision"] != "confirmed_by_explicit_evidence"
                or nlp["confirmed_category"] != expected_category
            ):
                raise SystemExit("Confirmation d'authentification incorrecte.")

        if number == 4:
            if "192.0.2.25" not in nlp["entities"]["ips"]:
                raise SystemExit("IPv4 manquante.")
            if "demo_user" not in nlp["entities"]["usernames"]:
                raise SystemExit("Utilisateur manquant.")

        if number == 5 and "2001:db8::25" not in nlp["entities"]["ips"]:
            raise SystemExit("IPv6 manquante.")

        if number == 6:
            if "demo@example.org" not in nlp["entities"]["emails"]:
                raise SystemExit("Courriel manquant.")
            if (
                "https://api.example.org/notifications"
                not in nlp["entities"]["urls"]
            ):
                raise SystemExit("URL manquante.")

        if number == 7:
            if (
                nlp["decision"] != "review_required"
                or nlp["confirmed_category"] is not None
                or "outcome_conflict" not in nlp["reasons"]
            ):
                raise SystemExit("Contradiction non signalée.")

        results.append({
            "id": identifier,
            "api_matches_elasticsearch": True,
            "decision": nlp["decision"],
        })
        print(f"OK — {identifier} : document et analyse accessibles par l'API")

    with urlopen(WEB + "/logs", timeout=20) as response:
        html = response.read().decode("utf-8")
    if (
        'id="log-nlp-panel"' not in html
        or "Analyse du message — à vérifier" not in html
    ):
        raise SystemExit("Panneau NLP ou mention à vérifier absent.")

    with urlopen(WEB + "/static/log_details.js", timeout=20) as response:
        javascript = response.read().decode("utf-8")
    if (
        "function renderNlp(" not in javascript
        or "renderNlp(data.document)" not in javascript
    ):
        raise SystemExit("Affichage JavaScript NLP absent.")

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "cluster": "loganalyzer-ml",
        "index": INDEX,
        "documents": results,
        "panel_served": True,
        "renderer_served": True,
        "limitations": [
            "Vérification HTTP et données, pas automatisation du navigateur.",
            "Affichage visuel vérifié séparément par l'utilisateur.",
            "Aucune validation du déploiement staging ou production.",
        ],
    }
    target = ROOT / "docs/ml/preuves/nlp/laboratory-integration.json"
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\nParcours Elasticsearch → API vérifié pour les sept documents.")
    print("Page et JavaScript NLP servis correctement.")
    print("Preuve :", target)


if __name__ == "__main__":
    main()
