# SCRUM-39 — Détection du volume de logs sur 5 minutes

## Analyse réalisée

Job : loganalyzer-volume-5m-v1.
Fonction : count.
Analyse séparée par service.name.
Chaque intervalle dure 5 minutes.

Le moteur ML intégré à Elasticsearch apprend le volume habituel.
Il recherche ensuite les hausses et les baisses inhabituelles.

## Données traitées

- Apprentissage : 112 969 événements sur 14 jours.
- Validation : 57 529 événements sur les 7 jours suivants.
- Total traité : 170 498 événements.
- Aucune date invalide ni événement hors ordre signalé.
- État mémoire du modèle : ok.

L'analyse continue à adapter son modèle pendant la validation.
Il ne s'agit pas d'une évaluation avec un modèle totalement figé.

## Premiers résultats au seuil 25

| Incident | Service | Score maximal | Résultats au seuil |
|---|---|---:|---:|
| Pic | task-service | 89,45 | 24 |
| Chute | project-service | 98,52 | 24 |

Chaque incident dure deux heures, soit 24 intervalles de 5 minutes.

Quatre résultats supplémentaires dépassent le seuil :
- task-service : 16 novembre à 12:00 et 12:05 UTC ;
- project-service : 17 novembre à 12:00 UTC ;
- report-service : 18 novembre à 02:45 UTC.

Les trois premiers suivent immédiatement les incidents.
Leur lien avec les effets de plusieurs intervalles doit être examiné.
Le quatrième est une fausse alerte potentielle.

## Interprétation des résultats

Actual indique le volume observé.
Typical indique le volume habituel estimé.
Leur comparaison aide à distinguer une hausse d'une baisse.

Le score exprime le caractère inhabituel, pas une probabilité de panne.
Le seuil filtre les résultats ; il ne modifie pas leurs scores.

Les tableaux Kibana peuvent regrouper plusieurs résultats.
Les scores des vues globales et des résultats détaillés peuvent différer.

## Captures

### Vue générale

![Chronologie des anomalies par service](preuves/volume-5m/Anomaly%20detection%20ML%20vue%20general.png)

### Détail du pic et de la chute

![Volumes observés, estimés et explications des deux incidents](preuves/volume-5m/volume-5m-details-pic-et-chute-2026-12-16.png)

## Limites et travaux restants

Les mesures concernent un corpus synthétique et une semaine de validation.
Le seuil final et l'évaluation sur un corpus de test restent à finaliser.
Les intervalles de 15 minutes et 1 heure restent à vérifier.
Cette analyse de volume ne valide pas les analyses de lenteur ou de messages.

L'essai du laboratoire expire le 15 janvier 2027 à 08:34:01 UTC.
L'utilisation ultérieure des fonctions ML concernées nécessite
une licence adaptée ou une prolongation accordée.
Une vidéo de démonstration reste à enregistrer.

## Filtre expérimental du volume courant

Objectif : signaler une anomalie actuellement observable dans le volume,
en distinguant les prolongements liés au contexte des intervalles précédents.

La règle candidate retient un résultat si :
- record_score est supérieur ou égal à 25 ;
- actual est inférieur à lower_confidence_bound
  ou supérieur à upper_confidence_bound.

Si les bornes sont indisponibles, le résultat est conservé.
Aucune borne n'était manquante dans la comparaison réalisée.

| Seuil | Méthode | Corrects | Manqués | Hors incident |
|---|---|---:|---:|---:|
| 25 | Score seul | 48 | 0 | 4 |
| 25 | Score et volume hors bornes | 48 | 0 | 1 |
| 50 | Score seul | 48 | 0 | 3 |
| 50 | Score et volume hors bornes | 48 | 0 | 1 |

L'unité de mesure est un intervalle de 5 minutes pour un service.
Les deux incidents représentent au total 48 intervalles attendus.

Le filtre écarte les trois signalements suivant le retour à la normale.
La fausse alerte restante concerne report-service :
6 logs observés pour une borne basse estimée d'environ 6,18.

La précision filtrée sur cette validation est de 48/49, soit environ 98 %.
Le rappel est de 48/48, soit 100 %.

Le seuil 25 avec filtre est retenu comme candidat pour la suite.
Ce résultat ne constitue pas une validation sur des données indépendantes :
la règle a été choisie après examen de cette semaine de validation.

Les résultats Elastic bruts sont conservés.
Le filtre n'est pas encore intégré aux notifications ni à l'application.
Il peut masquer des anomalies progressives visibles sur plusieurs intervalles.
Il doit être évalué sur un corpus de test séparé avant adoption définitive.

## Évaluation sur la semaine de test

Période : du 22 novembre 2026 inclus au 29 novembre exclu, en UTC.
Corpus : 56 753 événements, avec quatre incidents de volume.
La règle candidate a été fixée avant cette évaluation.

| Méthode au seuil 25 | Corrects | Manqués | Hors incident |
|---|---:|---:|---:|
| Score seul | 40 | 14 | 1 |
| Score et volume hors bornes | 40 | 14 | 0 |

Les quatre incidents ont été repérés par les deux méthodes.

| Incident | Intervalles signalés / attendus |
|---|---:|
| Pic de jour | 12 / 12 |
| Chute de jour | 16 / 18 |
| Pic de nuit | 8 / 12 |
| Chute de nuit | 4 / 12 |

Avec filtre : précision de 100 %, rappel par intervalle de 74,1 %.
Ces chiffres concernent uniquement ce corpus synthétique.
Ils ne garantissent pas les mêmes résultats sur d'autres données.

La règle filtrée est retenue pour la suite du prototype.
Elle n'est pas encore intégrée aux notifications de l'application.
Les résultats Kibana existants présentent les scores Elastic bruts.

Le modèle s'adapte pendant la lecture des données de test.
Les délais jusqu'au premier intervalle signalé restent à examiner.
La chute nocturne présente une couverture plus faible.

Les rapports détaillés sont conservés sous :
~/.local/state/loganalyzer/ml/reports/volume-5m-test-20261216T104922099561Z/

Toute nouvelle modification choisie à partir de ces résultats devra
être évaluée sur un nouveau test indépendant.
