# SCRUM-39 — Première validation des lenteurs

Deux analyses high_mean sur event.duration, par service,
avec des intervalles de 5 minutes.
Les analyses HTTP et SQL utilisent des données séparées.

Apprentissage : du 1 au 15 novembre 2026, fin exclue.
Validation : du 15 au 22 novembre 2026, fin exclue.
Toutes les dates sont en UTC.

| Analyse | Avec données | Corrects | Manqués | Hors incident |
|---|---:|---:|---:|---:|
| http-latency | 24 | 24 | 0 | 8 |
| sql-latency | 22 | 22 | 0 | 12 |

Le seuil de 25 est évalué sur les résultats bruts.
Le filtre du volume n'est pas appliqué automatiquement aux lenteurs.
Les intervalles sans donnée sont comptés séparément.
Le rappel concerne uniquement les intervalles avec données.

Le décalage jusqu'au premier intervalle signalé ne mesure pas
le délai réel d'une notification.
Le modèle continue à s'adapter pendant l'analyse.

Les requêtes lentes isolées peuvent être masquées par une moyenne.
Ces analyses ne constituent donc pas une validation complète
de la détection de valeurs aberrantes individuelles.

L'évaluation sur un nouveau corpus de test reste à réaliser.
Rapports locaux : /home/khalil/.local/state/loganalyzer/ml/reports/latency-validation-20261216T130217913140Z

## Politique candidate de notification importante

Conditions :
- score supérieur ou égal à 25 ;
- durée moyenne supérieure à la borne haute habituelle ;
- durée moyenne supérieure à 500 ms en HTTP ou 1 000 ms en SQL.

Les seuils opérationnels sont configurables.
Ce sont des choix du prototype, pas des normes universelles.

| Analyse | Méthode | Corrects | Manqués | Hors incident |
|---|---|---:|---:|---:|
| HTTP | Score seul | 24 | 0 | 8 |
| HTTP | Score et bornes | 24 | 0 | 3 |
| HTTP | Notification importante | 24 | 0 | 0 |
| SQL | Score seul | 22 | 0 | 12 |
| SQL | Score et bornes | 22 | 0 | 6 |
| SQL | Notification importante | 22 | 0 | 0 |

Deux intervalles de l'incident SQL ne contiennent aucune requête :
ils ne permettent pas de calculer une durée moyenne.

Ces résultats concernent la validation utilisée pour choisir la politique.
Une évaluation séparée reste nécessaire.
Aucune notification externe n'a encore été envoyée.

## Limite du générateur de volume

Le pic synthétique multiplie les événements en conservant leurs durées.
Certaines observations sont donc des copies, et ne doivent pas être
interprétées comme des tirages indépendants.
