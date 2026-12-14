# Ticket proposé après SCRUM-29 — Module I

## Objectif

Détecter et expliquer les anomalies des logs SaaS, puis prévenir l’équipe.
Référence : cahier des charges, pages 13 et 14.

## Critères à vérifier

- Vérifier licence, ressources et compatibilité avant activation. Les fichiers
  `docker-compose.yml` et `compose.ci.yml` désactivent Elasticsearch ML.
  Prévoir un essai isolé et vérifier le fonctionnement existant avec ML désactivé.
- Configurer les analyses de volume, motifs inhabituels et valeurs aberrantes.
  Documenter les intervalles de 5 min, 15 min et 1 h, les champs de
  partitionnement et les facteurs explicatifs.
- Afficher score et chronologie, puis ouvrir les logs de la période avec
  les causes possibles. Vérifier une notification sur seuil configurable.
- Regrouper les messages similaires, repérer les nouveaux modèles et
  extraire IP, courriels, utilisateurs et URL dans des champs distincts.
- Comparer historique et prévision des erreurs avec intervalle de confiance
  et tester une alerte préventive.
- Entraîner et évaluer la classification sur des logs historiques, appliquer
  les tags et décrire comment mettre à jour le modèle.
- Ajouter les tests à la CI et documenter les ressources consommées.
  Conserver une référence de performance avant activation pour SCRUM-31.
