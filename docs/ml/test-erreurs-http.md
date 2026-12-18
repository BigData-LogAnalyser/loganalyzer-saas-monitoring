# SCRUM-39 — Test séparé des erreurs HTTP

Analyse : loganalyzer-http-error-rate-5m-v2.
Une observation représente un service pendant cinq minutes.
Le modèle continue à s'adapter pendant la lecture du test.

Le test contient trois hausses d'erreurs et un pic de trafic témoin.
La politique a été fixée avant l'évaluation.

| Méthode | Corrects | Manqués | Hors incident | Rappel global |
|---|---:|---:|---:|---:|
| score seul | 22/36 | 14 | 15 | 61.1% |
| score et bornes | 21/36 | 15 | 4 | 58.3% |
| politique complète | 11/36 | 25 | 0 | 30.6% |

## Interprétation

Avec la politique complète, les trois incidents sont repérés.
Les premiers intervalles signalés commencent respectivement
20 minutes, 25 minutes et 5 minutes après leur début.
Ces valeurs ne mesurent pas le délai réel d'une notification.

Le pic de trafic témoin ne provoque aucun signalement
avec les trois méthodes évaluées.

Dix des douze intervalles de l'incident nocturne contiennent
moins de cinq requêtes. La politique les écarte volontairement.
Ils restent comptés dans les intervalles manqués du rappel global.

## État de la fonctionnalité

La détection statistique fonctionne mais présente une couverture
partielle et des délais importants sur ce corpus.
La politique complète privilégie la réduction des fausses alertes.
Elle ne doit pas être présentée comme une surveillance suffisante
de tous les incidents HTTP.

Aucune notification externe n'a été envoyée.
L'intégration applicative reste à réaliser.
Toute amélioration choisie après examen du test devra être
évaluée sur de nouvelles données.

## Preuves

- [Mesures](preuves/erreurs-http/metrics.json)
- [Politique évaluée](preuves/erreurs-http/frozen-alert-policy.json)
- [Scénarios de test](preuves/erreurs-http/test-plan.json)
