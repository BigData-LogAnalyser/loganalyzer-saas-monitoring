# SCRUM-39 — Test de reconnaissance sémantique

## Méthode

Modèle multilingue préentraîné exécuté localement sur CPU.
Comparaison aux 12 formulations normalisées d'apprentissage.
Aucun réentraînement des poids du modèle.

Seuil fixé à 0,40 après sélection sur la validation.
Les neuf seuils évalués étaient ex æquo sur cette validation.
Le choix de 0,40 résulte de la règle de départage.

Le nouveau test contient 18 reformulations de types connus
et 6 types nouveaux. Il n'a pas servi à sélectionner ce seuil.

## Résultats

| Contrôle | Résultat |
|---|---:|
| Messages connus reconnus comme connus | 16/18 |
| Messages connus associés au bon type | 14/18 |
| Messages connus signalés à tort comme nouveaux | 2/18 |
| Types nouveaux détectés | 5/6 |
| Types nouveaux manqués | 1/6 |
| Précision de nouveauté | 71,4 % |
| Rappel de nouveauté | 83,3 % |

## Erreurs observées

Deux reformulations connues sont considérées comme nouvelles :
- création du rapport achevée ;
- nouvelle tentative de connexion au connecteur.

Deux messages confondent authentification réussie et échouée.

Une requête SQL terminée rapidement est associée au type SQL lent.
Sa similarité de 0,688 montre qu'une forte proximité de vocabulaire
ou de représentation ne garantit pas une équivalence de sens.

## Conclusion et limites

La reconnaissance des reformulations reste imparfaite.
La validation initiale ne contenait pas de reformulations inédites :
ses résultats parfaits ne démontraient donc pas cette capacité.

Ce petit test synthétique ne garantit pas les performances réelles.
Les résultats TF-IDF et sémantiques proviennent de tests différents :
leurs pourcentages ne constituent pas une comparaison directe.

Le regroupement fonctionnel complet et la classification supervisée
restent à réaliser. La similarité seule ne doit pas être présentée
comme une classification fiable du résultat d'une opération.

Le seuil et le modèle sont restés inchangés pendant le test.
Toute amélioration fondée sur ces erreurs devra être évaluée
sur un autre jeu indépendant.

## Preuves

- [Plan du test](preuves/nlp/semantic-test-plan.json)
- [Métriques](preuves/nlp/semantic-test-metrics.json)
- [Prédictions détaillées](preuves/nlp/semantic-test-predictions.json)
