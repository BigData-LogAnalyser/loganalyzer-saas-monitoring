# SCRUM-39 — Protocole du corpus ML

## Objectif

Créer des logs synthétiques reproductibles pour développer
et évaluer les fonctions ML de LogAnalyzer.

## Comportement normal

Le corpus comportera plusieurs services et plusieurs jours d'activité.
Le volume variera selon l'heure, avec une variation aléatoire contrôlée.
Les durées et les erreurs auront également un comportement de référence.

## Incidents à injecter

- Pic de volume.
- Chute de volume.
- Hausse des erreurs HTTP 5xx.
- Hausse des durées HTTP.
- Requêtes SQL anormalement lentes.
- Apparition de nouveaux types de messages.

Chaque incident aura une période, un service et une intensité connus.

## Séparation des données

Les périodes d'apprentissage et d'évaluation seront distinctes.
Les incidents utilisés pour l'évaluation ne serviront pas
à régler les paramètres des modèles.

La vérité de référence sera conservée dans un fichier séparé.
Les étiquettes d'incidents ne seront pas fournies aux détecteurs.

## Reproductibilité

Le générateur utilisera une graine aléatoire fixe et des dates explicites.
Le manifeste indiquera les paramètres, les volumes, les périodes,
la version du générateur et les empreintes des fichiers produits.

Les données générées seront conservées hors du dépôt.
Le code du générateur et les petits exemples seront versionnés.

## Validation

Vérifier le format des événements avant leur indexation.
Comparer les incidents détectés aux incidents injectés.
Mesurer les fausses alertes, les incidents manqués et le délai de détection.

Les résultats sur données synthétiques ne garantissent pas
les mêmes performances sur des données réelles.
