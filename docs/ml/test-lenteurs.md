# SCRUM-39 — Test séparé des lenteurs HTTP et SQL

## Protocole

Corpus synthétique de 56 191 événements.
Période : du 22 novembre 2026 inclus au 29 novembre exclu, en UTC.

Les paramètres de notification ont été fixés avant cette analyse.
Les modèles poursuivent leur adaptation pendant la lecture du test.

Six ralentissements sont injectés :
- deux HTTP importants et un HTTP modéré ;
- deux SQL importants et un SQL modéré.

## Résultats

| Analyse | Méthode | Corrects | Manqués | Hors périodes attendues |
|---|---|---:|---:|---:|
| HTTP | Score seul | 36/36 | 0 | 5 |
| HTTP | Score et borne haute | 36/36 | 0 | 0 |
| HTTP | Notification importante | 24/24 | 0 | 0 |
| SQL | Score seul | 28/28 | 0 | 3 |
| SQL | Score et borne haute | 28/28 | 0 | 0 |
| SQL | Notification importante | 16/16 | 0 | 0 |

Pour la détection statistique, les ralentissements modérés sont attendus.
Pour les notifications importantes, ils ne doivent pas être retenus.
Aucun intervalle modéré n'a été retenu comme notification importante.

Les intervalles sans requête SQL sont exclus du rappel mesurable.
Sur les 36 intervalles SQL planifiés, 28 contiennent des requêtes.

## Politique évaluée

- Score supérieur ou égal à 25.
- Moyenne courante supérieure à la borne haute habituelle.
- Pour une notification importante :
  moyenne supérieure à 500 ms en HTTP ou 1 000 ms en SQL.

Les limites de durée sont des paramètres configurables du prototype.
Elles ne constituent pas des normes universelles.

## Portée et limites

Les résultats concernent uniquement le corpus synthétique utilisé.
Une précision et un rappel de 100 % sur ce test ne garantissent pas
les mêmes performances sur des données réelles.

Les anomalies Elastic brutes sont conservées.
Le filtrage a été évalué dans les scripts.
Aucune notification externe n'a été envoyée.
L'intégration de cette politique dans l'application reste à réaliser.

La moyenne sur cinq minutes peut masquer une requête lente isolée.
La détection des valeurs aberrantes individuelles reste à vérifier.
Le délai réel de notification n'a pas été mesuré.

## Preuves

- [Mesures du test](preuves/lenteurs/test-metrics.json)
- [Plan des incidents](preuves/lenteurs/test-plan.json)
- [Politique fixée avant le test](preuves/lenteurs/test-alert-policy.json)
