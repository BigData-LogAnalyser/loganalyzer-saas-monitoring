# CI/CD — SCRUM-29

## État du premier lot

Configuration locale de pytest et premier lot de tests unitaires.
Aucun workflow GitHub Actions, déploiement staging, publication GHCR ou quality gate
Sonar n'est encore créé par ce lot. SCRUM-29 reste en cours.

## Outils

- pytest : exécution des tests et gestion des fixtures.
- pytest-cov et coverage.py : mesure du code et des branches exécutés ; rapports HTML/XML.
- Flake8 : installé pour la future étape de lint ; politique de lint à définir.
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

Tous les fichiers Python de production de `app`, `tracker`, `generator` et `live_worker`
sont inclus, y compris ceux qui n'ont pas encore de tests.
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
Rapport pour Sonar : `reports/coverage.xml`.

## Résultats locaux de préparation du lot

Sur une copie des sources de la révision `8c390e2d22637e135a883a7025f081717ba169a5`,
avec Python 3.12.16 : **135 tests réussis** ; couverture globale lignes + branches
**17,63 %**. Résultats des trois modules ciblés : validation **100 %**, lecture
**96,94 %**, cache **89,87 %**. Ces pourcentages ne sont pas une couverture globale
supérieure à 70 %. L'application Docker utilise Python 3.11 ; une exécution avec
cette version fera partie de la validation CI.

## Étapes suivantes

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
staging en conservant ses volumes. Le déclenchement manuel reste disponible. Aucun
retour automatique à la version précédente n’est encore installé.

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
Le retour automatique à la version précédente reste à implémenter.

## Délais réseau

Les pulls explicites des dépendances d’intégration, de la vérification GHCR
et du staging ont jusqu’à trois tentatives sur certaines erreurs réseau
dont TLS handshake timeout. Les pauses sont de 10 puis 30 secondes.
Un refus d’accès, un certificat invalide ou une image introuvable interrompent
la commande. Les tests et la publication restent exécutés une seule fois.
