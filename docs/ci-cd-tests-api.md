# SCRUM-29 — deuxième lot : recherche, export, historique et KPI

## Périmètre

Ce lot ajoute quatre fichiers de tests unitaires et cette note, sans modifier le
code de production, les dépendances ou les configurations du premier lot.
Les routes Flask sont enregistrées depuis les modules réels. Les clients des bases
sont simulés ; les requêtes émises et les résultats HTTP sont vérifiés.
Il ne s'agit pas encore de tests d'intégration entre services réels.

- Recherche et détail : filtres, fuseaux, pagination, tri stable, caractères
  littéraux de recherche générale, réponse vide, indisponibilité et ambiguïté.
- Export : lecture du CSV obtenu, BOM UTF-8, séparateur, guillemets, accents,
  retours à la ligne, protection des formules, colonnes et limites lignes/octets.
- Historique : critères enregistrés, pagination non enregistrée une seconde fois,
  tri, pagination de consultation, filtres invalides et panne MongoDB.
- KPI : moyenne HTTP en millisecondes, proportion de réponses 5xx, utilisateurs
  distincts, durées SQL, bornes temporelles, journée de Tunis et pagination des
  agrégations. La route des statistiques vérifie aussi le compteur des imports.

Les réponses Elasticsearch de référence sont définies dans les tests. Elles
permettent de tester les calculs Python et les requêtes produites, sans démontrer
à elles seules que les mappings et agrégations fonctionnent sur un vrai serveur.
La protection réseau du premier lot reste active. Aucun log réel n'est créé.

## Exécution

Depuis la racine du dépôt, après installation des deux lots :

```bash
.venv-ci/bin/python -m pytest -q
.venv-ci/bin/python -m pytest -q --cov \
  --cov-report=term-missing --cov-report=html --cov-report=xml
```

La deuxième commande génère `reports/coverage-html/index.html` et
`reports/coverage.xml`. Tant que la couverture globale reste inférieure à 71 %,
son code de sortie vaut 1 même si tous les tests passent.

## Mesure de préparation

Sur les sources fournies, Python 3.12.16 : **221 tests réussis**, dont 86 ajoutés
par ce lot. Couverture globale lignes et branches : **37,64 %** (premier lot :
17,63 %). Le périmètre reste tous les modules Python de production des quatre
composants ; les modules encore non testés restent comptabilisés.

| Module ciblé | Couverture lignes et branches |
| --- | ---: |
| Recherche | 98,47 % |
| Détail des logs | 100,00 % |
| Export | 97,27 % |
| Historique | 98,57 % |
| Statistiques | 96,97 % |

Ces résultats sont ceux de préparation ; ils doivent être rejoués sur la machine
locale et avec Python 3.11 dans la future CI. Le contrôle Flake8 effectué ici
porte uniquement sur les erreurs critiques de syntaxe et noms indéfinis
(`E9,F63,F7,F82`), pas sur toute la politique de style à venir.

SCRUM-29 reste en cours : tests des autres composants, seuil global, lint complet,
GitHub Actions, intégration réelle, analyse qualité, registre d'images,
staging et rollback restent à réaliser.
