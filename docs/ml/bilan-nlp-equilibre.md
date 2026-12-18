# SCRUM-39 — Bilan du candidat NLP équilibré

## Architecture

Les entités IP, courriels, utilisateurs et URL sont extraites
par des règles. Les valeurs variables sont normalisées pour
la représentation textuelle, sans remplacer le message original.

Le modèle sémantique multilingue préentraîné fonctionne sur CPU.
Ses poids ne sont pas réentraînés.
Ses représentations sont combinées à des caractéristiques TF-IDF.

Un classificateur propose le sujet. Un spécialiste de ce sujet
propose le résultat. Les deux déterminent une catégorie candidate.

L'apprentissage utilise 120 formulations, huit par catégorie,
pour quinze catégories. La validation de développement comporte
30 messages connus et 12 types inconnus.

## Politique figée

- Similarité avec la catégorie proposée : au moins 0,70.
- Écart entre les deux résultats les mieux scorés : au moins 0,20.
- Aucun seuil supplémentaire sur l'écart du sujet : 0.

La similarité et les écarts sont des indices, pas des preuves
du résultat métier ni des probabilités calibrées de justesse.

## Test synthétique séparé

| Mesure | Résultat |
|---|---:|
| Classement brut des connus | 30/30 |
| Connus corrects acceptés | 26/30 |
| Connus incorrects acceptés | 0 |
| Connus rejetés | 4 |
| Inconnus rejetés | 11/12 |
| Inconnus acceptés | 1/12 |
| Précision des propositions acceptées | 96.3% |

La notification lue est confondue avec la notification livrée.
Quatre messages connus, bien classés avant filtrage, sont rejetés.
Les paramètres n'ont pas été modifiés après lecture de ce test.

## Décision hybride

ml/log_decision.py sépare sujet, résultat, proposition et preuves.
Il exploite les champs ECS disponibles et signale les contradictions.
Un statut HTTP ne prouve pas à lui seul un résultat métier.

Les règles textuelles de confirmation couvrent actuellement
un ensemble limité de formulations d'authentification.
Les autres propositions ML ne deviennent pas automatiquement
des catégories confirmées.

Contrôles structurés : 6/6.
Ces contrôles fonctionnels ne sont pas des performances du modèle.

## Limites et intégration restante

- Corpus synthétique : généralisation aux logs réels non démontrée.
- Test rédigé dans le projet : pas un audit externe indépendant.
- Les inconnus restent des candidats à examiner.
- Aucun tag NLP appliqué aux documents indexés à ce stade.
- Consultation des groupes, récurrences et décisions à intégrer.
- Couverture des confirmations explicites encore partielle.
- Dépendances, tests et couverture CI à intégrer et vérifier.

## Preuves

- [Plan du test](preuves/nlp/balanced-final-test-plan.json)
- [Politique figée](preuves/nlp/balanced-final-frozen-policy.json)
- [Mesures](preuves/nlp/balanced-final-metrics.json)
- [Prédictions](preuves/nlp/balanced-final-predictions.json)
- [Contrôles structurés](preuves/nlp/balanced-final-structured-checks.json)
- [Versions des bibliothèques](preuves/nlp/balanced-environment.json)

Les modèles et corpus restent hors du dépôt, sous
~/.local/state/loganalyzer/ml/.
