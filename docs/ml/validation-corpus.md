# SCRUM-39 — Validation du corpus synthétique

## Apprentissage

Période : du 1 novembre 2026 inclus au 15 novembre 2026 exclu, en UTC.
112 969 événements valides, répartis sur trois services.
Taille : environ 32,04 Mio.

Aucun incident volontaire injecté.
Les erreurs HTTP ordinaires font partie du comportement habituel.

SHA-256 du fichier :
814687998de2bec3429a766e78156be06205822d270817681322281669ff3670

## Validation

Période : du 15 novembre 2026 inclus au 22 novembre 2026 exclu, en UTC.
57 529 événements valides.
Taille : environ 16,42 Mio.

SHA-256 du fichier :
7886e54231260a0fcad0896adb5b5c52d13cd3459f882266f8ce87d17b1a8cc0

| Incident | Résultat observé | Contrôle |
|---|---|---|
| Pic de volume | 290 → 1 740 événements | Multiplication exacte par 6 |
| Chute de volume | 339 → 0 événement | Absence sur la période prévue |
| Erreurs HTTP | 179 / 268, soit 66,8 % | Compatible avec la probabilité de 70 % |
| Lenteur HTTP | 188 événements | Augmentation exacte de 2 000 ms |
| Lenteur SQL | 49 événements | Augmentation exacte de 3 000 ms |
| Nouveau message | 19 événements applicatifs | Message remplacé comme prévu |

L'intégrité du fichier et les six scénarios ont été vérifiés.
Le rapport détaillé est conservé avec les données dans validation-check.json.

## Emplacement

Les données et les manifestes sont conservés hors du dépôt :
~/.local/state/loganalyzer/ml/data/

Les paramètres des incidents sont versionnés dans :
generator/ml/validation-plan.json

## Portée des résultats

Ces contrôles valident la construction du corpus.
Ils ne mesurent pas encore la capacité des modèles à détecter les incidents.

La période de validation servira au réglage des analyses.
Le corpus de test final reste à préparer et ne devra pas servir aux réglages.
