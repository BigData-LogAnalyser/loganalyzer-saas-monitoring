# CI/CD — SCRUM-29

<!-- scrum29-bilan-2026-12-15 -->
> **État vérifié au 15 décembre 2026 :**
> consulter le [bilan CI/CD et les preuves de validation](validation-ci/bilan-scrum29-2026-12-15.md).
> Ce guide contient aussi des descriptions de lots antérieurs.
> Les mentions « à réaliser » et les mesures historiques doivent être
> lues avec leur contexte ; elles ne constituent pas toutes l'état actuel.

Étape 17 — [Mesures disponibles et suivi de SCRUM-31](performances-scrum31.md).

## État actuel au 15 décembre 2026

Le pipeline comprend lint, tests Python 3.11/3.12, tests frontend,
intégration Docker, analyse SonarQube Cloud avec quality gate,
construction et publication GHCR des images applicatives.

Le staging Ubuntu est déployé automatiquement après validation de main.
La production locale est promue manuellement depuis le staging sain.
La protection de main et le blocage d'une PR en échec ont été vérifiés.
Le parcours fonctionnel de référence et les six panneaux Kibana ont
été contrôlés en production.

Le rattachement final des performances dépend encore de SCRUM-31.
La documentation et la revue finale restent en cours.

Voir le [bilan daté](validation-ci/bilan-scrum29-2026-12-15.md)
pour les révisions, résultats, preuves et limites.

## Historique — état du premier lot

Configuration locale de pytest et premier lot de tests unitaires.
Aucun workflow GitHub Actions, déploiement staging, publication GHCR ou quality gate
Sonar n'est encore créé par ce lot. SCRUM-29 reste en cours.

## Outils

- pytest : exécution des tests et gestion des fixtures.
- pytest-cov et coverage.py : mesure du code et des branches exécutés ; rapports HTML/XML.
- Flake8 : contrôle de lint exécuté dans le pipeline actuel.
- Dépendances de développement dans requirements-dev.txt, séparées des images de production.

## Installation et exécution locale

Depuis la racine du dépôt :

```bash
python3 -m venv .venv-ci
.venv-ci/bin/python -m pip install -r requirements-dev.txt
.venv-ci/bin/python -m pytest -q
```

Les tests de ce lot n'utilisent pas Docker et n'accèdent pas aux bases réelles.
Les accès réseau sont interdits par une fixture dans les tests unitaires.
Les fichiers de test sont créés dans les répertoires temporaires de pytest.
Le cache est testé via une route Flask de test, avec horloge contrôlée et Redis simulé.
Cela ne remplace pas les tests des services réels ni le scénario complet du dashboard.

## Contenu du premier lot

- Validation : familles HTTP, application, SQL, business ; dates et fuseaux ;
  champs manquants, types, booléens, durées, tailles, niveaux et incompatibilités.
- Lecture : équivalence JSON/JSONL/CSV/TXT, diagnostics, encodage et limites de fichier,
  numéros de lignes et aperçu borné à dix événements.
- Cache KPI : MISS/HIT, TTL, séparation des filtres, données corrompues,
  panne Redis en lecture/écriture, désactivation, non-cache des erreurs et expiration à minuit.

## Périmètre de couverture

Tous les fichiers Python de production de `app`, `tracker`, `generator`,
`live_worker` et `ci` sont inclus, même lorsqu'ils sont peu ou pas couverts par les tests.
Seuls les répertoires `checks` de ces sources sont exclus car ils contiennent des tests.
Les templates, JavaScript, scripts Ruby et configurations ne sont pas mesurés par
la couverture Python ; ils nécessitent leurs propres contrôles.
Les tests ne chargent pas artificiellement des fonctions extraites par AST.

La mesure inclut les branches. Le seuil est fixé à **71 %** pour dépasser strictement
70 %. La réussite des tests n'implique pas que ce seuil global est déjà atteint.

```bash
.venv-ci/bin/python -m pytest -q --cov \
  --cov-report=term-missing --cov-report=html --cov-report=xml
```

Avec seulement ce premier lot, cette commande échoue volontairement sur le seuil
insuffisant et génère quand même les rapports. Le seuil n'est pas abaissé pour
faire passer le contrôle. Les rapports locaux sont exclus de Git ; ils seront
conservés comme artifacts des exécutions CI.

Rapport visuel : `reports/coverage-html/index.html`.
Rapport XML général : `reports/coverage.xml`.
Rapport importé par Sonar : `reports/sonar-coverage.xml`.

## Résultats locaux de préparation du lot

Sur une copie des sources de la révision `8c390e2d22637e135a883a7025f081717ba169a5`,
avec Python 3.12.16 : **135 tests réussis** ; couverture globale lignes + branches
**17,63 %**. Résultats des trois modules ciblés : validation **100 %**, lecture
**96,94 %**, cache **89,87 %**. Ces pourcentages ne sont pas une couverture globale
supérieure à 70 %. L'application Docker utilise Python 3.11 ; une exécution avec
cette version fera partie de la validation CI.

## Historique — étapes prévues après le premier lot

1. Étendre les tests aux API, recherche, export, historique, KPI, santé,
   tracker, générateur et worker live.
2. Atteindre le seuil global sans retirer les modules non testés du périmètre.
3. Mettre en place lint, CI GitHub Actions et tests d'intégration isolés.
4. Configurer Sonar et les protections de branche.
5. Construire/publier les images, préparer staging et tester déploiement/rollback.
6. Rattacher les tests d'intégration de SCRUM-30 et les performances de SCRUM-31.

Les résultats de performance historiques restent des preuves de leurs scénarios
et révisions, pas un test de charge complet du module K.

## SCRUM-29 — Préparer le staging local sous Ubuntu

Depuis le dépôt, sur la machine qui hébergera le staging, avec Git, Python 3
et Docker Compose v2 (configuration testée avec 2.39.4), exécuter

```bash
git fetch origin main
bash ci/staging.sh prepare origin/main
bash ci/staging.sh verify origin/main
```

Choisir un commit de main dont la publication GHCR a réussi. Pour reproduire
une version, remplacer origin/main dans les deux commandes par le même SHA.
Avant tout déploiement, utiliser les configurations Logstash et Elasticsearch
correspondant à cette version.

La préparation crée une clé Kibana dans ~/.config/loganalyzer/staging.env
(mode 600) et la conserve aux exécutions suivantes. Garder ce fichier privé
et sauvegardé hors du dépôt. Éviter de publier la sortie complète de
docker compose config, qui contient la clé.

Le projet Compose loganalyzer-staging réserve son propre réseau et ses
volumes, la base loganalyzer_staging et deux adresses locales prévues pour
le déploiement, http://localhost:18000 et http://localhost:15602.
Les deux piles partagent les ressources CPU et mémoire de la machine.

La vérification télécharge webapp, tracker et live-worker depuis GHCR
et compare leurs étiquettes de révision avec le SHA demandé. En cas de
refus d'accès à des images privées, utiliser docker login ghcr.io avec
un compte autorisé en lecture. Ne jamais intégrer de jeton dans Git.

## SCRUM-29 — Déploiement local

Avec curl installé, lancer `bash ci/staging.sh deploy origin/main`. Une
révision incorrecte déclenche une seconde récupération des trois images.
En cas de nouvel échec, le script quitte avant tout démarrage. Le script
ne publie aucune image et ne modifie pas le registre.

Compose démarre les dépendances, puis le script installe le pipeline et
le modèle Elasticsearch. Logstash charge les fichiers du dépôt. Kibana
importe le dashboard versionné après sauvegarde de la version existante. Les trois
services applicatifs démarrent ensuite avec les images locales contrôlées.
Le script attend les contrôles Docker et vérifie la réponse de /health.
La tâche kafka-init doit se terminer avec le code 0.

Consulter `bash ci/staging.sh status` pour diagnostiquer un démarrage
partiel. Utiliser `bash ci/staging.sh stop` pour arrêter uniquement le
staging en conservant ses volumes. Le déclenchement manuel reste disponible. Le rollback concerne
uniquement le déploiement piloté par auto_deploy.py.

## Dashboard Kibana de staging

Sur la branche de staging, exécuter `bash ci/kibana-dashboard.sh export`
pour récupérer le dashboard enregistré sur le port 5602 et ses dépendances.
Vérifier les six titres puis versionner le fichier NDJSON sans le modifier.
Pour tester avant fusion, lancer `bash ci/kibana-dashboard.sh install`.
Cette commande remplace les objets de même identifiant sur le port 15602
et sauvegarde le dashboard existant avec ses références sous
`~/.local/state/loganalyzer/kibana/`. Les événements restent dans chaque
environnement. En cas d’import partiel, réimporter la sauvegarde via
Saved Objects avec remplacement. Les objets nouvellement créés peuvent
subsister. Après fusion, deploy installe l’export versionné sans accès
au serveur de développement. Le contrôle des six titres ne vérifie pas
les valeurs affichées.

## Déploiement automatique sur Ubuntu

Le poste de staging interroge GitHub toutes les deux minutes pendant la session
utilisateur. Il faut Docker, Compose, Git, curl, Python 3 et une connexion à
GHCR en lecture pour les images privées. Le dépôt public reste accessible en
lecture sans fournir de jeton au script. Activer uniquement sur un poste où
les modifications fusionnées dans main sont approuvées pour une exécution
avec les droits Docker du compte local.

Après fusion et validation de main, depuis une copie à jour du dépôt, lancer
une seule fois les commandes suivantes. Répéter l’installation si le programme
de surveillance ou les unités systemd changent.

```bash
python3 ci/auto_deploy.py --check
bash ci/enable-auto-deploy.sh
journalctl --user -u loganalyzer-staging.service -n 50 --no-pager
```

Le premier passage déploie la version courante si elle est validée. Le programme
compare le SHA distant avec le dernier succès local, puis vérifie la dernière
exécution push sur main de ci.yml et les trois jobs Validation CI, Publication
dans GHCR et Vérification des images GHCR. Un contrôle ignoré, un échec ou
un SHA différent bloque la mise à jour. Un second contrôle de main précède
le lancement de staging.sh. La réussite GitHub précède le déploiement local.
Consulter le journal Ubuntu pour connaître le résultat du déploiement.

Chaque version dispose de sa propre copie sous
`~/.local/state/loganalyzer/cd/releases/<sha>` pour les montages Logstash.
Conserver les copies utilisées par les conteneurs. Les copies s’accumulent.
Le verrou local empêche deux passages automatiques simultanés. Avant une
intervention manuelle, arrêter le minuteur puis attendre la fin du service.

```bash
systemctl --user disable --now loganalyzer-staging.timer
systemctl --user is-active loganalyzer-staging.service
```

Seul un déploiement réussi écrit `~/.local/state/loganalyzer/cd/current`.
Un échec peut laisser des changements partiels. Le marqueur attempted bloque
une nouvelle exécution automatique du même SHA. Après diagnostic et correction,
relancer avec `python3 ~/.local/lib/loganalyzer/auto_deploy.py --retry`
puis réactiver avec `systemctl --user enable --now loganalyzer-staging.timer`.
En cas de double échec, suivre la procédure de restauration ci-dessous.

## Délais réseau

Les pulls explicites des dépendances d’intégration, de la vérification GHCR
et du staging ont jusqu’à trois tentatives sur certaines erreurs réseau
dont TLS handshake timeout. Les pauses sont de 10 puis 30 secondes.
Un refus d’accès, un certificat invalide ou une image introuvable interrompent
la commande. Les tests et la publication restent exécutés une seule fois.

## Retour automatique à la dernière version validée en staging

Pour la première installation du rollback, arrêter le minuteur avant la fusion
et attendre que le service soit inactif. Après la réussite de la CI et de GHCR
sur main, mettre à jour le dépôt puis réinstaller le programme avec
`bash ci/enable-auto-deploy.sh`. Le minuteur reprend alors ses contrôles.
Les scripts installés dans le dossier personnel restent indépendants de Git.

Avant la mise à jour, le programme vérifie la copie Git de secours désignée
par `current`. Il conserve les volumes et les copies de chaque version.
Un échec des téléchargements avant le premier démarrage Compose laisse
les conteneurs existants en place. Juste avant ce démarrage, staging.sh écrit
`pending`. En cas d’échec ultérieur, le programme relance le script de
la dernière version réussie avec ses configurations et ses images. Il attend
ses contrôles de santé et celui de Kibana. La version 08cc06a télécharge à
nouveau ses images GHCR. Les scripts suivants réutilisent les trois images
locales contrôlées pendant la restauration. Conserver ces images sur le poste.

Un rollback réussi laisse le déploiement en échec dans le journal et conserve
l’ancien SHA dans `current`. Le SHA rejeté reste dans `attempted`. Corriger
le problème et fusionner un nouveau commit. En cas d’interruption brutale,
le prochain passage examine `pending` avant de consulter GitHub. Sans succès
antérieur, aucune restauration automatique n’est possible.

En cas de double échec, `rollback-failed` suspend toute nouvelle mise à jour.
Lire les journaux, corriger la cause (Docker, espace, accès GHCR ou service
indisponible), puis reprendre la restauration sous le verrou du programme.

```bash
journalctl --user -u loganalyzer-staging.service -n 100 --no-pager
python3 ~/.local/lib/loganalyzer/auto_deploy.py --restore
curl -fsS http://127.0.0.1:18000/health
```

Le retour restaure les services et réapplique la configuration versionnée.
Il ne restaure ni les données ni les migrations de schéma. Prévoir une
sauvegarde séparée avant toute migration incompatible. Une panne survenue
après la fin des contrôles de santé ne déclenche pas ce mécanisme.

### Exercice reproductible sans toucher aux conteneurs

Dans l’environnement Python de test du dépôt, exécuter
`python -m pytest -v tests/unit/test_rollback.py`. Les scénarios créent deux
versions Git temporaires et remplacent le démarrage Docker par un script Bash
qui simule le succès ou la panne. Ils contrôlent les SHA, les blocages, la
reprise après interruption et le retour manuel après un double échec.

## Redémarrage du staging après une coupure

Après déploiement de cette version, Docker applique `unless-stopped` aux neuf
services permanents du staging. Docker relance les conteneurs existants lors
de son démarrage, même si GitHub est indisponible. Un arrêt manuel est respecté.
La tâche ponctuelle kafka-init conserve `restart: "no"`. Le développement et
la stack d’intégration conservent leurs propres réglages.

La CI vérifie le modèle Compose avec `bash checks/check_staging_restart.sh`.
Pour vérifier les conteneurs installés après déploiement, puis après un
redémarrage normal du PC, exécuter les commandes suivantes.

```bash
docker ps -aq --filter label=com.docker.compose.project=loganalyzer-staging |
  xargs -r docker inspect --format '{{.Name}} {{.HostConfig.RestartPolicy.Name}} {{.State.Status}}'
bash ci/staging.sh status
curl -fsS http://127.0.0.1:18000/health
```

Attendre la fin du démarrage de Kibana. Docker peut lancer les services
simultanément. Un service qui reste en vie mais devient unhealthy nécessite
un diagnostic. Le minuteur suit les versions et le rollback traite les échecs
pendant le déploiement. Pour maintenir le staging à l’arrêt même si une
nouvelle version arrive, désactiver aussi le minuteur avant un arrêt manuel.
Un retour à une version antérieure à ce changement réapplique ses anciens réglages.

## SCRUM-29 — Validation du rollback le 14 décembre 2026

Après la fusion de la PR #23, le service systemd a déployé la révision
`4b8488a` à 15 h 09 sur Ubuntu. Après redémarrage du PC, les neuf services
étaient sains au contrôle effectué après environ cinq minutes. Le conteneur
ponctuel `kafka-init` est resté arrêté avec le code 0. La webapp a répondu
`{"service":"webapp","status":"ok"}` et le minuteur était actif.

### Reproduire la panne en isolation

Depuis la racine du dépôt, utiliser Python 3.11 ou 3.12, Git avec les deux
révisions disponibles et Docker. Si les images sont absentes, se connecter
à GHCR avec un accès en lecture si nécessaire, puis les télécharger.

```bash
for rev in 08cc06a 4b8488a; do
  docker pull "ghcr.io/bigdata-loganalyser/loganalyzer-webapp:$(git rev-parse "$rev")"
done
```

Avec les deux images locales, lancer le test sans arrêter le staging.

```bash
python3 checks/rollback_docker.py
```

Le script appelle la fonction de déploiement de `ci/auto_deploy.py` avec
deux dépôts Git temporaires. Il simule la sélection et la validation GitHub
et remplace le script de déploiement complet par un scénario Docker réduit.
Les identifiants Git temporaires changent à chaque exécution. Les conteneurs
utilisent leur propre boucle locale sans publier de port. Le script supprime
le conteneur de test et le répertoire temporaire à la fin.

| Observation sur Ubuntu | Résultat |
| --- | --- |
| V1, image webapp `08cc06a` | Serveur HTTP de test accessible dans `7c896dbe3d5f` |
| V2, image webapp `4b8488a` | La commande de test provoque volontairement une sortie 42 |
| Retour automatique à V1 | Image initiale vérifiée et HTTP disponible dans un nouveau conteneur `a85b2d333dc5` |
| Nouvelle tentative de V2 | Bloquée avant tout nouveau lancement |

La ligne « Échec du déploiement » est attendue pour V2. Pour valider le test,
vérifier le code de sortie 0 du script et la dernière ligne suivante.

```text
OK : V1 restaurée, HTTP disponible, nouvelle tentative V2 bloquée.
```

La panne est injectée uniquement dans le test. La version `4b8488a` reste
celle du staging. Cet exercice valide la décision de rollback et la
recréation du conteneur. La restauration des neuf services ensemble,
les données persistantes et le comportement de Flask restent hors périmètre.

## Suivi du module K après la PR #24

La première tentative du [workflow 27](https://github.com/BigData-LogAnalyser/loganalyzer-saas-monitoring/actions/runs/49312276563)
a échoué pendant la récupération du statut SonarQube. La version `4b8488a`
est restée en staging. Après relance manuelle de la CI, le service Ubuntu
a déployé automatiquement `414d3bf` le 14 décembre à 15 h 55. Une requête
HTTP a échoué pendant la recréation des conteneurs. Les neuf services
étaient ensuite sains. Aucun rollback n’a été nécessaire.

- Étape 17 : [protocole et mesures historiques](performances-scrum31.md).
  La campagne de charge reste ouverte dans SCRUM-31.
- Étape 18 : badges visibles et protection de main vérifiée par la PR 29.
- Étapes 19 à 23 : production locale isolée et promotion manuelle vérifiées.
- Étape 24 : parcours fonctionnel de référence et six panneaux Kibana validés.
- Étapes 25 et 26 : consolidation documentaire et revue finale en cours.
  Le déploiement bleu-vert est facultatif et n'est pas implémenté.
- Après SCRUM-29 : [proposition de ticket pour le module I](suite-module-i.md).

## Badges du README et protection de main

Le badge CI Python suit le workflow ci.yml sur les pushes de main, y compris
la publication et la vérification GHCR. Le déploiement sur Ubuntu se vérifie
séparément dans le journal du service loganalyzer-staging.

Le badge de couverture affiche la mesure globale de la branche principale
analysée par SonarQube Cloud. Elle peut différer de la couverture du nouveau
code d’une PR et de la couverture Python calculée par pytest-cov.

La règle « Protection de main » impose une pull request et le contrôle
GitHub Actions « Validation CI ». Sur une PR, ce contrôle exige notamment
le succès du job SonarQube. Les badges servent à consulter les résultats.

## Tests JavaScript des interfaces

Le job Tests Python 3.11 exécute aussi les tests Node.js 24 pour produire
un seul rapport LCOV. Depuis la racine, avec l’environnement Python de CI
activé (Jinja2 installé), exécuter les commandes suivantes.

```bash
mkdir -p reports
npm ci --prefix tests/frontend --ignore-scripts --no-audit
node --test --experimental-test-coverage --test-coverage-include='app/static/*.js' \
  --test-reporter=spec --test-reporter-destination=stdout \
  --test-reporter=lcov --test-reporter-destination=reports/frontend.lcov \
  tests/frontend/*.test.cjs
```

Les tests de pages rendent les modèles Jinja avec des URL de test, puis
exécutent les scripts sélectionnés dans jsdom. Ils vérifient notamment
la recherche, les imports, les diagnostics, les indicateurs, Kibana et
la reprise du flux en direct. Les réponses HTTP et WebSocket sont simulées.
Ces tests ne mesurent ni la latence réelle ni le rendu graphique du navigateur.

Node calcule la couverture des scripts chargés. Le rapport LCOV est transmis
à SonarQube avec le rapport Python. Seule l’analyse de main permet de vérifier
la nouvelle valeur du badge global.

## Production locale de démonstration

Le déploiement en production est une décision manuelle sur Ubuntu. La CI
vérifie les modèles Compose avec `python3 checks/check_production.py`.
Le timer continue à gérer uniquement le staging. Les deux projets utilisent
des réseaux, volumes, bases MongoDB, clés Kibana et dossiers de versions
distincts. Aucun log du staging n’est copié. Cette installation sans
authentification est réservée à la boucle locale avec des données synthétiques.
Ne pas la publier sur Internet.

| Projet Compose | Application | Kibana | Après redémarrage du PC |
|---|---|---|---|
| loganalyzer-staging | 18000 | 15602 | Relance sauf arrêt volontaire |
| loganalyzer-production | 28000 | 25602 | Arrêtée |

### Avant la première promotion

Depuis la racine du dépôt, vérifier la configuration puis attendre que
le staging ait reçu le commit contenant ces scripts. Utiliser le même
compte Ubuntu et le même moteur Docker local que le timer.

```bash
bash ci/production.sh prepare
free -h
bash ci/production.sh check
```

La préparation génère une clé dans ~/.config/loganalyzer/production.env.
Le contrôle vérifie les neuf services, la réponse HTTP, les identifiants
locaux et les révisions OCI des trois images, puis la RAM disponible.
Le seuil prudent de 10 Gio est un choix de démonstration, à réévaluer
avec les mesures réelles. Il ne garantit pas la disponibilité de la mémoire.
Fermer les applications inutilisées si nécessaire. Pour une nouvelle
promotion, arrêter la production précédente si sa mémoire est nécessaire.
Garder le staging actif. Le premier démarrage de Kibana peut prendre
plusieurs minutes.

### Déployer la version approuvée

Vérifier les fonctionnalités en staging. Copier le SHA complet affiché
par check dans la commande suivante à la place de SHA_COMPLET.

```bash
bash ci/production.sh deploy SHA_COMPLET
bash ci/production.sh status
curl -fsS http://127.0.0.1:28000/health
curl -fsS http://127.0.0.1:18000/health
```

Le script refuse une version différente du staging courant. Il conserve
une copie Git dans ~/.local/state/loganalyzer/production/releases pour les
montages Logstash, réutilise les images locales sans compilation, configure
Elasticsearch et importe les six panneaux Kibana. Vérifier les neuf services
healthy, kafka-init terminé avec le code 0, puis ouvrir http://localhost:28000
et http://localhost:25602. Tester un import synthétique et contrôler son
absence du staging. Noter le SHA et les résultats dans le ticket.

En cas d’échec après lancement, status signale la promotion inachevée.
Le fichier current reste le dernier succès enregistré. Un déploiement
partiel peut avoir changé certains conteneurs. Le rollback automatique
concerne le staging uniquement. Examiner les logs Docker de production,
arrêter les conteneurs concernés et relancer la promotion après correction.
Une mise à jour peut interrompre temporairement le service.

Pour libérer la RAM après la démonstration, exécuter
`bash ci/production.sh stop`. Les volumes restent présents.
Pour une nouvelle démonstration, contrôler et promouvoir à nouveau
la version courante du staging.

[Repères CI/CD pour la soutenance et la maintenance](ci-cd-soutenance.md)
