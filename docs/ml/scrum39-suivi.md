# SCRUM-39 — Suivi du module ML

## Objectif

Ajouter la détection d'anomalies, l'analyse des messages,
la prévision des erreurs et la classification automatique des logs.

Référence : module I du cahier des charges, pages 13 et 14.

## État initial observé

- Branche de travail : SCRUM-39-ml.
- Aucun module ML applicatif identifié dans les fichiers suivis.
- Elasticsearch : licence Basic active.
- Elasticsearch ML désactivé : xpack.ml.enabled=false.
- Elasticsearch limité à 2 Gio, avec un tas Java de 1 Gio.
- Environ 10 Gio de RAM disponibles sur le poste lors du contrôle.
- Aucun swap utilisé lors du contrôle.

## Organisation retenue

Les premiers essais seront réalisés dans un environnement Docker
isolé, avec un nom de projet, des volumes et des ports distincts.

Les configurations ML, les scripts de préparation et les résultats
de validation seront conservés et documentés.

Le choix de licence reste à finaliser avant les essais Elasticsearch ML.
Aucune période d'essai n'a été activée pendant ce cadrage.

## Étapes de réalisation

1. Finaliser l'architecture, la licence et les ressources.
2. Préparer l'environnement ML isolé.
3. Générer un corpus reproductible avec anomalies connues.
4. Configurer et évaluer la détection d'anomalies.
5. Afficher les résultats et accéder aux logs concernés.
6. Tester les alertes sur seuil configurable.
7. Regrouper les messages et extraire les entités.
8. Prévoir les erreurs et mesurer la qualité des prévisions.
9. Entraîner et évaluer la classification automatique.
10. Intégrer les tests, mesurer les ressources et documenter.

## Règles de validation

Chaque étape doit préciser :
- le comportement attendu ;
- les commandes ou scripts utilisés ;
- les résultats observés ;
- les limites et les preuves disponibles.

Les données d'évaluation doivent être séparées des données
utilisées pour entraîner ou régler les modèles.

## Bilan de validation du 19 décembre 2026

### Vérifications réussies

- Lint Python incluant ml : aucune erreur.
- Tests Python hors intégration et e2e : 533 réussis.
- Tests JavaScript : 20 réussis.
- Intégration Docker : 7 tests réussis et 12 scénarios
  d'ingestion réussis ; nettoyage confirmé.
- API NLP : 15 tests sur les paramètres, les états,
  les demandes répétées et les erreurs.
- Worker NLP : 9 tests sur la reprise d'une demande running,
  les erreurs, les conflits et la protection des sources.
- MongoDB : connexion et contrôles rapides ; attente non reproduite.
- Import automatique pilote : 3 logs importés et analysés,
  avec vérification des empreintes sources.
- Prévision : modèle ridge et graphique réalisés au laboratoire ;
  réduction de MAE de 23,04 % sur une journée synthétique de test.

### Limites et travaux restants

- Les tests locaux ne constituent pas une exécution GitHub Actions.
- Les tests du worker utilisent des services simulés ;
  un arrêt réel du processus reste à vérifier.
- Automatisation limitée au service pilote ml-import-service.
- Les analyses historiques conservent leur identifiant de politique.
- Dashboard des anomalies et notifications à compléter ou vérifier.
- Alertes préventives de tendance à réaliser.
- Détection de nouveauté et amélioration continue à compléter.
- Déploiement staging et production du module ML à terminer.
- Matrice exigences / critères / preuves et captures à consolider.

Les sections précédentes décrivent le cadrage initial.

## Pilote du worker NLP dans Docker — 19 décembre 2026

- Worker démarré dans le laboratoire, modèle actif chargé.
- Import pilote : ad6cb862-466d-49a2-b2cd-8808a1907b65.
- Deux logs indexés, aucun rejet.
- Analyse automatique des deux messages après import.
- Catégories confirmées par indices explicites :
  authentification réussie et échec d’authentification.
- Utilisateurs et adresses IP extraits.
- Groupes distincts pour connexion autorisée et refusée.
- Après redémarrage : programme prêt, aucune nouvelle analyse
  des deux logs observée pendant le contrôle.
- Mémoire observée avant le pilote : environ 656 Mio sur 2 Gio.

Portée : pilote sur deux messages du service ml-import-service.
Ce contrôle ne valide pas encore le déploiement en production.


## Pilote NLP validé en staging — 19 décembre 2026
- Import de deux messages synthétiques depuis l’interface staging.
- Deux analyses automatiques terminées dans une file propre au staging.
- Catégories, utilisateurs, adresses IP et groupes vérifiés.
- Après redémarrage : analyses et dates d’analyse inchangées.
- Modèle actif conservé, aucun nouvel apprentissage.
- Périmètre : service nlp-staging-pilot uniquement.
- Mapping installé sur le staging avec sauvegarde préalable.
- Déploiement complet des interfaces SCRUM-39 et production encore à finaliser.

Preuve : preuves/nlp/staging-import-d01114e0-7b0a-44df-ae10-505e7168b7fa.json


## État consolidé après le pilote staging

Cette section actualise les anciens bilans sans effacer leur historique.

### Vérifié

- Dernière exécution globale locale : 615 tests Python réussis,
  7 tests désélectionnés et 28 tests frontend réussis.
- Worker NLP conteneurisé et pilote validé dans le laboratoire.
- Pilote staging : deux logs importés et analysés automatiquement.
- Catégories, utilisateurs, IP et groupes vérifiés.
- Analyses inchangées après redémarrage du worker staging.
- Mapping NLP versionné ; commande d’installation staging réexécutable.
- Vérifications humaines enregistrées au laboratoire, avec 12 tests dédiés.
- Candidat entraîné séparément avec une correction humaine :
  aucun gain global sur la validation, modèle actif conservé.
- Regroupement sémantique expérimental documenté :
  aucune fusion automatique activée.

### Limites actuelles

- Automatisation staging limitée au service nlp-staging-pilot.
- Vérification humaine encore limitée au laboratoire.
- Interfaces complètes SCRUM-39 non encore déployées en staging.
- Prévisions affichées issues d’une démonstration synthétique ;
  utilisation réelle et notifications préventives non validées.
- Image NLP construite localement, non intégrée à la publication GHCR.
- Modèles chargés depuis des fichiers locaux montés en lecture seule.
- Exécution GitHub Actions de cette révision non encore confirmée.
- Licence Elasticsearch ML à prévoir après la période d’essai.
- Production non déployée pour ce module.

Les expériences ne doivent pas être présentées comme des fonctions
validées sur des données réelles.

## Généralisation des demandes NLP et déploiement du worker

- Analyse à la demande ouverte aux logs des index datés, sans restriction
  de service ou d’ancienneté, dans les environnements activés.
- Bouton proposé lorsqu’un message n’a pas encore d’analyse.
- File de demandes propre au staging ; contrôle du cluster conservé.
- Préparation des champs NLP des anciens index, sans réécriture des logs.
- Comparaison des mappings compatible avec les types objet implicites.
- Mise à jour du worker raccordée au déploiement automatique staging.
- Restauration de sa configuration précédente et contrôle de disponibilité
  si le démarrage ou la préparation des mappings échoue.
- Validation locale : 689 tests Python, 63 tests frontend,
  couverture Python 77,81 %.
- Contrôles de séparation staging/production réussis.

La généralisation reste à vérifier sur le staging après fusion et déploiement.
L’analyse automatique de tout l’historique n’est pas activée.

## Analyse automatique des nouveaux imports — tous services

- Découverte des nouveaux logs selon event.ingested, leur date
  d’arrivée dans Elasticsearch, et non la date de l’événement.
- Date de première activation conservée après redémarrage.
- Tous les services concernés dans le staging.
- Maximum de 100 nouvelles demandes par passage.
- Les logs déjà analysés sont exclus de la découverte.
- Les demandes existantes ne sont pas recréées automatiquement.
- L’historique antérieur à l’activation reste accessible par
  analyse ponctuelle ; son traitement massif n’est pas déclenché.
- Validation ciblée locale : 29 tests réussis.
- Import réel de plusieurs services à vérifier après déploiement.

La liste des catégories de vérification humaine reste complète.
Les choix humains sont séparés des prédictions et ne déclenchent
pas automatiquement un apprentissage.
