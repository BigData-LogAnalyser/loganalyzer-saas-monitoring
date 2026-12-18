# SCRUM-39 — Décision hybride pour les messages

## Principe

Séparer le sujet, le résultat de l'opération et la proposition du modèle.
Conserver le message original et les preuves de chaque décision.

## État des corrections

| Correction | État |
|---|---|
| Séparer sujet et résultat | Implémenté dans ml/log_decision.py pour le périmètre initial |
| Exploiter les champs structurés | event.category, event.dataset, event.outcome et statut HTTP pris en compte |
| Prévoir inconnu ou ambigu | États undetermined, unknown_candidate et review_required |
| Limiter la similarité à une proposition | Aucun tag confirmé à partir de la seule proposition ML |

## Limites

Les règles textuelles explicites concernent actuellement l'authentification.
Les autres sujets et résultats doivent encore être enrichis et évalués.

event.outcome n'est exploitable que s'il a été produit correctement
par la source ou une normalisation vérifiée. Ce code ne l'ajoute pas
automatiquement à nos corpus existants.

Un statut HTTP décrit la réponse HTTP.
Il ne prouve pas à lui seul le succès d'une authentification.

Une proposition ML reste consultable même lorsqu'elle n'est pas confirmée.
Une absence de confirmation n'est pas une détection certaine de nouveauté.

## Rejet des inconnus

Le compromis similarité >= 0,50 et écart >= 0,02 a rejeté
les 8 inconnus de la validation de développement, mais également
5 des 12 messages connus.

Cette politique n'est pas adoptée comme solution finale.
Les seuils doivent être évalués avec la décision hybride,
sur de nouveaux exemples réservés.

## Intégration restante

- Évaluer les décisions sur des documents ECS complets.
- Étendre les contrôles aux autres sujets et résultats.
- Vérifier les régressions et mesurer les abstentions.
- Intégrer les décisions dans l'application et les champs indexés.
- Présenter les inconnus comme des candidats à examiner.
