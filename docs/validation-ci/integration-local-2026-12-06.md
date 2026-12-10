# Intégration locale — 6 décembre 2026

Preuve résumée à partir de la sortie terminal fournie par l'utilisateur.

- Commande : `python3 checks/run_ci_integration.py`.
- Commit de base : `e6d5768` ; fichiers du lot d'intégration encore non commités lors de cet essai.
- Docker Compose : v5.1.3.
- Projet isolé : `loganalyzer-ci-d554572cea92`.
- Identifiant : `d554572cea924a669b2f4c7401c9b3ba`.
- Préparation : bases CI vides vérifiées, pipeline et template installés.
- Services Elasticsearch, MongoDB, Redis, Logstash, webapp et tracker : Healthy.
- Résultat ingestion : **12 scénarios réussis, 0 en échec**.
- Résultat pytest : **5 passed in 16.94s** ; le premier test reprend les 12 scénarios précédents.
- Nettoyage observé : six conteneurs, quatre volumes et un réseau supprimés.

Les cinq tests incluent recherche/détail/export/historique, liste des imports,
KPI et cache Redis réel, annulation et principales erreurs HTTP.

Rapports conservés localement dans :
`reports/integration-d554572cea924a669b2f4c7401c9b3ba/`.

Bilan d'ingestion :
`ingestion/bilan-20261206T170925Z-a2e5407e.json`.

Cette preuve valide l'essai local décrit. Elle ne constitue ni un résultat
GitHub Actions du job d'intégration, ni un test de charge ou de temps réel.
