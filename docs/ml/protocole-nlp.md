# SCRUM-39 — Protocole d'analyse des messages

## Objectif

Analyser les messages des logs :
- regrouper les messages similaires ;
- identifier les messages récurrents ;
- repérer les nouveaux types de messages ;
- extraire IP, courriels, utilisateurs et URL ;
- préparer la classification automatique.

## Corpus dédié

Utiliser uniquement des données synthétiques.
Conserver le format d'événement accepté par LogAnalyzer.

Les messages comporteront :
- plusieurs catégories fonctionnelles ;
- plusieurs formulations par catégorie ;
- des identifiants et valeurs variables ;
- des messages sans entité ;
- des messages contenant plusieurs entités.

Les exemples attendus et les catégories de référence seront
conservés séparément des événements.

## Séparation des données

L'apprentissage sert à construire les représentations et modèles.
La validation sert à choisir les paramètres.
Le test final sert à mesurer les résultats sans nouveau réglage.

Des valeurs d'entités seront réservées à chaque ensemble.
Des formulations supplémentaires seront réservées au test.

Pour la nouveauté :
- certains types de messages seront présents à l'apprentissage ;
- d'autres apparaîtront uniquement à la validation ;
- d'autres types encore seront réservés au test final.

Un nouvel identifiant utilisateur ne devra pas suffire à considérer
un message comme un nouveau type.

## Mesures prévues

Extraction : entités correctement extraites, manquées ou ajoutées à tort.
Regroupement : cohérence des groupes et séparation des types de messages.
Nouveauté : nouveaux types détectés et fausses alertes.
Classification : précision, rappel et matrice de confusion.

Les résultats devront distinguer les exemples synthétiques simples
des formulations nouvelles ou ambiguës.

## Intégration prévue

Conserver le message original.
Indexer les entités extraites dans des champs distincts.
Conserver la version du traitement ou du modèle utilisé.
Étendre explicitement le mapping avant d'ajouter de nouveaux champs.

La conformité au format des logs ne suffit pas à valider
la qualité de l'analyse textuelle.
