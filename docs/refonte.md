# Audit et plan de la refonte 1.6

Point de départ du 4 décembre 2026, `v1.5.0` (`21a6e9c`). Le service HTTP Python, les profils SQLite, le référentiel national hors ligne et l’interface sans compilation constituent une base utilisable sur un poste personnel. Le dépôt possède déjà des tests de lecture des loyers, de protections réseau, de migration et de couverture, des lanceurs natifs et une licence MIT.

## Où se perdait la couverture ?

Deux journaux locaux antérieurs à la livraison 1.5.0 permettent de reproduire le diagnostic. Les nombres de catalogues ci-dessous concernent les recherches municipales. Les fiches ont leur propre unité de comptage.

| Recherche | Communes | Catalogues prévus | Tentés | Lus | Non tentés | Fiches vérifiées |
|---|---:|---:|---:|---:|---:|---:|
| 3 décembre | 31 | 197 | 189 | 186 | 8 | 56 |
| 4 décembre | 31 | 197 | 125 | 121 | 72 | 69 |

Chaque commune de la seconde recherche avait au moins un catalogue tenté. Le diagnostic signalait un délai pour 25 communes. Une commune affichée comme « parcourue » pouvait donc encore avoir plusieurs catalogues en attente. Les anciens journaux donnent des totaux mais ne permettent pas d’attribuer rétroactivement chaque tâche manquante à une cause précise.

La 1.5.0 a déjà retiré les plafonds de pages et de fiches. À cette version, une interruption marque la recherche comme interrompue, la reprise perd le travail de découverte en mémoire et l’écriture d’une fiche remplace son état précédent. Ajouter des éditeurs avant de résoudre ces trois points rendrait le diagnostic plus difficile.

## Ordre de réalisation et critères de vérification

| Priorité | Changement | Vérification |
|---|---|---|
| 1 · Fiabilité | Enregistrer les tâches et leur résultat dans SQLite. Réutiliser les pages terminées lors d’une reprise. | Interrompre la lecture d’un catalogue paginé. Reprendre le même identifiant et retrouver chaque URL attendue sans relire les pages terminées. |
| 2 · Couverture | Séparer l’identité des éditeurs, la sélection des catalogues et le transport. Distinguer une liste explicitement vide, une page illisible, un refus d’accès et du travail en attente. | Un jeu de pages synthétiques exerce chaque issue, les communes homonymes et les liens répétés. Le journal explique les écarts. |
| 3 · Analyse | Préserver les observations et les sources lors du rapprochement des annonces. Calculer le coût et expliquer le classement à partir du profil. | Rejouer une baisse de prix, un retrait et une panne réseau. Vérifier les calculs avec un loyer HC, un loyer CC et des charges inconnues. |
| 4 · Parcours | Relier la configuration géographique, le suivi des lectures et la préparation des visites. Donner un premier écran utilisable avec un profil vide. | Tester une première utilisation, la navigation au clavier et l’ajout manuel jusqu’au suivi d’un bien. |
| 5 · Livraison | Vérifier les profils existants, les données privées et les lanceurs. Préparer une version testable à partir d’un clone propre. | Exécuter les tests Python, le scénario navigateur et la matrice Windows/macOS/Linux. Vérifier la version par la CLI et `/health`. |

Les chiffres historiques servent de point de comparaison. Seule une nouvelle recherche sur les mêmes communes et avec les mêmes sources permettrait de comparer la couverture en conditions réelles. Des catalogues changent et les droits d’accès évoluent entre deux exécutions.

## Résultat d’intégration de la version 1.6

Une recherche exécutée sur une copie de la base historique, avec les mêmes 31 communes, a traité **197 catalogues municipaux sur 197 prévus**. Le journal de tâches, qui inclut également les catalogues partagés, donne la répartition suivante.

| Tâches | Prévues | Accès restreint | Échec DNS | Lues | Restantes |
|---|---:|---:|---:|---:|---:|
| Pages de catalogue | 228 | 201 | 27 | 0 | 0 |
| Fiches déjà connues | 118 | 103 | 15 | 0 | 0 |

Le DNS était indisponible pour neuf domaines. Cette exécution valide que chaque tâche planifiée a reçu une issue, même sans connexion aux éditeurs. Elle n’a établi aucun catalogue vide et n’a permis de confirmer la disponibilité d’aucun logement. Les fiches historiques sont restées dans la copie.
