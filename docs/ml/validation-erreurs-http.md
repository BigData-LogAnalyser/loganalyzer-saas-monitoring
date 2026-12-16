# SCRUM-39 — Validation de la hausse des erreurs HTTP

## Incident de référence

report-service, le 18 novembre 2026 de 10:00 à 12:00 UTC.
179 erreurs HTTP 5xx sur 268 requêtes, soit environ 66,8 %.
Le calcul Elasticsearch a été vérifié contre les événements sources.

## Premier essai

Un champ temporaire vaut 1 pour une réponse 5xx et 0 sinon.
Le job high_mean analyse ces valeurs par service sur cinq minutes.

Au seuil 25, aucun intervalle de l'incident n'est signalé.
Un seul résultat est retourné, avec un score de 14,16.
Aucun défaut de date ou champ manquant n'est signalé.

Ce premier essai est conservé comme résultat non concluant.

## Deuxième essai

Les requêtes sont regroupées par service et cinq minutes.
Chaque observation conserve le nombre de requêtes, le nombre d'erreurs
et leur taux. Les intervalles sans requête n'ont pas de taux.

Apprentissage : 11 999 observations.
Validation : 5 980 observations.

| Méthode au seuil 25 | Corrects | Manqués | Hors incident |
|---|---:|---:|---:|
| Score seul | 19/24 | 5 | 12 |
| Score et borne haute | 19/24 | 5 | 6 |

Avec filtre : précision de 76 %, rappel de 79,2 %.
Ces mesures portent sur les intervalles de cinq minutes par service.

## Limites

Le regroupement améliore cette validation, mais ne résout pas tout.
Les petits nombres de requêtes peuvent rendre les taux très variables.
L'estimation habituelle du modèle peut être nulle sur certains intervalles,
même lorsque le taux global d'erreurs est non nul.

Les signalements supplémentaires et les intervalles manqués sont
conservés et examinés. Aucun test indépendant des erreurs HTTP
n'a encore été réalisé. Aucune notification externe n'a été envoyée.
