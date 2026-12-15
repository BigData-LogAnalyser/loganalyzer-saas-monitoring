# SCRUM-29 — SonarQube Cloud et quality gate

<!-- scrum29-bilan-2026-12-15 -->
> **État vérifié au 15 décembre 2026 :**
> consulter le [bilan CI/CD et les preuves de validation](validation-ci/bilan-scrum29-2026-12-15.md).
> Ce guide contient aussi des descriptions de lots antérieurs.
> Les mentions « à réaliser » et les mesures historiques doivent être
> lues avec leur contexte ; elles ne constituent pas toutes l'état actuel.

## Liaison et préconditions

- Région : EU, serveur https://sonarcloud.io.
- Organisation : `bigdata-loganalyser`.
- Projet : `BigData-LogAnalyser_loganalyzer-saas-monitoring`.
- Analyse automatique désactivée dans Administration > Analysis method.
- Secret de dépôt GitHub `SONAR_TOKEN` : jeton Sonar, jamais dans Git ou les rapports.
- Compte GitHub et organisation déjà reliés au projet Sonar.

## Déclenchement compatible avec l'offre Free

Le lint, les deux versions de Python et Docker restent contrôlés à chaque push.
Sonar s'exécute pour les pull requests vers main et pour main elle-même, y compris
un lancement manuel sur main. Il est volontairement ignoré sur un simple push
dans une branche de travail : Free ne permet pas son analyse en tant que branche.
Une PR depuis SCRUM-29-ci-cd vers main permet de vérifier Sonar avant fusion.
Il n'est pas nécessaire de fusionner le ticket incomplet pour effectuer ce test.

Le job Sonar attend le succès du lint et des deux jobs de tests. Il télécharge
uniquement l'artifact Python 3.11 produit par cette même exécution et tentative,
sans relancer pytest. Le checkout récupère l'historique Git complet. Le scanner
importe reports/sonar-coverage.xml et attend jusqu'à 300 secondes le quality gate.
Un jeton absent, un rapport absent ou un gate en échec fait échouer le job.
Aucun continue-on-error ne masque le résultat. Une PR externe sans accès au
secret ne peut donc pas obtenir une validation complète avec ce workflow.

## Périmètre et lecture des résultats

Sonar analyse notre backend Python, notre frontend, les scripts Ruby, les fichiers
CI et les configurations Compose. Les tests sont distingués des sources. Seule la
bibliothèque externe app/static/vendor et le doublon du dossier tracker/checks
sont exclus des sources. Aucun de nos modules non couverts n'est retiré pour
améliorer artificiellement une mesure. Aucun sonar.coverage.exclusions n'est posé.

Le seuil global Python de **71 %** reste appliqué par coverage.py aux sources de
.coveragerc, sur les deux versions. Le dernier résultat partagé était 72,28 %.
Sonar importe actuellement la couverture Python et le rapport JavaScript
`reports/frontend.lcov`. Aucun rapport de couverture Ruby n'est revendiqué. Sa couverture globale peut donc être différente,
et ses formules de mesure peuvent aussi différer de celles de coverage.py.
La valeur Sonar réellement obtenue doit être lue après exécution, pas promise.

Chaque job de tests produit aussi sonar-coverage.xml depuis les mêmes mesures
.coverage avec ci/sonar.coveragerc. Cette configuration de rapport utilise la
racine du dépôt et les répertoires Python couverts : les chemins sont ainsi
app/main.py, tracker/main.py, live_worker/main.py, au lieu de plusieurs main.py
ambigus. Aucun test n'est relancé et aucun module de la couverture initiale
n'est retiré. coverage.xml et le rapport HTML existants restent conservés.

Le quality gate actuel est **Sonar way**, fourni par le plan gratuit. Ses conditions
sur le nouveau code se consultent dans Policies / Quality gates (ou depuis le lien
Sonar way du résumé). La couverture du nouveau code est distincte de la couverture
globale Python. Ne pas abaisser les exigences, changer la référence du nouveau code
ou accepter des alertes uniquement pour obtenir du vert. Examiner chaque échec,
corriger les défauts confirmés et justifier les éventuels faux positifs.
Les alertes de main issues de la première analyse automatique restent à examiner ;
une PR verte ne prouve pas leur résolution.

## Validation CI et protection de main

Validation CI exige toujours le succès du lint, des deux versions de tests et de
l'intégration Docker. Pour main et les PR vers main, elle exige aussi Sonar réussi.
Pour les autres pushes, elle accepte uniquement Sonar ignoré par la condition
prévue. Un workflow vert sur une branche de travail ne valide donc pas Sonar.

Le blocage des fusions nécessite ensuite un contrôle obligatoire Validation CI
dans les règles de protection de main. Ce réglage GitHub n'est pas créé par
l'installateur. Ce blocage a été observé sur la PR 29 : les tests Python et Validation CI
échouent, et le bouton de fusion est désactivé.

## Vérification après installation

1. Vérifier git diff --check, Flake8 et les tests unitaires.
2. Commiter/pousser les cinq fichiers du lot sur SCRUM-29-ci-cd.
3. Ouvrir une PR vers main (sans la fusionner), ou actualiser la PR existante.
4. Dans l'exécution pull_request, vérifier Qualité SonarQube, l'import du rapport
   XML dans ses logs et le verdict du quality gate. Un push seul ne suffit pas.
5. Consigner URL de la PR, commit, URL du run, gate, mesures et défauts à traiter.

État initial de ce lot : la configuration précédait son exécution réelle.
Depuis, l'analyse Sonar, GHCR, le staging et un exercice réduit de rollback
ont été validés. Les limites de ces preuves et la dépendance de performance
restante sont décrites dans le bilan du 15 décembre 2026.
SCRUM-29 reste en cours.

## Références officielles

- https://docs.sonarsource.com/sonarqube-cloud/analyzing-source-code/test-coverage/python-test-coverage
- https://docs.sonarsource.com/sonarqube-cloud/analyzing-source-code/analysis-parameters/parameters-not-settable-in-ui
- https://docs.sonarsource.com/sonarqube-cloud/administering-sonarcloud/managing-subscription/subscription-plans
- https://github.com/SonarSource/sonarqube-scan-action
- https://github.com/actions/download-artifact


## Corrections après le premier quality gate — 6 décembre 2026

La PR 20 au commit 88c58e4 a exécuté Sonar avec succès jusqu'au verdict, puis a
échoué sur la sécurité (C au lieu de A) et la couverture du nouveau code
(46,81 % au lieu de 80 %). Le journal confirme l'import du XML ; Validation CI
est également passée au rouge. Le mécanisme de refus fonctionne, mais cela
ne constitue pas un blocage de fusion tant que main n'est pas protégée.

Voir `ci-cd-sonar-corrections.md` pour le lot de correction. Le fichier
ci/bootstrap_integration.py est maintenant inclus dans les deux configurations
de couverture, avec des tests dédiés de son comportement. La dépendance ci
fait partie du périmètre mesuré ; il ne s'agit pas d'une exclusion Sonar.
Le fichier *.dockerignore est exclu de l'analyse : c'est une liste de chemins
Docker, pas un Dockerfile ; le scanner le classait à tort comme tel.
Le Dockerfile.integration reste analysé.
