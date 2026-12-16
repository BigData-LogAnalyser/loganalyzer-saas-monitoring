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
