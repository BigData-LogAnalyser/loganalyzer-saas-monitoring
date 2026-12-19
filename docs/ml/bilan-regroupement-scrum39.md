# SCRUM-39 — Regroupement des messages

## Fonction disponible

Regrouper les messages de même formulation en masquant certaines valeurs
variables : utilisateurs, adresses IP, courriels et URL.
Conserver les différences de service, contexte et résultat.

## Rapprochement sémantique expérimental

La proximité entre deux phrases ne suffit pas à confirmer leur équivalence.
Le contrôle refuse les contextes différents et demande une vérification
en présence d’ambiguïtés.

Pour proposer deux formulations différentes, il exige notamment :
- une proximité suffisante ;
- une même action explicitement enregistrée ;
- une catégorie confirmée commune ;
- aucune contradiction détectée.

Aucune fusion automatique des groupes n’est effectuée.
Ce composant expérimental n’est pas encore raccordé au traitement des logs.

## Résultats de développement conservés

- Premier corpus au seuil 0,70 : 1 bonne proposition, 0 mauvaise,
  4 équivalences non proposées.
- Comparaison des seuils sur ce corpus : 0,25 retenu comme candidat à examiner.
- Deuxième corpus au seuil 0,25 : 1 bonne proposition, 1 mauvaise,
  5 équivalences non proposées.
- Le mauvais rapprochement concernait deux connexions autorisées
  pour des actions différentes.
- Contrôle renforcé ensuite : 22 tests réussis avec les tests de récurrence.

Ces tests de règles ne prouvent pas une bonne qualité générale
du regroupement sémantique. Le candidat n’est pas validé pour la production.

## Messages inconnus

Un message rejeté par le classificateur ne constitue pas automatiquement
un nouveau type de log. Il reste un candidat à examiner.
