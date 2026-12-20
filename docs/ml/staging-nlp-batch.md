# Analyse historique par lots en staging

Les nouveaux imports sont analysés automatiquement depuis la date
d’activation persistée dans `/state/auto-imports-start.json`.

Pour les imports antérieurs, le programme `checks/staging_nlp_batch.py`
prépare un lot limité à 20 messages d’un index daté précis.
Il transmet les demandes au worker NLP existant, sans charger un autre modèle.

## Préparer la sélection

Depuis la racine du dépôt, remplacer la date de l’index :

```bash
docker exec -i loganalyzer-staging-nlp_worker-1 \
    python - --index loganalyzer-logs-2026.12.14 --limit 20 \
    < checks/staging_nlp_batch.py
```

Cette commande enregistre un plan dans `/state/nlp-batches/` lorsque
des logs sont éligibles. Elle ne crée aucune demande d’analyse.

## Envoyer le lot

Après lecture du plan :

```bash
docker exec -i loganalyzer-staging-nlp_worker-1 \
    python - --index loganalyzer-logs-2026.12.14 --limit 20 --apply \
    < checks/staging_nlp_batch.py
```

Les messages déjà analysés sont ignorés. Les demandes existantes
ne sont pas recréées, y compris lorsqu’elles sont en erreur.
Une erreur nécessite un diagnostic ; relancer le lot ne la réinitialise pas.

## Protections et limites

- Staging uniquement ; un index daté précis par plan.
- Entre 1 et 20 messages sélectionnés.
- Date d’ingestion antérieure à l’activation automatique.
- Empreintes des sources contrôlées avant création des demandes.
- Reprise du même plan sans remplacement des analyses existantes.
- `queued` confirme une demande enregistrée, pas une analyse terminée.
- Un plan conservé par index : une relance reprend cette sélection.
  La sélection automatique de lots successifs reste à ajouter.
- L’envoi du lot n’est pas atomique : les demandes créées avant une erreur
  restent enregistrées et peuvent être traitées.

## Validation effectuée

Deux messages synthétiques dans `loganalyzer-logs-2020.01.02` :
authentification réussie et échouée. Les catégories attendues ont été
produites et les données sources conservées.
Une seconde exécution a créé zéro demande.

Preuve locale :
`~/.local/state/loganalyzer/ml/staging-acceptance/historical-batch-result.json`.

## Arrêt et retour arrière

Sans `--apply`, aucune demande n’est créée.
Après envoi, supprimer ou revenir sur le programme ne retire pas les demandes
déjà enregistrées et n’efface pas les analyses produites.
