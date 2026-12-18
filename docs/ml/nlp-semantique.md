# SCRUM-39 — Validation de la référence sémantique

Modèle multilingue préentraîné, exécuté localement sur CPU.
Ses poids ne sont pas réentraînés.
Les formulations normalisées d'apprentissage servent de référence.

Références : 12.
Seuil sélectionné sur validation : 0.4.

Un message est potentiellement nouveau si sa similarité
avec toutes les références est inférieure au seuil.
La similarité n'est pas une probabilité.

Cette validation ne mesure pas la reconnaissance des reformulations inédites de types connus.
Un nouveau test indépendant reste nécessaire.
Le test TF-IDF déjà examiné reste un résultat exploratoire
pour les améliorations décidées après son examen.

Cette analyse ne valide pas encore le regroupement fonctionnel
ni la classification automatique des logs.

[Métriques de validation](preuves/nlp/semantic-validation.json)
