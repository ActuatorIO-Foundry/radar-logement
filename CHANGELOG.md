# Historique des versions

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
