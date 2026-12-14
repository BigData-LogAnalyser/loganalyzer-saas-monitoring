# SCRUM-29 · Étape 17 — Mesures disponibles pour SCRUM-31

Le 9 décembre 2026, les 128 événements de la simulation Kafka ont tous été
confirmés dans Elasticsearch en moins d’une seconde. Le plus lent a pris
297,82 ms. Cet essai porte sur des données synthétiques et deux connexions.
Il ne permet pas de déterminer le nombre maximal d’utilisateurs simultanés.

## Délai de confirmation de l’indexation

Le [script de validation](../checks/validate_live.py) mesure le temps entre
la génération de chaque événement et la confirmation par lecture directe
dans Elasticsearch. La disponibilité dans les résultats de recherche et
l’affichage dans le navigateur demandent des mesures distinctes.

| Essai UTC et source | Transport | Médiane (ms) | P95 (ms) | Maximum (ms) | Sous 1 000 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| [29 novembre à 20 h 51](validation-temps-reel/live-20261129T205155Z.json) | Redis Streams | 70,04 | 138,89 | 1 618,16 | 116/117 |
| [29 novembre à 21 h 19](validation-temps-reel/live-20261129T211910Z.json) | Redis Streams | 67,28 | 74,22 | 119,56 | 132/132 |
| [30 novembre à 21 h 03](validation-temps-reel/live-20261130T210333Z.json) | Redis Streams | 67,16 | 76,23 | 632,45 | 126/126 |
| [9 décembre à 19 h 33](evolutions-apres-ci.md#essai-docker-du-9-décembre) | Kafka | 66,91 | 73,57 | 297,82 | 128/128 |

Le P95 indique le délai auquel au moins 95 % des mesures sont inférieures
ou égales. Le premier essai illustre pourquoi le maximum compte aussi.
Un événement a dépassé la cible malgré un P95 inférieur à 139 ms.
Les conditions des essais varient. Ces chiffres ne suffisent pas à attribuer
une amélioration au seul changement de transport.

## Rattachement au pipeline

La [procédure Docker](evolutions-apres-ci.md#essai-docker-du-9-décembre)
permet de refaire le contrôle Kafka. Le dépôt contient le compte rendu
du 9 décembre. Le rapport brut `live-20261209T193318Z.json` reste à récupérer.
Ces mesures précèdent la fusion de la PR #24 et ne valident pas la
performance de la révision `414d3bf`.

Pour terminer le rattachement, vérifier les critères du ticket SCRUM-31,
puis joindre le rapport correspondant avec la révision testée, les ressources
de la machine, le volume de données, la durée et la concurrence. Comparer
chaque mesure au seuil convenu. Cette synthèse documentaire ne modifie
aucun contrôle bloquant de la CI.
