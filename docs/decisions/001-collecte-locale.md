# ADR 001 · Conserver les étapes de collecte dans SQLite

Décision du 4 décembre 2026 pour la branche `Refactor`.

## Contexte

Une recherche couvre des catalogues communaux, des agences à plusieurs communes et de nouvelles pages découvertes pendant la lecture. Avec un plan uniquement en mémoire, une interruption de la machine fait perdre le détail des pages terminées. Le journal agrégé suffit à présenter une recherche passée, mais ne permet pas de reprendre chaque lecture.

## Décision

Le moteur planifie les pages dans `collection_tasks`, dans la base existante `radar.sqlite3`. Une tâche est identifiée par la recherche, la nature de la page et son URL. Un résultat normalisé confirme la fin de cette tâche. La progression se lit dans cette table. La prochaine recherche conserve son propre identifiant pour revérifier ce que publient les éditeurs.

L’historique d’un bien garde séparément les observations datées et leur provenance. Un reclassement après modification des préférences peut changer la note sans produire de fausse variation de prix. Les notes personnelles et les étapes de candidature restent dans leur base dédiée.

## Conséquences

L’installation native garde une seule dépendance d’exécution, Python. Les mêmes transactions SQLite sont utilisables sous Windows, Linux et macOS. Une tâche interrompue entre la réponse HTTP et l’écriture de son résultat peut nécessiter un second GET. Les lecteurs doivent donc pouvoir répéter une lecture et les écritures métier doivent rester idempotentes. À la clôture, les compteurs finaux sont enregistrés avec les résultats et le cache de tâches est purgé dans la même transaction. Supprimer une recherche supprime aussi ses tâches liées. Le journal d’observations reste attaché à la fiche tant qu’elle existe.

Un serveur de files externe introduirait un service et un second cycle de sauvegarde sur chaque poste. Le volume et le mode de déploiement actuels permettent de conserver le plan et ses résultats sur le même support que la recherche.
