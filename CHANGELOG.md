# Historique des versions

## À paraître

- Dans les réglages, **Garder uniquement** remplace tous les points de départ et leurs rayons par une seule commune. Le profil confirmé s’affiche dès l’enregistrement, y compris si le tableau de bord met plus de temps à se recharger.

## 1.7.1 · 4 décembre 2026

- La commande d’installation du README suit la branche stable `main`. Les archives et les tags permettent d’installer une version précise.
- Le parcours de test Chromium utilise Ubuntu 24.04, compatible avec la version de Playwright du projet. Les tests Windows ferment la base de migration et laissent la recherche de grande taille se terminer avant le nettoyage.

## 1.7.0 · 4 décembre 2026

- Dans le Var, la recherche inclut de nouveaux catalogues communaux, les secteurs est et ouest de Toulon et quatre portefeuilles d’agences qui publient aussi leurs locations sur FNAIM Var. Les fiches et le comparatif indiquent l’agence quand l’éditeur la précise.
- Le lecteur HTTPS accorde des délais distincts à la connexion et à la lecture. Il réessaie une fois après leur expiration en respectant les règles et les temporisations de l’éditeur. Le journal précise à quelle étape la dernière tentative a expiré.

## 1.6.0 · 4 décembre 2026

- La recherche conserve ses tâches de catalogue, de pagination et de fiche dans SQLite. Après un redémarrage, le moteur reprend la recherche ouverte avec le même identifiant et réutilise ses lectures terminées. Le journal détaille le travail restant et les issues de lecture par commune et par source.
- Une veille périodique facultative se règle par `RADAR_INTERVAL_HOURS` (1 à 168 heures). Le serveur utilise le profil enregistré et tient compte des recherches manuelles.
- Chaque domaine dispose d’une politique d’accès. Les catalogues restreints restent consultables manuellement. Un adaptateur facultatif prend en charge les campagnes publiques des Crous pour la recherche étudiante personnelle.
- Les fiches conservent leurs observations. Une nouvelle source, un retrait confirmé ou une baisse de loyer comparable apparaît dans l’historique. Une panne de lecture laisse la disponibilité à confirmer.
- Le profil accepte les pondérations de score, les équipements obligatoires, un temps de trajet maximal et l’état du bien. Le détail du coût mensuel tient compte du loyer, des charges, du parking nécessaire, de l’aide estimée et des déplacements. Les montants manquants apparaissent dans le détail.
- La carte locale permet d’inspecter les communes d’un rayon et les biens associés. L’ajout manuel accepte une photo autorisée. Une liste de préparation de visite est disponible sur la fiche. Un modèle Ollama installé localement peut en prioriser les questions à la demande.
- Les contrôles HTTP renforcent la validation des origines et du JSON. Le guide de contribution décrit les fixtures et les conditions d’ajout d’un éditeur. La CI ajoute un parcours Chromium à la matrice Python macOS, Windows et Linux.

## 1.5.0 · 4 décembre 2026

- Chaque lancement parcourt tous les catalogues configurés pour le profil, leur pagination reconnue et toutes les fiches repérées dans le périmètre. Les anciennes limites par secteur et par catalogue ont été supprimées. Les annonces déjà connues, y compris celles précédemment signalées retirées, sont recontrôlées.
- Une adresse partagée par plusieurs secteurs est contrôlée une fois pendant la recherche. Le journal affiche la progression et conserve les liens dont la vérification manuelle reste utile.
- Les refus robots.txt précisent le chemin, la règle appliquée et la présence éventuelle d’une redirection. Les instructions de temporisation des éditeurs sont respectées.

## 1.4.1 · 4 décembre 2026

- Le journal affiche les sites en erreur et le motif de chaque échec, pour la recherche entière et pour chaque commune quand l'attribution est établie. Les anciens journaux affichent les seules erreurs encore documentées.
- Le nombre de fiches bloquées inclut les refus rencontrés pendant la découverte. Les liens restés sans inspection sont décomptés séparément des résultats explicitement vides.
- Le logo Radar Logement apparaît dans l’onglet du navigateur et dans le champ de recherche des annonces.

## 1.4.0 · 3 décembre 2026

- Toute la sélection géographique est programmée à chaque recherche. Le journal permet de voir, commune par commune, quels catalogues ont été tentés ou lus et combien de logements ont été vérifiés.
- Cinq secteurs du Var peuvent être prévisualisés et ajustés. Dans un rayon, chaque commune peut être exclue ou réintégrée.
- Les adresses Century 21 des communes composées ont été corrigées. Les erreurs 410 sur un catalogue et le retrait d’une annonce individuelle sont suivis séparément. Radar détaille les zéros explicites, les doublons, les fiches hors zone et les pages sans lien identifiable.
- Huit éditeurs ont été ajoutés dans le Var. Les catalogues d’AID et de Fidès et les recherches communales de LeSiteImmo complètent le parcours.
- Les fiches déjà lues sont toutes prises en compte lors du classement. Le contrôle des loyers, du nombre de chambres et des dimensions du garage tient compte des critères réellement sélectionnés.

## 1.3.0 · 3 décembre 2026

- Dans la veille ou le journal, « Effacer la recherche » permet de repartir avec un historique vide. Les réglages, les annonces ajoutées à la main et les logements avec un suivi personnel sont conservés.
- La veille propose des raccourcis vers Leboncoin et SeLoger pour consulter les locations et enregistrer ensuite une fiche à la main.

## 1.2.0 · 3 décembre 2026

- Choix de la durée du bail et d’une date limite d’emménagement facultative. Les annonces, la comparaison et l’export indiquent la durée documentée. Les profils existants et les fiches enregistrées sont reclassés à la mise à jour.
- Recherche étendue autour d’Hyères, de La Crau et de la vallée du Gapeau avec Victoria Immobilier, l’Agence des Îles d’Hyères, SUD PROD IMMO et les catalogues locaux de LeSiteImmo.
- Sur Mac, le lanceur peut rouvrir le projet avec la version installée lorsqu’une ancienne version de ce même projet occupe le port.

## 1.1.1 · 1er décembre 2026

- L’interface démarre même si la résolution inverse du nom de la machine est indisponible. Sur macOS, le lanceur vérifie si un processus écoute sur un port local silencieux et attend la libération du port et du verrou de données avant de reprendre une prévisualisation.

## 1.1.0 · 1er décembre 2026

- Sélecteur de communes hors ligne avec codes postaux, départements et sélection multiple. Chaque commune de départ peut recevoir son propre rayon de 0 à 50 km. Les secteurs qui se recouvrent sont dédupliqués.
- Recherche d’appartements et de maisons par nombre de pièces et de chambres, avec préférences pour un jardin privatif ou un local à vélos. Les nouvelles installations acceptent les studios et le rez-de-chaussée.
- Collecte compatible avec un proxy HTTP configuré pour HTTPS, diagnostic des échecs DNS et reprise du profil depuis le Terminal sur Mac.

## 1.0.0 · 1er décembre 2026

Première version autonome de Radar Logement.

- Profil locatif configurable par commune, budget, surface, chambres, DPE, stationnement et équipements.
- Dimensions minimales du garage et du passage de porte, avec mesures à confirmer et préférence pour un logement loué vide.
- Recherche à la demande et suivi de chaque source, avec une distinction entre refus de lecture, échec réseau et retrait confirmé.
- Ajout manuel, explication des correspondances et comparaison de logements.
- Suivi privé des contacts, visites et candidatures.
- Interface locale, API de supervision compatible Scope, lanceurs natifs et déploiement Docker.
