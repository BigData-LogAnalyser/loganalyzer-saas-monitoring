# Module temps réel — SCRUM-28

## Portée et état de livraison

Cette version ajoute une simulation continue commune, une page `/live`,
un WebSocket natif `/ws/live` et un worker Docker dédié. La version initiale utilisant Redis Streams a été
exécutée et contrôlé dans l’environnement Docker du projet les 29 et
30 novembre 2026. Les résultats historiques ci-dessous concernent cette version. Le contrôle Kafka se lance avec la procédure de validation de ce document.
La cible de latence inférieure à une seconde n’est cependant pas respectée
sur toutes les mesures ; les dépassements restent explicitement documentés.

## Architecture

Le bouton Démarrer commande une seule simulation Faker pour tous les navigateurs.
Le worker `live_worker` envoie progressivement les événements par HTTP à Logstash
sur le port interne 8081. Le pipeline `live` réutilise les scripts de parsing,
validation et normalisation, puis indexe les documents dans `loganalyzer-logs-*`.
Le pipeline `main`, son port 8080 et le tracker des fichiers restent distincts.
Aucun enregistrement fictif de fichier importé n’est créé dans MongoDB.
Les événements live n’ont pas de `loganalyzer.upload_id` ni de `log.file`.
Ils disposent de `loganalyzer.source_kind=live` et `loganalyzer.live.*`.

Le worker vérifie les identifiants des événements en attente via `_mget` temps réel.
Il ne scrute pas les recherches Elasticsearch pour découvrir les nouveaux logs.
Un événement n’est publié qu’après confirmation de son existence dans Elasticsearch.
Le worker publie ce document dans le topic Kafka `loganalyzer.live.v1`
et attend l’acquittement du broker. Une partition conserve l’ordre de publication.
Chaque WebSocket Flask lit cette partition avec son propre consommateur.
Deux onglets peuvent donc recevoir le même événement.
Redis conserve les commandes, le verrou du worker, les métriques et les présences.
Les instantanés des métriques sont également poussés, une fois par seconde.
Le navigateur n’effectue aucune recherche HTTP périodique. Les contrôles bornés
`_mget` côté worker servent à confirmer les événements soumis par cette source.

L’identifiant `stream:<UUID>:<sequence>` est stable. Un acquittement HTTP Logstash
ne suffit pas à prouver l’indexation. Un événement non confirmé après 15 secondes
est comptabilisé comme tel, sans être présenté comme indexé ou rejeté de données.
Les erreurs de pipeline sont écrites dans `live-rejections.jsonl` ; leur consultation
technique reste distincte du suivi des fichiers importés.

La diffusion concerne cette source de simulation. Les imports historiques ou les
documents indexés par un autre producteur ne sont pas automatiquement diffusés sur
cette socket. Le module ne doit pas être présenté comme un changefeed Elasticsearch général.

## Mise en place et vérification

1. Appliquer la livraison sur la branche SCRUM-28, puis exécuter `docker compose config --quiet`.
2. Construire `webapp` et `live_worker` : `docker compose build webapp live_worker`.
3. Ajouter les nouveaux champs au template et aux index existants, sans suppression :

```bash
docker compose run --rm --no-deps --entrypoint python \
  -v "$PWD/checks:/checks:ro" \
  -v "$PWD/elasticsearch/templates:/templates:ro" \
  webapp /checks/setup_live.py /templates/loganalyzer-logs.json
```

Elasticsearch doit être démarré et healthy avant cette migration.
Le script préserve les réglages du template actif ; il ajoute uniquement les champs live.
Il ne supprime aucun index, ne change pas les replicas et ne force pas le refresh.

4. Vérifier les deux configurations avant de redémarrer Logstash :

```bash
docker compose run --rm --no-deps \
  --entrypoint /usr/share/logstash/bin/logstash \
  logstash --path.data /tmp/loganalyzer-live-configcheck --config.test_and_exit
```

Cette commande doit confirmer la configuration et les tests Ruby, y compris les
cas existants du normaliseur. En cas d’erreur, ne pas redémarrer les services modifiés.

5. Recréer Logstash pour charger `pipelines.yml` :

```bash
docker compose up -d --no-deps --force-recreate --wait --wait-timeout 600 logstash
docker compose up -d webapp live_worker
docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --describe --topic loganalyzer.live.v1
```

Les ports 8080 et 8081 restent internes. Flask est lancé avec Gunicorn, un worker
et 24 threads. La vue live est limitée à environ huit connexions simultanées ;
il s’agit d’un dimensionnement de démonstration, pas d’un engagement de charge.
Compose démarre le broker Kafka et initialise le topic avant de démarrer le worker. La section de santé historique
conserve ses six dépendances ; la disponibilité du worker est affichée dans la page live.

## Utilisation

- Ouvrir `/live` depuis la navigation (ordinateur et menu mobile).
- Choisir un scénario normal, erreurs ou lenteurs, un débit cible de 1 à 20 événements/s
  et une durée de 10 à 600 secondes ; cliquer sur Démarrer.
- Un second démarrage simultané reçoit HTTP 409. Le débit est une cible maximale de
  génération, pas un débit garanti si Logstash ou Elasticsearch ralentit.
- Arrêter clôt les cycles synthétiques puis attend les confirmations en cours.
- Mettre en pause fige les logs, métriques et graphiques visibles. La réception et
  l’indexation continuent. Reprendre affiche le dernier état et les dernières lignes
  conservées ; les anciens points de graphique manqués ne sont pas reconstruits.
- Les filtres niveau/service portent sur le buffer affiché, sans recalculer les
  métriques globales de la simulation. Vider l’affichage ne supprime aucune donnée ES.
- Le buffer propose 100, 300 ou 1 000 lignes. Un compteur signale les lignes remplacées.
- Les niveaux sont colorés et nommés ; le détail JSON est inséré par `textContent`.
- Le défilement automatique est désactivable et le détail se ferme aussi avec Échap.

## Métriques et population

Les métriques ne passent pas par le cache KPI de 60 secondes du dashboard historique.
Elles concernent les événements confirmés de la simulation courante :

| Mesure | Définition |
|---|---|
| Logs/seconde | Nombre de confirmations au cours de la dernière seconde glissante |
| Erreurs/minute | ERROR et CRITICAL confirmés au cours des 60 dernières secondes |
| Requêtes actives | Identifiants ayant un début confirmé et pas encore de fin confirmée |
| Utilisateurs connectés | Nombre de sessions synthétiques ouvertes ; une identité distincte par session |
| Onglets live | Connexions de consultation actives, distinctes des sessions du SaaS simulé |

Les phases `session_started`, `session_ended`, `request_started`, `request_finished`
sont explicites dans le contexte live. Les débuts sont des événements applicatifs ;
les fins de requêtes sont des événements HTTP avec durée et statut. Ce sont des
mesures de la simulation, pas une déduction de connexions réelles à partir d’anciens logs.
Les compteurs peuvent être transitoirement incomplets tant que des événements restent
en attente. En présence d’événements non confirmés, l’interface les marque comme
potentiellement incomplets. Après interruption du worker, la simulation doit être
redémarrée explicitement ; ses métriques ne sont pas reconstruites depuis Elasticsearch.

## Reconnexion, rétention et défaillances

L’interface affiche connecté/déconnecté et réessaie avec un délai croissant jusqu’à
15 secondes, plus une petite variation aléatoire. Elle reprend après le dernier offset
Kafka reçu. À la première connexion, Flask se place à la fin du topic. Les événements rejoués ne déclenchent pas de nouvelles notifications.
Si le curseur est antérieur à la rétention, une reprise partielle est signalée.
La liste est bornée et les doublons encore présents dans son buffer sont éliminés.

Le broker KRaft de démonstration utilise un volume Docker dédié et une seule
réplique. Le topic autorise une journée ou 64 Mio de rétention par partition,
avec nettoyage par segments. La reprise côté application est limitée aux
5 000 derniers offsets encore disponibles. Lors de la migration, un onglet
possédant un ancien curseur Redis reçoit un avis de reprise partielle.
Les anciens événements déjà indexés restent consultables dans Elasticsearch.

En cas de perte du worker ou d’échec de publication, la simulation peut être
interrompue après une indexation Elasticsearch réussie. Elle se relance
explicitement. Redis conserve l’état volatil de la simulation.

## Notifications

Un log ERROR/CRITICAL ou une réponse HTTP strictement supérieure à 3 secondes
produit une alerte visuelle. Le titre de l’onglet et son icône affichent un compteur en arrière-plan ;
la barre supérieure signale l’alerte. Les notifications desktop exigent un clic
explicite et l’autorisation du navigateur. Leur refus ne bloque pas le flux.
Le son est optionnel, désactivé au départ et activé par une action utilisateur.
Les notifications intrusives sont limitées à une par cinq secondes. Elles sont
suspendues pendant la pause d’affichage et lors du rattrapage de reconnexion.
Le compteur ne représente que les alertes reçues pendant l’observation active.
Aucun email, Slack ou webhook externe n’est envoyé par ce module.
Les préférences ne sont pas persistées après rechargement de la page.

## Mesure de latence

La cible de l’énoncé est inférieure à une seconde pour le traitement et l’indexation.
La mesure principale utilise une horloge monotone dans le worker : génération de
l’événement, puis première confirmation `_mget` de son indexation. C’est une borne
supérieure observée, incluant le délai entre vérifications et l’attente d’ordre du flux.
Elle ne démontre pas la visibilité dans une recherche ES, liée au refresh, ni dans Kibana.
La fenêtre affichée conserve les 1 000 dernières mesures (P50, P95, maximum et proportion
strictement inférieure à 1 000 ms).

La mesure secondaire génération → réception navigateur est une estimation : un ping
WebSocket estime le décalage d’horloge par le milieu de l’aller-retour. Elle n’est pas
assimilée à une mesure précise du rendu à l’écran. Le navigateur peut être ralenti
ou suspendu en arrière-plan ; cette limite doit figurer dans le rapport.

## Validation à exécuter dans le projet

```bash
mkdir -p docs/validation-temps-reel
docker compose exec -T webapp python -c 'import sys; print(sys.version)'
docker compose run --rm --no-deps \
  --user "$(id -u):$(id -g)" --entrypoint python \
  -v "$PWD/checks:/checks:ro" \
  -v "$PWD/docs/validation-temps-reel:/results" \
  webapp /checks/validate_live.py --api-url http://webapp:8000 --output /results
```

Le script crée une simulation réelle, vérifie le WebSocket, le double départ refusé,
la diffusion dans le même ordre vers deux connexions, une reconnexion avec rattrapage, la fin des cycles, les documents Elasticsearch et
les latences. Il conserve les logs créés. Il échoue si la cible de latence n’est
pas tenue et distingue cet échec de performance des contrôles fonctionnels réussis.
Ne pas le lancer pendant une autre simulation.

Vérifications manuelles distinctes : deux onglets, filtres niveau/service, pause/reprise,
buffer 100 lignes et dépassement, arrêt de simulation, notifications accordées/refusées,
son activé/désactivé, onglet en arrière-plan, reprise après déconnexion, détail avec
contenu ressemblant à du HTML, responsive 324/720 px et console navigateur.
Dans Réseau → WS, vérifier le statut 101 et les messages ; aucune requête HTTP de
polling ne doit alimenter la liste ou les métriques. Contrôler aussi un import de
référence : le pipeline main et le suivi doivent rester fonctionnels.
Les résultats ne sont pas déclarés acquis avant exécution.

## Sources techniques

- Flask-Sock : https://flask-sock.readthedocs.io/en/latest/web_servers.html
- Chart.js : https://www.chartjs.org/docs/latest/developers/updates.html
- Logstash HTTP : https://www.elastic.co/guide/en/logstash/8.19/plugins-inputs-http.html

Le fichier Chart.js 4.5.1 et sa licence MIT sont livrés localement dans `app/static/vendor/`.
Le rendu du dashboard historique en SVG n’est pas remplacé par cette livraison ;
l’écart E-02 de SCRUM-27 reste distinct. De même, le pipeline live additionnel ne
constitue pas à lui seul la séparation CSV/JSON réclamée par l’écart E-01.

## Actualisation des fenêtres après arrêt

Les dates des confirmations récentes sont conservées avec le dernier état Redis.
Flask recalcule les fenêtres d’une seconde et de 60 secondes à chaque instantané
poussé au navigateur, même après la fin de la simulation. Le débit revient donc à
zéro sans nouvel événement et les erreurs sortent progressivement de leur fenêtre.
La liste interne des dates n’est pas transmise au navigateur. Les totaux et latences
restent conservés. Le calcul des latences continue d’utiliser une horloge monotone.
Les anciens instantanés sans liste de dates ne permettent pas une reconstruction
exacte de la fenêtre d’erreurs ; après une minute depuis leur fin, leurs deux débits
sont remis à zéro. Les nouvelles simulations disposent de la fenêtre complète.

## Bilan des contrôles des 29 et 30 novembre 2026

### Exécution et protocole

- Huit services Docker démarrés et healthy.
- Configuration Logstash validée ; pipelines `main` et `live` chargés.
- Test automatisé : connexion WebSocket, paramètres invalides refusés,
  double démarrage refusé, réception des événements, reconnexion avec
  rattrapage, fermeture des cycles et présence dans Elasticsearch.
- Absence de faux contexte de fichier importé vérifiée.
- Six tests des fenêtres temporelles réussis après correction :
  expiration des débits, conservation des totaux et latences,
  et absence de transmission des données internes de calcul au client.

### Résultats de latence

| Essai | Événements mesurés | P50 | P95 | Maximum | Mesures sous 1 seconde |
|---|---:|---:|---:|---:|---:|
| 29 novembre, 20:51:55 UTC | 117 | 70,04 ms | 138,89 ms | 1 618,16 ms | 116/117 |
| 29 novembre, 21:19:10 UTC | 132 | 67,28 ms | 74,22 ms | 119,56 ms | 132/132 |

Preuves conservées :

- [Premier essai : dépassement de la cible](validation-temps-reel/live-20261129T205155Z.json)
- [Second essai : toutes les mesures sous la cible](validation-temps-reel/live-20261129T211910Z.json)

Un contrôle manuel du 30 novembre montre également un maximum de
1 346,69 ms, avec 84 mesures sur 85 sous une seconde.
Les essais conformes ne suppriment pas les dépassements observés.
La cause de ces dépassements n’est pas établie ; la conformité de
performance reste partielle dans les conditions testées.

### Contrôles manuels

- Filtres niveau ERROR et service task-service combinés.
- Buffer limité à 100 lignes, avec remplacement des anciennes lignes.
- Pause de l’affichage, puis reprise avec actualisation des événements
  et des métriques ; la génération et l’indexation continuent pendant la pause.
- Retour du débit à zéro et expiration de la fenêtre des erreurs après arrêt.
- Notifications desktop observées pendant une simulation.
- Détail fermé avec Échap.
- Interface vérifiée à 720 px et 324 px.
- Absence d’erreurs JavaScript signalée pendant une simulation.
- Contrôle ciblé du parcours historique : recherche filtrée sur un import
  CSV retournant les quatre événements attendus.

Ces contrôles manuels ont été communiqués pendant la revue.
Ils ne valent pas validation des cas non exécutés : refus de permission,
son, surcharge, perte de Redis ou crash du worker.
Les limites de reprise décrites plus haut restent applicables.

## Préparation de la destination et diagnostic de latence

Le worker prépare l'index UTC du jour avant la génération du premier événement.
Il utilise le template Elasticsearch actif sans imposer de nouveaux mappings,
replicas ou réglages de refresh. L'index existant et ses documents sont conservés.
Il attend un shard primaire disponible ; un échec de préparation interrompt
le démarrage au lieu de générer des événements vers une destination indisponible.
Le même contrôle est effectué lors d'un changement de jour UTC.

La durée de préparation est journalisée séparément sous `LIVE_PREPARATION`.
Aucun événement de chauffe n'est créé. Dès le premier événement généré,
la mesure reste génération → confirmation Elasticsearch, premier événement inclus.
`LIVE_LATENCY` décompose les premiers événements et ceux dont la latence atteint
250 ms : `send_ms` couvre génération et envoi HTTP ; `confirmation_ms` couvre
l'attente restante jusqu'à la confirmation, y compris l'ordre de publication.
Ces valeurs sont des observations, pas des temps internes exacts de Logstash ou ES.

Cette modification évite d'imposer la création automatique de l'index au premier
log. Elle ne prouve pas que cette création explique tous les dépassements.
Les bilans précédents restent valables pour leurs révisions ; des mesures Docker
après modification sont nécessaires avant toute nouvelle conclusion de conformité.


## Résultat après préparation de l’index — 30 novembre 2026

La validation après modification a reçu et confirmé 126 événements sur 126,
premier événement inclus, sans événement non confirmé.

- P50 : 67,16 ms.
- P95 : 76,23 ms.
- Maximum : 632,45 ms.
- 126/126 mesures strictement inférieures à une seconde.
- Reconnexion avec rattrapage, fermeture des cycles et présence dans
  Elasticsearch vérifiées.

[Dernier bilan automatisé](validation-temps-reel/live-20261130T210333Z.json)

[Capture de la mesure](captures/temps-reel/latence-apres-correction-2026-11-30.webp)

La cible est respectée dans ce dernier essai. Les dépassements des essais
précédents restent conservés. La préparation de l’index existant a pris
4,30 ms ; cela ne démontre pas que sa création expliquait les anciens
dépassements. Aucune garantie de latence sous toute charge n’est revendiquée.
