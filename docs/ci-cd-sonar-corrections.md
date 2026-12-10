# SCRUM-29 — corrections après le premier résultat Sonar

## Constats réels

PR GitHub : https://github.com/BigData-LogAnalyser/loganalyzer-saas-monitoring/pull/20
Run : https://github.com/BigData-LogAnalyser/loganalyzer-saas-monitoring/actions/runs/47695555240
Commit : 88c58e4449456ccb4c0b373d04e89e8754c766b6.
Sonar : https://sonarcloud.io/dashboard?id=BigData-LogAnalyser_loganalyzer-saas-monitoring&pullRequest=20

Le scanner a importé reports/sonar-coverage.xml puis annoncé QUALITY GATE STATUS:
FAILED. Lint, tests Python et intégration Docker ont réussi ; Validation CI a
échoué avec Sonar. Le gate signale sécurité C et couverture nouveau code 46,81 %.
Sur 49 nouvelles lignes non couvertes, 46 proviennent de ci/bootstrap_integration.py.
Le script était analysé mais absent des sources de mesure coverage.py.

## Correctifs préparés

- requirements-ci.lock verrouille dépendances directes et transitives avec hashes
  SHA-256, à partir des quatre fichiers de dépendances runtime et requirements-dev.txt.
- Les installations des jobs lint/tests et de l'image de tests utilisent
  --only-binary :all: et --require-hashes. Pas de compilation d'archive source
  lors de ces installations ; chaque fichier téléchargé doit correspondre à un
  hash versionné. Ce contrôle ne garantit pas à lui seul l'absence de vulnérabilité.
- L'image integration utilise USER 10001:10001 par défaut. Le lanceur Compose
  conserve l'UID/GID explicite du poste pour pouvoir écrire les rapports.
- 21 tests vérifient les garde-fous de bootstrap : environnement, mauvais cluster,
  index/import/historique existants, marqueurs, accusés de réception Elasticsearch,
  panne Redis, fermeture des ressources et bonne préparation d'une base vide.
- ci est ajouté à la couverture Python ; le bootstrap est donc réellement mesuré
  au lieu de rester à zéro dans Sonar. Aucun seuil n'est abaissé.
- Les *.dockerignore ne sont plus traités comme des Dockerfiles par Sonar.

Le code métier et les données de l'application ne sont pas modifiés.

## Entretien du verrou

Le verrou contient des distributions pour plusieurs plateformes et marqueurs
Python ; installations vérifiées sur Linux Python 3.11 et 3.12. Pour une mise à
jour volontaire, utiliser uv lors de la préparation (pas nécessaire sur le poste
pour installer ou tester) :

```bash
uv pip compile --generate-hashes --universal --python-version 3.11 \
  --only-binary :all: requirements-dev.txt -o requirements-ci.lock \
  --no-header --no-emit-index-url
```

Relire les changements puis installer le verrou dans des environnements vides
3.11 et 3.12 avec pip --require-hashes --only-binary :all:, pip check, lint et tests.
Une nouvelle architecture sans wheel compatible provoque un refus explicite ;
ne pas supprimer les protections pour contourner ce refus.

## Alerte HTTP : encore à examiner, pas déclarée corrigée

La huitième alerte python:S5332 porte sur live_worker/main.py : le worker contacte
Elasticsearch par HTTP dans le réseau Docker local. Les logs sont synthétiques
et Elasticsearch est actuellement configuré sans TLS. Le trafic reste en clair :
le fait qu'il soit interne n'élimine pas ce risque.

Ce lot ne modifie pas les statuts des alertes Sonar, n'ajoute aucun NOSONAR et ne
réécrit pas l'URL pour masquer le protocole. L'alerte reste ouverte pour revue.
Deux décisions possibles selon l'environnement : mettre en place TLS vérifié
pour cette liaison, ou documenter une acceptation de risque limitée à la démo
locale isolée. Une acceptation n'est pas une correction et ne doit pas être
présentée comme une sécurité acquise en staging/production. Toute décision doit
être tracée dans Jira et sur l'alerte avec le contexte et la limite retenue.

## Validation à compléter sur GitHub

Après commit/push dans la même PR, vérifier les deux installations verrouillées,
la construction réelle de l'image integration, ses tests et son nettoyage, l'import
XML, le taux de couverture du nouveau code et les alertes restantes.
Le résultat Sonar final reste à obtenir : aucune note A ni réussite du gate n'est
revendiquée avant ce nouveau passage et la revue HTTP.

Références :
- https://pip.pypa.io/en/stable/topics/secure-installs/
- https://pip.pypa.io/en/stable/topics/repeatable-installs/
- https://docs.sonarsource.com/sonarqube-cloud/managing-your-projects/issues/editing
