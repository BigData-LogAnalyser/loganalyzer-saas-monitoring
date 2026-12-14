# Tests — SCRUM-29 / préparation SCRUM-30

## Tests unitaires déjà automatisés

```bash
.venv-ci/bin/python -m flake8 app tracker generator live_worker tests checks ci --count --statistics
.venv-ci/bin/python -m pytest -q -m 'not integration and not e2e' --cov \
  --cov-report=term-missing --cov-report=html --cov-report=xml
```

Le périmètre de couverture et le seuil de 71 % ne changent pas.
Ce lot ajoute 12 contrôles unitaires d'isolation de la configuration CI. Sur la
copie de préparation sous Python 3.12.16 : 421 tests unitaires réussissent,
5 tests d'intégration sont désélectionnés et la couverture reste 72,28 %.
Un pytest local sans sélection ignore les tests d'intégration faute de marqueur
CI ; un résultat skipped ne constitue pas une validation d'intégration.

## Premier lot d'intégration réelle

```bash
python3 checks/run_ci_integration.py
```

Prérequis : Ubuntu/Linux, accès à Docker Engine et Docker Compose sans sudo,
accès aux registres d'images et à pip pour la construction initiale, mémoire
suffisante pour une seconde stack (budgets de conteneurs cumulés environ 4,7 Gio).
Le premier lancement télécharge les images et peut prendre plusieurs minutes.

Le lanceur :

1. Crée un projet `loganalyzer-ci-<12 caractères aléatoires>` et un dossier unique
   `reports/integration-<identifiant>/`.
2. Charge uniquement `compose.ci.yml` avec `ci/integration.env` ; le `.env`
   de développement n'est pas chargé. Vérifie le modèle Compose résolu avant
   de lancer ou supprimer des ressources.
3. Construit les images de la webapp, du tracker et du lanceur de tests.
4. Démarre les vrais Elasticsearch, MongoDB, Redis et Logstash.
5. Refuse de préparer des bases contenant déjà des données applicatives,
   installe le pipeline Elasticsearch et le template versionnés et pose des
   marqueurs CI à identifiant unique dans MongoDB et Redis.
6. Démarre la webapp et le tracker réels puis exécute pytest dans le réseau CI.
7. Collecte les logs et tente de supprimer les conteneurs, réseau et volumes
   de ce seul projet, même après un échec. Les rapports restent sur l'hôte.

Aucun port hôte n'est publié. Aucun volume externe ou nom global de conteneur
n'est accepté. Aucun tag de build du développement n'est utilisé. Les montages
hôte sont en lecture seule, sauf le dossier unique des rapports. Le contexte
Docker de l'image de test est filtré par `ci/Dockerfile.integration.dockerignore`
pour exclure notamment `.env`, `.git`, environnements virtuels et anciens rapports.
Les images/couches de construction restent dans le cache Docker ; aucun prune
ou nettoyage global d'images n'est lancé.

## Données et scénarios

Les références réutilisées sont `samples/valides`, `samples/invalides`,
`samples/cibles`, `samples/mixte.jsonl` et `samples/attendus.json`.
Leur empreinte est consignée par le validateur historique dans son bilan.
Les imports reçoivent de nouveaux UUID à chaque exécution et des noms contenant
l'identifiant d'essai. Les jeux utilisent des événements synthétiques du
4 novembre 2026 et des périodes explicites dans les recherches/KPI.

Cinq tests pytest d'intégration sont prévus :

1. Réutilisation des **12 scénarios du script SCRUM-18**
   `checks/validate_ingestion.py` : 3 formats valides, 3 invalides sémantiques,
   5 erreurs de structure et un fichier mixte. Vérifie aperçu/confirmation,
   idempotence, originaux, MongoDB, documents ECS, champs dérivés, dates de
   réception, bilan réel et diagnostics. Aucun de ces contrôles n'est réécrit
   ou remplacé par une réponse simulée.
2. Recherche des 4 documents de chaque import de référence, filtre ERROR,
   détails réels, export relu avec csv et historique comparé à MongoDB.
3. Liste des 4 imports confirmés et cohérence des compteurs et statuts.
4. Dashboard sur une période fixe et cache Redis réel : 22 logs (3 fois 4
   références + 10 événements mixtes), 4 imports, 3 erreurs, 2 utilisateurs
   distincts, 13 réponses HTTP à 125 ms en moyenne, 3 SQL lentes à 1200 ms,
   3 usages tasks ; premier calcul MISS puis lecture HIT identique ; filtre
   d'organisation vide distinct du résultat précédent.
5. Annulation d'un brouillon valide puis refus de sa confirmation, absence
   de métadonnées d'import, erreurs HTTP 400/404 et recherche sans résultat.

Il ne s'agit pas encore d'un test de navigateur, de charge ou de latence live.
Les scénarios de panne technique Logstash (script SCRUM-18 séparé), de WebSocket
réel et les autres extensions devront compléter cette base avant de revendiquer
la totalité de SCRUM-30. La CI GitHub existante reste à deux versions Python ;
le job d'intégration Docker a été préparé après le succès local du 6 décembre.
Sa première exécution GitHub reste à confirmer.

## Rapports et nettoyage

Dans le dossier affiché par le lanceur :

- `run.json` : identifiant du projet, commit de base, résultat, code de sortie
  et `cleanup_succeeded` (si des ressources ont été lancées) ;
- `compose.json` : configuration CI résolue, sans secret ;
- `ingestion/bilan-*.json` : résultats détaillés des 12 scénarios existants ;
- `integration.xml` : résultats JUnit des cinq tests ;
- `services.log` : logs des seuls services CI.

Succès attendu : le validateur annonce 12 scénarios réussis, pytest annonce
5 passed, le lanceur retourne 0, et `run.json` contient `PASS` et
`cleanup_succeeded: true`. Une erreur de construction ou de démarrage peut
survenir avant la création des rapports pytest ; consulter services.log et
l'erreur enregistrée dans run.json.

Le nettoyage des données est la suppression des volumes dédiés de ce projet
éphémère. Aucun delete_by_query, drop_database ou flushall ne vise les bases de
travail. Une interruption forcée du système peut empêcher le nettoyage ; en
cas de nettoyage incomplet, le bilan donne le nom exact du projet à examiner.
Ne pas utiliser une commande down/prune globale pour le remplacer.

## État réel de validation

Préparation : le modèle a été résolu avec Docker Compose 5.1.3 et les contrôles
d'isolation ont réussi ; lint Python sans signalement ; 421 tests unitaires
réussis et couverture 72,28 %. Aucun Docker Engine n'est utilisé dans cet
espace de préparation : l'exécution réelle de la stack et des cinq tests a ensuite été confirmée
sur le poste Docker (résultat ci-dessous). La validation GitHub reste à réaliser.

Conserver le dossier de rapports, le résultat effectivement obtenu et le lien
GitHub quand le job d'intégration sera ajouté. Ne pas déclarer les cinq tests
réussis avant cette exécution.

Référence Docker pour l'isolation par nom de projet :
https://docs.docker.com/compose/how-tos/project-name/


## Résultat local confirmé — 6 décembre 2026

La sortie du lancement transmise confirme : 12 scénarios d'ingestion réussis,
aucun échec ; 5 tests pytest réussis en 16,94 secondes ; suppression de tous les
conteneurs, volumes et réseau de la stack CI. Ce temps concerne les tests seuls,
pas la construction, le démarrage ou un test de performance.
Le premier essai réel local est donc validé, au-delà de la préparation décrite
plus haut. Le job GitHub d'intégration est maintenant préparé dans le workflow
pour exécuter le même lanceur ; sa première exécution hébergée reste à confirmer.

## Images applicatives de SCRUM-29

Après le lint et les tests, le job **Construction des images Docker** construit les trois services développés dans le dépôt. Il s’exécute en parallèle de l’intégration Docker. Le contrôle obligatoire **Validation CI** exige sa réussite.

| Image | Vérification dans le conteneur construit |
| --- | --- |
| `loganalyzer-webapp` | L’application Flask charge ses routes et répond à `/health` avec le statut 200 et la valeur `ok`. |
| `loganalyzer-tracker` | Le module du tracker et sa fonction de traitement des imports se chargent. |
| `loganalyzer-live-worker` | Le module de simulation se charge avec le générateur et le client Kafka. |

Pour reproduire ces contrôles sur une copie propre du commit, exécuter `bash ci/build-images.sh` à la racine du dépôt avec Docker démarré. Le script utilise le SHA complet de Git comme tag et comme label OCI de révision. Pour une pull request, le SHA désigne le commit de fusion temporaire testé par GitHub Actions.

Après la construction, GitHub Actions conserve les trois images ensemble pendant sept jours dans l’artefact `images-docker-<sha>-<tentative>`. Pour les récupérer, télécharger l’artefact de l’exécution réussie, extraire son ZIP, puis exécuter `docker image load --input images.tar.gz` dans le dossier extrait.

### Publication et vérification dans GHCR

Sur une pull request, les deux jobs GHCR sont ignorés. Après la fusion, un push sur `main` déclenche une nouvelle CI pour le commit intégré. Lorsque **Validation CI** réussit, **Publication dans GHCR** recharge l’archive de cette exécution par son identifiant et contrôle les trois révisions avant le premier envoi. Ce job utilise le jeton automatique de GitHub Actions avec le droit `packages: write`. L’organisation doit autoriser la création des paquets et, pour un paquet existant, donner au dépôt le droit de le publier.

**Vérification des images GHCR** utilise une autre machine et le droit `packages: read`. Elle télécharge les trois images, vérifie la révision Git et affiche leurs références avec empreinte dans le résumé. Utiliser un ensemble de trois références issu d’une vérification réussie pour le staging. Si un envoi échoue, relancer les jobs en échec pendant les sept jours de conservation de l’archive. Si elle a expiré, relancer toute la CI du commit.

Pour reproduire le téléchargement depuis Ubuntu, utiliser le SHA complet affiché pour le push sur `main`. Pour des images privées, se connecter au préalable avec `docker login ghcr.io` et un compte autorisé en lecture.

```bash
read -rp "SHA complet du commit publié sur main : " revision
for service in webapp tracker live-worker; do
  docker pull "ghcr.io/bigdata-loganalyser/loganalyzer-$service:$revision" || break
done
```
