# Décision — candidat entraîné avec une correction humaine

## Candidat

Version : nlp-reviewed-candidate-20261219T023404672631Z.
Corpus : 121 exemples, dont une correction humaine.
Le classificateur actif est resté inchangé.

## Comparaison

Même validation de développement : 30 messages connus et 12 inconnus.
Même politique de rejet pour les deux versions.

| Mesure | Modèle actif | Candidat |
| --- | ---: | ---: |
| Catégories connues correctes avant rejet | 28 | 28 |
| Bonnes propositions connues retenues | 22 | 22 |
| Mauvaises propositions connues retenues | 0 | 0 |
| Messages connus rejetés | 8 | 8 |
| Messages inconnus acceptés | 0 | 0 |
| Messages inconnus rejetés | 12 | 12 |

## Décision

Aucun gain global mesuré sur cette validation.
Conserver le modèle actif et archiver le candidat pour comparaison.
Ne pas relancer l’ancien test final pour sélectionner ce candidat.
Ces résultats ne constituent pas une validation sur des données réelles.

Preuves :
preuves/nlp/reviewed-comparison-20261219T023842112198Z/

## Amélioration continue

Les vérifications humaines sont enregistrées séparément.
Les corrections admissibles peuvent alimenter un corpus candidat.
Une nouvelle version est entraînée séparément, puis comparée.
L’enregistrement d’une correction ne remplace jamais automatiquement le modèle.
