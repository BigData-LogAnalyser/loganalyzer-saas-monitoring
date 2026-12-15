# SCRUM-29 — Workflow GitHub Actions

<!-- scrum29-bilan-2026-12-15 -->
> **État vérifié au 15 décembre 2026 :**
> consulter le [bilan CI/CD et les preuves de validation](validation-ci/bilan-scrum29-2026-12-15.md).
> Ce guide contient aussi des descriptions de lots antérieurs.
> Les mentions « à réaliser » et les mesures historiques doivent être
> lues avec leur contexte ; elles ne constituent pas toutes l'état actuel.

## Fonctionnement

Le workflow `.github/workflows/ci.yml` s'appelle **CI Python** et se déclenche :

- à chaque push sur une branche ;
- à l'ouverture, réouverture ou mise à jour d'une pull request vers main ;
- manuellement avec workflow_dispatch, lorsque le workflow est présent sur la
  branche par défaut (un premier push suffit pour le tester sur SCRUM-29).

Un commit local ne déclenche rien avant le push. Un push sur une branche ayant
une PR ouverte peut produire un contrôle push et un contrôle pull_request.
Les anciennes exécutions d'un même événement/référence sont annulées lorsqu'une
nouvelle exécution les remplace.

Le runner est une machine GitHub temporaire sous Ubuntu 24.04. Les permissions
du jeton sont limitées à la lecture du code ; aucun secret personnel n'est requis.
Les actions officielles sont référencées par leurs SHA complets, issus des tags
v6 vérifiés lors de la préparation. Leur mise à jour doit être explicite.

## Contrôles

| Contrôle | Travail effectué |
| --- | --- |
| Lint Flake8 | Python 3.11, installation des dépendances, pip check et Flake8 selon `.flake8`. |
| Tests Python 3.11 | Tests unitaires, résultats JUnit et couverture lignes/branches selon `.coveragerc`. |
| Tests Python 3.12 | Mêmes contrôles avec la version mineure de Python utilisée localement. |
| Validation CI | Succès uniquement si lint et les deux exécutions des tests réussissent. |

Le seuil de couverture reste **71 %**, contrôlé par coverage.py. Le lint ou un
test en échec fait échouer son job ; une couverture insuffisante fait aussi
échouer les tests. Aucun continue-on-error ne masque ces résultats.

Les tests marqués integration ou e2e sont explicitement exclus de ces jobs :
ils sont exécutés dans le job Intégration Docker, avec ses services réels isolés.
Les tests actuels gardent leur protection contre les accès réseau aux bases.

## Rapports

Chaque exécution conserve pendant 14 jours des artifacts distincts :

- `lint-...` : résultat Flake8, version Python et dépendances résolues ;
- `tests-python-3.11-...` et `tests-python-3.12-...` : couverture HTML,
  coverage.xml, tests.xml, version Python et dépendances résolues.

Les artifacts sont publiés même après l'échec d'un contrôle, si l'installation
des dépendances a réussi. En cas d'échec d'installation, consulter les logs.
Télécharger l'archive depuis l'exécution GitHub, puis ouvrir
`coverage-html/index.html` pour consulter la couverture.
Le cache pip accélère les téléchargements ; il ne remplace pas l'installation.
Les dépendances directes sont épinglées ; les dépendances transitives ne sont
pas verrouillées par un fichier de lock dans cette première version.

## Vérification sur GitHub

Après installation des fichiers, commit et push sur SCRUM-29-ci-cd :

1. Ouvrir le dépôt GitHub, onglet Actions, puis CI Python.
2. Ouvrir l'exécution correspondant au commit envoyé.
3. Vérifier les contrôles de lint, les tests 3.11/3.12 et Validation CI.
4. Vérifier les 409 tests et le franchissement du seuil de couverture.
5. Télécharger les rapports ; consigner le lien et le résultat réel de l'exécution.

Préparation locale : le validateur actionlint 1.7.7 ne relève aucune erreur de
syntaxe du workflow. Python 3.11.18 donne 409 tests réussis, 72,28 % de couverture
et zéro signalement Flake8, comme la préparation précédente sous Python 3.12.16.
Les rapports JUnit, HTML et XML sont produits. actionlint est un outil de
préparation ; il n'est pas requis sur la machine de l'utilisateur.

Lors de la préparation initiale, seules les commandes locales avaient été
vérifiées. Les exécutions GitHub ont depuis été validées ; consulter le
[bilan du 15 décembre](validation-ci/bilan-scrum29-2026-12-15.md).

## Blocage des fusions et suite du ticket

Le contrôle **Validation CI** est obligatoire dans la règle active de main.
Ce réglage GitHub est distinct du workflow. La PR 29 a démontré qu'un échec
des tests entraîne l'échec de Validation CI et bloque la fusion.

Le pipeline actuel analyse la qualité et construit les images applicatives.
Après validation d'un push sur main, il publie les images dans GHCR et les
vérifie. Le timer Ubuntu déploie ensuite la révision validée en staging.
Un exercice réduit de rollback a été validé. La campagne de performance
et son rapport final restent à terminer dans SCRUM-31.

Documentation officielle consultée :
- https://docs.github.com/en/actions/tutorials/build-and-test-code/python
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- https://github.com/actions/checkout
- https://github.com/actions/setup-python
- https://github.com/actions/upload-artifact


## Extension : intégration réelle avec Docker

Après succès du lint et des tests unitaires 3.11/3.12, le job **Intégration Docker**
exécute `python checks/run_ci_integration.py`. Le lanceur utilise le fichier
Compose autonome CI, prépare les bases vides, exécute les tests puis nettoie
le projet à nom unique. Aucun secret du poste de développement n'est requis.

L'image de test, la webapp et le tracker utilisent Python 3.11 ; la matrice de
tests unitaires 3.11/3.12 reste conservée. Le lint inclut aussi le dossier ci.
Les 12 nouveaux tests unitaires de protection d'isolation portent la suite
unitaire à 421 tests, sans changer son périmètre de couverture.

L'artifact `integration-docker-...` conserve les bilans d'ingestion, le JUnit,
les logs, le modèle Compose et run.json pendant 14 jours. Si le lancement échoue
avant la création de rapports, les logs de l'étape Docker restent la référence.

**Validation CI** attend désormais aussi ce job et refuse de réussir si
l'intégration échoue ou est ignorée. Le blocage effectif de la fusion nécessite
la règle de protection de main, désormais configurée et vérifiée sur la PR 29.

L'essai local du 6 décembre 2026 a réussi : 12 scénarios d'ingestion et 5 tests
pytest, puis suppression des six conteneurs, quatre volumes et réseau CI.
Voir `docs/validation-ci/integration-local-2026-12-06.md` pour la preuve résumée.
Cette description conserve les résultats locaux historiques du 6 décembre.
L'intégration GitHub, Sonar, GHCR et le déploiement staging ont depuis été
validés. Le bilan daté précise les preuves, les limites du rollback et
les travaux de performance encore ouverts.
