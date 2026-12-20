# Mesures NLP en staging

## Essai sur 20 messages

Révision mesurée : `7d68fc9246433ba024932232c327ff5256ffa29c`.

Un fichier de 20 messages synthétiques courts a été importé en staging.
Les 20 messages ont été analysés automatiquement.
Le worker est resté démarré, sans remplacement ni redémarrage pendant la mesure.
Le modèle était déjà chargé.

| Mesure | Résultat |
| --- | ---: |
| Délai minimal depuis l’ingestion | 22,507 s |
| Délai moyen | 42,942 s |
| Délai médian | 43,006 s |
| P95, méthode du rang le plus proche | 61,154 s |
| Délai maximal | 63,166 s |
| CPU moyen échantillonné | 2,111 % |
| CPU maximal échantillonné | 8,47 % |
| Mémoire observée | 676,3 à 678,5 MiB |

Les 27 échantillons pendant le traitement sont issus d’une observation
couvrant toute la période, de la première ingestion à la dernière date
d’analyse. Les délais incluent l’attente dans la file et le traitement
jusqu’à la date enregistrée dans l’analyse ; ils ne mesurent pas uniquement
le calcul du modèle ni le délai depuis le clic de confirmation d’import.

Preuve : [bilan JSON](preuves/performance/staging-nlp-20-logs-summary.json).

## Connexion MongoDB

Mesures ponctuelles réalisées :

- Staging : premier ping 4,6 ms, suivants 0,3 et 0,2 ms.
- Laboratoire : premier ping 17,6 ms, suivants 0,6 et 0,5 ms.
- Lecture MongoDB d’une vérification au laboratoire : 1,0 ms.
- Lecture complète via l’API de vérification en staging :
  21,5 ms, 9,2 ms et 13,0 ms ; réponses HTTP 200.

L’ancienne attente du laboratoire n’a pas été reproduite.
Sa cause n’est pas identifiée et aucune correction de cette cause
n’est revendiquée. Aucun changement MongoDB n’a été effectué sur la base
de ces mesures.

## Limites

- Un seul import de 20 messages synthétiques courts.
- Démarrage à froid et charge concurrente non mesurés.
- Les pics entre les échantillons peuvent être manqués.
- Le suivi utilise des processus dans le conteneur NLP et contribue à sa charge.
- La mémoire Docker observée ne représente pas uniquement le modèle.
- Ces résultats ne déterminent ni la capacité maximale, ni un coût financier,
  ni une garantie de performances en production.
