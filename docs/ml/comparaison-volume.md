# SCRUM-39 — Comparaison des intervalles de volume

## Règle évaluée

Score supérieur ou égal à 25, avec filtre conservant les résultats
dont le volume courant est hors des bornes habituelles estimées.
Les résultats sans bornes disponibles sont conservés.

## Résultats avec filtre

| Période | Intervalle | Corrects | Manqués | Hors incident | Incidents repérés |
|---|---|---:|---:|---:|---:|
| Validation | 5 min | 48/48 | 0 | 1 | 2/2 |
| Validation | 15 min | 16/16 | 0 | 1 | 2/2 |
| Validation | 1 h | 4/4 | 0 | 1 | 2/2 |
| Test | 5 min | 40/54 | 14 | 0 | 4/4 |
| Test | 15 min | 16/18 | 2 | 0 | 4/4 |
| Test | 1 h | 4/5 | 1 | 0 | 4/4 |

Pour le test à une heure, un intervalle attendu n'est touché
par l'incident que pendant 30 minutes. Il n'a pas été signalé.

## Interprétation

Les quatre incidents de test ont été repérés avec chaque durée.
Certains intervalles appartenant aux incidents restent non signalés.
Les 14 intervalles manqués à 5 minutes ont tous un score inférieur à 25.

Les nombres bruts ne sont pas directement comparables :
la durée des intervalles et le nombre de résultats attendus diffèrent.
Les délais réels de notification ne sont pas mesurés par ces essais historiques.

Ces résultats sont limités au corpus synthétique utilisé.
Ils ne justifient pas de déclarer une durée universellement meilleure.
Les modèles continuent à s'adapter pendant la lecture des données.

Le filtre est évalué dans les scripts ; les vues Kibana montrent
les résultats Elastic bruts.
L'intégration applicative et les notifications restent à réaliser.
