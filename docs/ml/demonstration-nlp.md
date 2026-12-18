# SCRUM-39 — Démonstration NLP dans le laboratoire

## Accès

Interface : http://localhost:48000/logs
Filtre Service exact : nlp-demo-service.

Le laboratoire contient sept documents de démonstration dans
loganalyzer-logs-2099.01.01.
La date du nom d'index est un repère technique.
Les dates réelles des événements se trouvent dans @timestamp.

## Parcours à présenter

1. Ouvrir une connexion autorisée :
   montrer la catégorie confirmée, l'utilisateur et l'IPv4 extraits.
2. Ouvrir une connexion refusée avec utilisateur :
   montrer l'échec et l'IPv6 extraite.
3. Ouvrir la notification :
   montrer le courriel, l'URL et l'abstention du système.
4. Ouvrir la connexion refusée sans utilisateur :
   montrer la contradiction avec event.outcome=success.
   Le résultat reste à vérifier.

Le courriel est le destinataire dans l'exemple de notification.
L'URL est l'adresse de service mentionnée dans le texte.
Son extraction ne démontre pas qu'elle est responsable d'un incident.

## Expliquer les deux contrôles

0,70 est la similarité minimale avec un exemple appris
de la catégorie proposée.

0,20 est l'écart minimal entre les deux résultats les mieux scorés
par le spécialiste du sujet.

Ces valeurs sont des réglages sélectionnés sur la validation.
Elles ne représentent pas des probabilités de justesse.
Une contradiction peut empêcher une confirmation même si ces
deux contrôles numériques sont satisfaits.

## Fonctionnement

Le programme d'enrichissement charge le modèle et analyse les documents.
Les résultats sont enregistrés dans loganalyzer.nlp.
Flask les lit et les affiche sans charger le modèle ML.

La colonne Message présente le texte original.
La section Analyse du message présente l'enrichissement enregistré.

Les confirmations explicites reposent sur les règles et/ou les
informations structurées, pas uniquement sur la proposition du modèle.

## Limites actuelles

L'enrichissement a été lancé manuellement dans le laboratoire.
Il n'est pas encore exécuté automatiquement après chaque import.
Le modèle et son environnement ne sont pas encore déployés en staging.
Le regroupement et la consultation des récurrences restent à compléter.

Le laboratoire ne possède pas de MongoDB pour l'historique :
l'avertissement d'historique n'indique pas un échec de la recherche NLP.

## Preuve technique

[Vérification de l'intégration](preuves/nlp/laboratory-integration.json)

## Commandes du laboratoire avec interface

Démarrer :

docker compose --env-file "$HOME/.config/loganalyzer/ml.env" -f compose.ml.yml -f compose.ml-webapp.yml up -d --wait --wait-timeout 300

Arrêter sans supprimer les volumes :

docker compose --env-file "$HOME/.config/loganalyzer/ml.env" -f compose.ml.yml -f compose.ml-webapp.yml stop

Interface : http://localhost:48000/logs

L'enrichissement NLP reste exécuté séparément.
Le déploiement en staging et en production reste à préparer.


## Enrichissement périodique vérifié

Le programme vérifie l'index de démonstration toutes les 30 secondes.
Un nouveau document ajouté pendant la surveillance a été analysé,
puis son enrichissement a été consulté dans l'interface.
Les documents inchangés et déjà à jour ne sont pas recalculés.

La surveillance reste limitée au laboratoire et doit être lancée
manuellement. Elle n'est pas encore raccordée aux imports réels.

[Preuve de vérification](preuves/nlp/automatic-enrichment.json)
