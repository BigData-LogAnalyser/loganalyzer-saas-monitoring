# Déploiement NLP en production

## Fonctionnement

La promotion reste manuelle avec `ci/production.sh`.
Elle utilise la révision enregistrée et saine du staging.

Le déploiement vérifie les quatre composants applicatifs du staging,
les images, les fichiers du modèle et la mémoire disponible.
Le seuil actuel est de 12 GiB disponibles.

Le mapping NLP est préparé avant le démarrage du worker de production.
Les nouveaux imports sont analysés depuis une date d’activation persistée.
Les anciens imports ne sont pas automatiquement repris.

## Séparation des environnements

- Cluster : `loganalyzer-production`.
- File : `loganalyzer-production-nlp-requests-v1`.
- Réseau : `loganalyzer-production_loganalyzer_net`.
- Modèles : `~/.local/state/loganalyzer/production/nlp-assets/balanced-v1`.
- État : `~/.local/state/loganalyzer/production/nlp-runtime`.
- Les modèles sont montés en lecture seule.
- La correction humaine reste désactivée en production.
- Le programme de lots historiques reste réservé au staging.

Le worker dispose de 2 GiB de mémoire et de 2 CPU.
La copie des modèles doit être préparée et vérifiée avant la promotion.
Sa distribution sur une autre machine n’est pas automatisée.

## Échec et restauration

Le worker conserve ses journaux d’échec.
Lors d’une mise à jour échouée, sa configuration précédente est restaurée
et son démarrage est vérifié.
Lors d’un premier démarrage échoué, le nouveau worker est retiré.

Si la promotion globale échoue, le programme tente de redéployer
la version précédente de production.
Une ancienne version sans intégration NLP ne conserve pas le nouveau worker.

Après une restauration réussie, la promotion reste signalée en échec :
la nouvelle version n’a pas été validée.
Si la restauration échoue, les marqueurs `pending` et `rollback-failed`
sont conservés et une intervention est nécessaire.

Les analyses déjà écrites, les demandes et les ajouts au mapping
ne sont pas annulés par le retour arrière des services.
Il ne s’agit pas d’une restauration des données.

## Validation avant promotion réelle

Les tests simulent Docker et les services pour vérifier :
premier démarrage, mise à jour, erreurs de mapping ou de démarrage,
restauration, restauration échouée et mémoire insuffisante.

Ces simulations ne remplacent pas la vérification en environnement réel.
Après fusion, attendre la validation CI, la publication des images
et le déploiement sain de la même révision en staging.
Effectuer ensuite les précontrôles avant toute promotion de production.
