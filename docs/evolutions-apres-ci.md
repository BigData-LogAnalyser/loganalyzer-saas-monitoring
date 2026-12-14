# Recherche, statistiques et diffusion Kafka

Bilan du 9 décembre 2026. Ces travaux reprennent le projet après la validation de la CI Python et du contrôle SonarQube sur la PR nº 20, au commit `4f30572`. [Exécution GitHub Actions de référence](https://github.com/BigData-LogAnalyser/loganalyzer-saas-monitoring/actions/runs/47699142208)

## Recherche générale dans les logs

Une recherche comme `sesson` pouvait manquer un log contenant `session_ended`. Elasticsearch indexe désormais aussi les mots qui composent cet identifiant. Pour un mot alphabétique d’au moins quatre lettres, la recherche générale compare le texte saisi à ces mots en tolérant une modification. Ainsi, `sesson` peut retrouver `session` dans `session_ended` et `timout` peut retrouver `TIMEOUT` dans `REPORT_TIMEOUT`.

Le template Elasticsearch configure le sous-champ `loganalyzer.search_text.words` pour les nouveaux index. Pour les index existants, le script affiche d’abord les documents à actualiser. L’option `--apply` applique ensuite la migration. [Script de mise à jour](../checks/update_search_words.py) · [Cas de régression](../tests/integration/test_import_journey.py)

## Cinq graphiques dans l’application

Chaque page propose une section de statistiques repliable entre son premier bloc et sa liste. Le titre de chaque graphique affiche une explication au survol ou au focus clavier. Les statistiques portent sur l’ensemble des enregistrements concernés, toutes pages confondues.

| Page | Graphique | Ce qu’il permet de lire |
| --- | --- | --- |
| Fichiers importés | Formats des fichiers importés | Part des fichiers confirmés par format, avec JSON et JSONL regroupés. Les filtres de la liste s’appliquent. |
| Fichiers importés | État du traitement | Part des imports filtrés dans chaque statut, par exemple « Terminé » ou « Partiel ». |
| Fichiers importés | Logs indexés et rejetés par format | Nombre de lignes indexées et rejetées pour chaque format. Un seul fichier peut contenir les deux. |
| Historique des recherches | Recherches par jour | Nombre de recherches enregistrées par jour d’exécution en UTC. Une relance compte comme une nouvelle recherche. |
| Historique des recherches | Recherches avec ou sans résultat | Part des recherches ayant renvoyé au moins un résultat et part de celles ayant renvoyé zéro résultat au moment de leur exécution. |

## Logs en direct avec Kafka

Le worker envoie les événements simulés à Logstash et vérifie leur indexation dans Elasticsearch. Après confirmation, il publie chaque événement dans le topic Kafka `loganalyzer.live.v1`. Flask lit ce topic pour diffuser les logs aux navigateurs par WebSocket. Chaque connexion dispose de sa propre position de lecture et peut reprendre après le dernier événement reçu. Redis gère toujours le cache des statistiques, les commandes et l’état de la simulation. [Architecture et procédure de validation](temps-reel.md)

### Essai Docker du 9 décembre

| Vérification | Résultat observé |
| --- | --- |
| Réception et indexation | 128 événements distincts reçus sur 128, tous retrouvés dans Elasticsearch. |
| Deux connexions simultanées | Les deux ont reçu les mêmes événements dans le même ordre. |
| Reconnexion pendant la simulation | La connexion interrompue a rattrapé les événements manqués. |
| Délai entre génération et confirmation d’indexation | Médiane de 66,91 ms, 95ᵉ percentile de 73,57 ms et maximum de 297,82 ms. Les 128 mesures sont sous la cible de 1 000 ms. |

Pour reproduire cet essai sur la pile Docker démarrée, exécuter la commande suivante depuis la racine du dépôt, lorsqu’aucune simulation n’est active. Elle génère des logs et écrit son rapport dans le conteneur webapp.

```bash
docker compose exec -T webapp python - \
  --api-url http://webapp:8000 \
  --output /tmp/validation-kafka < checks/validate_live.py
```

Le rapport de l’essai s’intitule `live-20261209T193318Z.json`. L’affichage dans le navigateur, les notifications et les boutons Pause/Reprendre restent à vérifier manuellement pour cette version.
