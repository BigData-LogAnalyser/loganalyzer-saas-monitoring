# SCRUM-29 — contrôle statique Python

## Politique retenue

Flake8 7.3.0 vérifie le code de production, les tests et les scripts de vérification :
`app tracker generator live_worker tests checks`.
La configuration `.flake8` fixe les lignes à 120 caractères pour conserver une
lecture raisonnable des requêtes et des structures JSON. Les autres règles par
défaut de Flake8 sont conservées ; aucune exemption par fichier ni désactivation
globale des imports inutilisés ou des instructions multiples n'est ajoutée.

Le diagnostic initial local transmis contenait 591 signalements, dont 518 pour
la limite par défaut de 79 caractères. Passer à 120 ne suffit pas : les lignes
restantes ont été réparties, les instructions regroupées séparées, les espaces
et fins de fichier normalisés. Deux imports inutilisés ont été supprimés :
HTTPError dans `checks/setup_live.py` et time dans `checks/test_live_windows.py`.

Les corrections de présentation ont été préparées avec autopep8 2.3.2, puis
complétées pour les structures longues. autopep8 est un outil de préparation,
non requis pour exécuter Flake8 ou le pipeline. L'installateur contient les
fichiers déjà corrigés ; il n'installe pas de nouvelle dépendance.

## Préservation de la logique

Les arbres syntaxiques avant et après correction ont été comparés sans tenir
compte des positions des lignes. Ils sont identiques, hors suppression des deux
imports inutilisés ci-dessus. Aucun seuil, formule métier, contenu JSON de
réponse ou test n'est supprimé pour faire passer le lint.

L'installateur refuse les fichiers dont le contenu a changé depuis la copie
analysée, vérifie tous les fichiers avant écriture et sauvegarde les versions
remplacées dans le répertoire Git `scrum29-backups`.
Les installateurs des anciens lots ne doivent pas être réappliqués après cette
mise en forme : leurs empreintes de source correspondent aux anciennes versions.

## Commandes

Depuis la racine du dépôt :

```bash
.venv-ci/bin/python -m flake8 app tracker generator live_worker tests checks --count --statistics
.venv-ci/bin/python -m pytest -q --cov \
  --cov-report=term-missing --cov-report=html --cov-report=xml
git diff --check
```

## Résultat de préparation

Sur la copie des sources, Python 3.12.16 : Flake8 retourne 0 signalement ;
409 tests réussissent ; la couverture globale lignes et branches est de 72,28 %.
Le seuil de 71 % est conservé et franchi. Le résultat doit être confirmé sur
l'environnement local et sur Python 3.11 dans la future CI.

La légère variation de couverture depuis 72,13 % vient du découpage d'instructions
auparavant sur une même ligne : coverage.py compte des lignes exécutables et des
transitions entre lignes. Cela ne représente pas l'ajout de nouveaux scénarios.

Ce lot ne configure pas encore GitHub Actions, Sonar, GHCR ou le staging.
Les limites de couverture et d'intégration des lots précédents restent valables.
