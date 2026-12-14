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

Pour terminer le rattachement, exécuter la campagne décrite ci-dessous,
puis joindre le rapport correspondant avec la révision testée, les ressources
de la machine, le volume de données, la durée et la concurrence. Comparer
chaque mesure au seuil convenu. Cette synthèse documentaire ne modifie
aucun contrôle bloquant de la CI.

## Campagne SCRUM-31 à réaliser

Le module K (page 15) et le ticket SCRUM-31 demandent une campagne de
charge et de stress. Choix proposé pour le projet Python : Locust.
Exécuter sur une pile isolée avec des données synthétiques. Conserver
la même révision et suspendre les modifications de cette pile durant les essais.

1. Relever CPU, RAM, disque, OS, limites Docker, versions, configuration
   Elasticsearch et Redis, emplacement du générateur et état du module ML.
   Fixer la graine, le nombre de logs, la taille des fichiers et la période.
2. Mesurer séparément le transfert et la confirmation de l’import, puis
   le temps jusqu’à l’indexation complète. Relever les logs indexés et rejetés.
   Mesurer la recherche avec des requêtes connues et vérifier les résultats.
   Pour le dashboard, chronométrer les appels API et vérifier les KPI.
3. Prévoir un palier stable à 100 utilisateurs concurrents. Proposition
   reproductible : montée de 5 utilisateurs/s, une minute de chauffe,
   cinq minutes de mesure, trois répétitions. Relever la concurrence réelle.
4. Comparer les KPI avec cache actif puis contourné, à corpus, requêtes,
   cadence et concurrence identiques. Isoler ces essais des imports qui
   modifient les données. Vérifier les réponses et les accès au cache.
   Vider Redis une seule fois mesure un démarrage à froid et ne suffit pas.
5. Augmenter ensuite la charge par paliers, par exemple de 25 utilisateurs
   toutes les deux minutes. Suivre débit, latence, erreurs et ressources du
   serveur et du générateur. Arrêter si le service ne répond plus ou si
   la limite matérielle fixée avant le test est atteinte. Si le débit
   plafonne et les délais augmentent, documenter le premier palier concerné.
   Si aucune saturation n’est observée, donner la charge maximale testée.

### Rapport à joindre

Créer `docs/validation-performances/rapport.md` avec le SHA testé, les
conditions ci-dessus, les commandes et les liens vers les exports anonymisés.
Une ligne par opération, palier, mode de cache et répétition. Calculer les
percentiles sur les réponses individuelles de chaque série.

| Opération | Utilisateurs | Cache | Requêtes/s | Logs/s | P50 ms | P95 ms | P99 ms | Erreurs / total |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |

Documenter les erreurs par type et la ressource limitante avec les relevés.
Le résumé GitHub Actions référence le rapport dès sa présence dans la
révision analysée. Vérifier le SHA indiqué dans le rapport avant toute
comparaison. Les exécutions de CI ordinaires ne génèrent aucune charge.
