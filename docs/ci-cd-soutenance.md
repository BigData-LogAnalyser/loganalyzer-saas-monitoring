# CI/CD — Repères pour la soutenance et la maintenance

État de référence : 15 décembre 2026.

[Bilan des validations et limites](validation-ci/bilan-scrum29-2026-12-15.md).

## Expliquer le parcours d'un changement

1. Le développeur pousse son code dans une branche.
2. GitHub Actions lance lint, tests et mesure de couverture.
3. L'intégration Docker vérifie les échanges avec les services réels.
4. SonarQube Cloud analyse la qualité et attend le quality gate.
5. Les trois images applicatives sont construites et contrôlées.
6. Validation CI exige la réussite des contrôles obligatoires.
7. La protection de main bloque une fusion non conforme.
8. Après fusion et validation de main, les images sont publiées dans GHCR.
9. Le timer Ubuntu déploie automatiquement la révision validée en staging.
10. La production locale est promue manuellement depuis le staging sain.

La publication GHCR et le déploiement Ubuntu sont deux opérations
distinctes. Le badge CI ne prouve pas à lui seul le succès du déploiement.

## Pourquoi plusieurs niveaux de vérification ?

Les tests unitaires isolent la logique avec des dépendances simulées.
L'intégration vérifie les échanges avec les vrais services.
Les contrôles de santé vérifient la disponibilité technique.
Les tests fonctionnels vérifient le parcours et les résultats affichés.

Un service healthy ne garantit pas que ses KPI sont corrects :
nous avons comparé les valeurs à un corpus de référence connu.

## Couverture et qualité

Le seuil Python est fixé à 71 % pour dépasser 70 %.
La mesure inclut les branches et conserve les modules peu couverts.

Le badge Sonar, la couverture Python et la couverture du nouveau code
peuvent avoir des valeurs différentes : leurs périmètres et leurs
méthodes de calcul ne sont pas identiques.

Un workflow rouge ne bloque pas automatiquement toutes les fusions.
La règle GitHub rend Validation CI obligatoire.
La PR 29 a démontré le refus de fusion après un échec volontaire des tests.

## Images et environnements

Les trois images applicatives sont webapp, tracker et live-worker.
La production réutilise les images validées en staging sans recompilation.
Le SHA permet de relier code, configuration et images à une révision.

Staging, production et charge ont des réseaux, volumes et bases séparés.
Ils partagent néanmoins le CPU et la RAM du même PC.
La promotion ne copie pas les données du staging.

## Incidents et enseignements

### Permissions Logstash

Khalil utilise l'UID Linux 1001 ; Logstash utilise l'UID 1000.
Les fichiers copiés avec umask 077 étaient réservés à leur propriétaire.

La correction ajuste uniquement les configurations nécessaires :
dossiers Logstash en 755 et fichiers en 644.
Elle conserve la protection des autres fichiers de production.

### Initialisation Elasticsearch

Le template et le pipeline doivent être installés avant les imports.
Pendant la préparation de charge, leur absence a produit des champs
text au lieu de keyword pour certains identifiants.

Une sauvegarde et une réindexation ont corrigé le corpus.
Cela rappelle qu'un conteneur démarré ne suffit pas :
sa configuration métier doit également être installée.

### Transport HTTP pendant la charge

Une erreur de transport local a été observée.
Les campagnes retenues utilisent Connection: close.
La cause exacte n'a pas été démontrée ; documenter ce contournement.
Une requête localhost ne passe pas par le Wi-Fi.

La reprise HTTP du tracker a été préparée dans la branche de charge.
Elle ne fait pas partie de la révision de production validée dans le bilan.

### Validation du fichier de référence

Les couples action/feature sont contrôlés.
Le premier corpus proposait un couple interdit.
Le fichier a été corrigé vers task-created/tasks sans changer l'application.

### Dates et filtres

Les champs de période du dashboard sont en UTC.
Dans un sélecteur AM/PM, midi correspond à 12:00 PM.
Après modification, cliquer Actualiser et lire la période appliquée.

## Limites du système démontré

Le rollback automatique concerne le staging pendant un déploiement.
Il ne restaure pas les données ni les migrations de schéma.
L'exercice Docker réduit ne démontre pas une restauration complète
des neuf services et des bases.

La production est une démonstration locale avec données synthétiques.
La correction HTTPS est prévue dans SCRUM-32.
Le blue-green est facultatif et non implémenté.
Une interruption temporaire pendant la recréation reste possible.

Le staging redémarre sauf arrêt volontaire.
La production reste volontairement arrêtée après redémarrage du PC.

Un code 137 indique un arrêt forcé, sans prouver à lui seul un manque
de mémoire. L'inspection partagée du tracker indiquait OOMKilled=false.

Les essais Locust réalisés ne déterminent pas la capacité maximale.
Le stress, l'ingestion chronométrée et le rapport final restent dans SCRUM-31.

## Commandes d'exploitation

Depuis la racine du dépôt :

```bash
bash ci/production.sh status
bash ci/production.sh check
curl -fsS http://localhost:18000/health
curl -fsS http://localhost:28000/health
cat ~/.local/state/loganalyzer/cd/current
cat ~/.local/state/loganalyzer/production/current
systemctl --user status loganalyzer-staging.timer
journalctl --user -u loganalyzer-staging.service -n 100 --no-pager
free -h
```

Pour promouvoir une version, relever le SHA complet du staging sain
et utiliser ci/production.sh deploy avec ce SHA.

Pour arrêter la production en conservant ses volumes :

```bash
bash ci/production.sh stop
```

Ne pas supprimer les copies releases utilisées par les conteneurs.
Ne pas utiliser docker compose down -v pour simplement libérer la RAM :
cette option supprime les volumes.

Les fichiers current indiquent le dernier déploiement réussi.
Ils ne garantissent pas que les services sont encore sains.
Un fichier pending peut signaler un déploiement partiel.

## Préparer la démonstration

- Vérifier la disponibilité des services avant de présenter.
- Montrer les contrôles de la PR et le refus de fusion de la PR 29.
- Montrer les badges et expliquer leurs périmètres.
- Présenter les SHA du staging et de la production.
- Montrer l'import de référence, la recherche, le détail et l'historique.
- Expliquer les valeurs attendues des KPI et des six panneaux Kibana.
- Présenter la preuve du rollback avec ses limites.
- Distinguer les résultats acquis du travail restant dans SCRUM-31.

Ne jamais afficher les valeurs des secrets pendant la démonstration.
Les secrets restent hors du dépôt et hors des captures publiées.
