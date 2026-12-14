# SCRUM-29 — troisième lot : composants et contrôles de santé

## Portée et résultat de préparation

Sur la copie des sources fournie (révision de base 8c390e2), avec Python 3.12.16 :
**409 tests réussis** ; couverture globale lignes et branches **72,13 %**.
Le seuil de 71 % est franchi. Les fichiers de production et le périmètre de
couverture des deux premiers lots restent inchangés.

Ce lot ajoute 188 vérifications pytest, dont la reprise de six méthodes de test
existantes dans `tracker/checks/test_followup.py`. Les anciens tests restent
versionnés à leur emplacement d'origine et sont exécutés par un adaptateur.

| Composant | Couverture lignes et branches |
| --- | ---: |
| Générateur | 98,50 % |
| Worker live | 96,21 % |
| API et logique de diffusion live | 95,51 % |
| État d'import | 100,00 % |
| Transport vers Logstash | 100,00 % |
| Coordination du tracker | 78,70 % |
| Lecture des confirmations et rejets | 98,86 % |
| Lecture des fichiers du tracker | 98,65 % |
| Santé des services | 100,00 % |

## Vérifications ajoutées

- Générateur : scénarios à graine fixe, respect du contrat commun, diagnostics des
  six événements volontairement invalides, équivalence des fichiers CSV/JSONL/TXT,
  validation des arguments et refus d'écraser un dossier existant.
- Tracker : états finaux, limites des compteurs, numérotation physique des lignes,
  encodage et en-tête, rejets dédupliqués et limités au bon import, confirmations
  Elasticsearch par lots, identité exacte des documents, contrôle des chemins et
  des liens symboliques, empreinte du fichier, suivi de progression, pannes et reprise.
- Worker : contrôle du primaire de l'index, absence de données de chauffe, mesure
  du premier événement depuis sa génération, envoi HTTP incertain suivi de sa
  confirmation, confirmation tardive, expiration d'une confirmation manquante,
  changement de jour, publication après confirmation, cycles sessions/requêtes,
  percentiles et fenêtres temporelles, redémarrage et verrou du worker.
- Live côté Flask : validation des commandes, origine, signalement d'un worker
  absent et d'une simulation déjà active, filtres de curseur, logique de rattrapage,
  alerte de rétention dépassée, ping/pong, fermeture et erreur Redis.
- Santé : états des services, réponses trop volumineuses, fermeture du client Redis,
  réponse JSON Kibana avec HTTP 503 et maintien des autres contrôles en cas de panne.

## Isolation et limites

Les modules de production sont importés directement. Aucune fonction n'est
extraite par AST pour cette mesure. Les alias d'import nécessaires aux anciens
tests et au worker sont installés uniquement pendant les tests puis restaurés.
Les variables de configuration de test sont temporaires ; aucun `.env` n'est modifié.
Les jeux de fichiers utilisent les répertoires temporaires nettoyés par pytest.
La commande du générateur utilise une mini-référence temporaire pour tester sa
copie ; elle ne vérifie pas le contenu du jeu `samples` du dépôt.

Les clients réseau et l'horloge du worker sont simulés. La logique du gestionnaire
WebSocket est exécutée avec une socket simulée ; cela ne vérifie pas la négociation
HTTP/WebSocket, le vrai Redis, l'atomicité effective du script Lua ni le transport
entre services. Ces points nécessitent les tests d'intégration isolés prévus.
Ces tests ne constituent pas une nouvelle mesure de latence réelle.

Les fichiers encore à 0 % restent inclus, notamment `app/main.py`, la consultation
des fichiers et certains modules de documentation. Franchir le seuil global
ne démontre pas que tous les parcours sont testés. Les tests d'import de la webapp
et de ses erreurs doivent compléter la suite ; puis le lint et la CI seront configurés.

## Installation et exécution

Après les premier et troisième lots, depuis la racine du dépôt :

```bash
python3 ~/Downloads/installer-scrum29-tests-composants.py
git diff --check
.venv-ci/bin/python -m pytest -q --cov \
  --cov-report=term-missing --cov-report=html --cov-report=xml
```

Rapport visuel : `reports/coverage-html/index.html`.
Rapport exploitable par les outils qualité : `reports/coverage.xml`.
Les rapports sont exclus de Git par le premier lot.
Les résultats doivent être rejoués localement puis en CI avec Python 3.11,
qui est la version utilisée dans les images de l'application.

Le contrôle Flake8 de préparation porte sur `E9,F63,F7,F82,F401` dans les nouveaux
fichiers ; la politique complète de lint reste à définir. Aucun workflow CI/CD,
push d'image, déploiement ou rollback n'est installé par ce lot. SCRUM-29 reste en cours.
