<img src="public/radar.svg" alt="" width="52" height="52">

# Radar Logement

Radar Logement rassemble les locations publiées par les agences de votre secteur, explique leur adéquation à votre profil et garde votre suivi de visite sur votre ordinateur. Il fonctionne sans compte, sans abonnement et sans clé d’IA. Vous pouvez aussi enregistrer à la main un logement trouvé sur un portail ou auprès d’un propriétaire.

## Démarrer en local

Installez **Python 3.10 ou plus récent**. La bibliothèque standard suffit. Depuis un terminal macOS ou Linux, ouvrez le dossier du projet et lancez le service.

```sh
git clone --branch main https://github.com/ActuatorIO-Foundry/radar-logement.git
cd radar-logement
python3 server.py --open
```

La commande installe la branche stable `main`. Pour installer une version précise, remplacez `main` par son tag. Vous pouvez aussi télécharger son archive, la décompresser et exécuter `python3 server.py --open` dans le dossier contenant `server.py`. [Versions publiées](https://github.com/ActuatorIO-Foundry/radar-logement/releases)

| Système | Autre mode de lancement |
|---|---|
| macOS | Double-cliquez sur `Radar.command` dans le Finder. |
| Windows | Double-cliquez sur `Lancer-Radar.cmd` ou utilisez `py -3 server.py --open`. |
| Linux sans bureau | Lancez `python3 server.py` et ouvrez l’adresse depuis un navigateur sur le même poste. |

Le script facultatif `scripts/Installer-Radar-Logement.command` place un clone macOS dans `~/radar-logement`. Si le projet est déjà installé ailleurs, ouvrez son `Radar.command` ou passez le dossier existant comme argument au script.

Par défaut, le service écoute sur [127.0.0.1:8766](http://127.0.0.1:8766/). Gardez le terminal ouvert pendant la recherche. `Ctrl+C` arrête le service. Pour choisir un autre port, ajoutez `--port 8790` à la commande.

## Faire sa première recherche

1. Dans **Réglages**, cherchez une commune par nom, code postal ou code INSEE. Vous pouvez ajouter plusieurs communes, combiner leurs rayons et exclure des voisines. Pour remplacer toute la sélection par une seule commune, choisissez son nom, cliquez sur **Garder uniquement** puis sur **Enregistrer ces réglages**. Le rayon se mesure entre les centres communaux. [Référentiel géographique](radar/data/README.md)
2. Enregistrez le budget, le type de logement et vos exigences. Le nombre de pièces principales et le nombre de chambres se règlent séparément. Pour un bureau fermé en plus d’une chambre, vérifiez l’agencement sur la fiche.
3. Depuis la **Veille**, lancez une recherche. Les lecteurs interrogent les catalogues configurés pour votre sélection. Pour une offre réservée à la consultation manuelle, ouvrez le site puis utilisez **Ajouter une annonce**. Une saisie personnelle garde sa provenance. Vous pouvez joindre une photo locale si vous détenez les droits ou l’autorisation. Le navigateur la réduit en JPEG, puis le service retire les métadonnées avant stockage.
4. Consultez le **Journal** pour voir les échecs ou les accès restreints. Une nouvelle recherche permet de vérifier de nouveau les sources. La disponibilité finale se confirme auprès du bailleur.
5. Comparez deux ou trois biens. Chaque fiche présente les éléments confirmés et les informations à demander. Vous pouvez enregistrer un favori, une note, une date de visite et l’étape d’une candidature. L’export CSV porte sur les résultats filtrés et omet les notes personnelles.

La **Carte** place les communes par rapport au centre choisi, affiche les exclusions et permet d’inspecter les biens associés à une commune. Ces points représentent les centres communaux. Les adresses précises des logements sont à vérifier auprès de l’éditeur.

### Rechercher à intervalles réguliers

Pour activer la veille automatique, démarrez le serveur avec `RADAR_INTERVAL_HOURS` fixé à un entier de **1 à 168 heures**. Par exemple, pour une recherche toutes les six heures sous macOS ou Linux, lancez la commande suivante.

```sh
RADAR_INTERVAL_HOURS=6 python3 server.py --open
```

Sous PowerShell, utilisez `$env:RADAR_INTERVAL_HOURS = '6'` avant `py -3 server.py --open`. Avec Docker Compose, ajoutez `RADAR_INTERVAL_HOURS=6` dans `.env` puis relancez `docker compose up -d`. La valeur vide désactive le planificateur. Cette fonction est désactivée par défaut.

Gardez le processus Radar en marche. La première recherche démarre dès qu’un profil contient au moins une commune. Les suivantes attendent l’intervalle demandé après la dernière recherche, y compris si vous l’avez lancée à la main. Après plusieurs échéances manquées, Radar lance une seule recherche. Une collecte déjà en cours continue normalement.

## Comprendre la couverture

```mermaid
flowchart TD
  A[Catalogue prévu] --> B[Lecture tentée]
  B --> C[Page lue]
  B --> D[Accès restreint ou erreur réseau]
  C --> E[Annonces à vérifier]
  C --> F[Aucune offre déclarée]
  C --> G[Contenu sans lien reconnu]
  D --> H[Motif dans le journal]
  G --> H
```

| Indication | Comment l’interpréter |
|---|---|
| Prévu / restant | Radar planifie les catalogues applicables aux communes. Le total peut augmenter quand il découvre une nouvelle page ou une fiche. |
| Tenté / lu | Une tentative peut échouer. Un catalogue lu peut contenir plusieurs fiches, aucune offre ou un format inconnu. |
| Vide | L’éditeur signale explicitement l’absence d’offre pour la recherche. |
| Restreint | Une règle d’accès empêche la lecture. Le journal conserve le motif et les liens de fiches reconnus pour une consultation manuelle. |
| Erreur | Un incident de résolution DNS, de transport ou de lecture a empêché la vérification. La disponibilité du bien reste à confirmer. |

Le périmètre géographique est national. Au redémarrage du service, une collecte interrompue reprend avec le même identifiant de recherche. Les pages dont le résultat est déjà enregistré sont relues depuis SQLite. Les catalogues disponibles dépendent de la commune et de la politique de chaque éditeur. Une agence peut couvrir plusieurs villes avec la même page. Le journal distingue ces catalogues régionaux des catalogues municipaux. Le registre inclut aussi des domaines reconnus pour la consultation manuelle. Ces portails, dont Leboncoin et SeLoger, s’ouvrent dans le navigateur. Dans **Réglages → Sources spécialisées**, vous pouvez inclure les logements étudiants du Crous pour un usage personnel non lucratif. L’éligibilité et la réservation se vérifient auprès du Crous. [Conditions de la source](https://trouverunlogement.lescrous.fr/pages/mentions-legales)

## Lire les critères et les coûts

La pondération répartit 100 points entre budget, exigences et préférences. Modifier le profil reclasse les fiches existantes. L’historique conserve séparément les premières observations, les changements de disponibilité et les variations de prix comparables.

Le profil peut porter sur le budget, la surface, les chambres, l’étage, la durée de location, la date d’emménagement, le mobilier, l’ascenseur, le DPE et le stationnement. Une cuisine « aménagée » ne suffit pas pour conclure à la présence d’un lave-vaisselle. Pour un box, longueur, largeur intérieure et passage de porte sont trois mesures distinctes. Les caractéristiques inconnues figurent parmi les points à vérifier en visite.

Un loyer annoncé charges comprises inclut déjà les charges. Par exemple, pour 720 € CC, un box obligatoire à 45 €, 60 € de déplacements et 120 € d’aide estimée, le coût ressort à **705 € par mois**. Pour un loyer hors charges dont la provision reste inconnue, le détail indique le montant manquant. Les aides et déplacements sont des estimations saisies par l’utilisateur. Le service ne détermine aucun droit à une prestation.

Depuis une fiche, **Préparer ma visite** rassemble les exigences à confirmer, les incompatibilités et les contrôles à faire sur place. Si vous utilisez déjà Ollama en local, configurez `RADAR_OLLAMA_MODEL` avec le nom d’un modèle installé et redémarrez Radar. Le bouton de priorisation sollicite alors Ollama sur `127.0.0.1:11434`, avec les catégories des questions. Les critères, l’adresse, vos notes et les montants restent dans Radar. En cas d’indisponibilité du modèle, la liste initiale reste accessible. En conteneur, cette adresse désigne le conteneur lui-même.

## Sauvegarder et mettre à jour

Le terminal indique le répertoire de données au démarrage. Il contient `radar.sqlite3` et, dès le premier suivi enregistré, `followup.sqlite3`. Pour déplacer une installation ou tester une mise à jour, arrêtez le service et copiez **tout le dossier**. SQLite peut utiliser des fichiers auxiliaires `-wal` et `-shm`.

| Environnement | Emplacement par défaut |
|---|---|
| macOS | `~/Library/Application Support/RadarLogementCommunity` |
| Windows | `%LOCALAPPDATA%\RadarLogementCommunity` |
| Linux | `$XDG_DATA_HOME/radar-logement-community` ou `~/.local/share/radar-logement-community` |
| Mode portable | `.local/data` si ce dossier existe dans le dépôt au démarrage |
| Répertoire personnalisé | `RADAR_DATA_DIR` a priorité sur les autres emplacements |

Pour vérifier une migration, extrayez la nouvelle version dans un autre dossier, dirigez `RADAR_DATA_DIR` vers **une copie** de la sauvegarde, puis lancez-la sur un port libre. Contrôlez vos communes, les annonces et les notes avant d’utiliser la version sur le dossier habituel. Pour revenir en arrière, relancez l’ancienne version avec sa sauvegarde. Conservez séparément les données produites entre-temps.

**Effacer la recherche** supprime les journaux et les résultats automatiques dépourvus de suivi. Les réglages, ajouts manuels, archives et biens suivis sont conservés. Une confirmation est demandée et une recherche en cours doit se terminer avant l’effacement.

## Docker et intégrations

Depuis la racine du dépôt, créez un fichier `.env` local contenant `RADAR_TOKEN=` suivi d’un jeton aléatoire d’au moins 24 caractères. Pour en générer un, utilisez `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. Gardez ce jeton pour ouvrir l’interface Docker.

```sh
docker compose up --build -d
```

Compose publie le port uniquement sur la boucle locale et conserve les données dans le volume `radar_data`. `RADAR_PORT` permet de choisir le port hôte. Le serveur accepte `Authorization: Bearer <jeton>` pour l’API. Pour un accès depuis une autre machine, utilisez une connexion HTTPS privée et un proxy qui transmet le `Host` d’origine et fixe `X-Forwarded-Proto` à `https`.

| Interface | Usage |
|---|---|
| `GET /health` | État du service et version |
| `GET /api/metrics` | Compteurs et dernière recherche pour un dashboard |
| `POST /api/runs` avec `{}` | Démarrage (202) ou recherche déjà active (409) |
| `GET /api/runs/{id}` | État de la recherche et diagnostics |
| `GET /api/listings/{id}/history` | Observations, provenance et évolutions du bien |
| `GET /api/listings/{id}/visit-guide`, `POST` avec `{}` | Liste de visite, puis priorisation facultative par le modèle local |
| `GET /api/listings/{id}/photo` | Image locale associée à la fiche lorsqu’elle est disponible |
| `GET /api/state` | Réglages, résultats et suivi personnel de l’installation |
| `GET /api/settings`, `PUT /api/settings` | Lecture ou enregistrement du profil |
| `POST /api/listings/manual` | Enregistrement d’une offre trouvée par l’utilisateur |
| `PUT /api/listings/{id}/followup` | Étape du dossier, note et date de visite |
| `POST /api/search/clear` avec `{"confirm":true}` | Effacement de la recherche achevée et des résultats sans suivi |

Pour connecter **Scope**, ouvrez **Administration → Connexion au radar logement**. Côté serveur Scope, renseignez `LOGEMENT_RADAR_WORKSPACE_ID`, `LOGEMENT_RADAR_URL` et, si nécessaire, `LOGEMENT_RADAR_TOKEN`. Sur un hôte partagé, l’adresse de Radar est `http://127.0.0.1:8766`. Dans des conteneurs séparés, utilisez une adresse accessible depuis le serveur Scope.

Pour une panne de collecte, consultez le motif par éditeur dans le journal. Le lecteur utilise le proxy HTTP configuré pour HTTPS et tient compte de `NO_PROXY`. Un accès direct vérifie que le domaine autorisé se résout vers une adresse publique. Le lanceur macOS peut reprendre le même profil dans le Terminal si une prévisualisation a des restrictions réseau.

## Contribuer et réutiliser

Le code est sous licence MIT. Le référentiel communal est distribué sous ODbL. Les annonces et leurs photographies restent soumises aux conditions de chaque éditeur.

[Guide de contribution](CONTRIBUTING.md) · [Guide des adaptateurs](docs/adaptateurs.md) · [Conditions par éditeur](docs/source-access.md) · [Audit et plan de refonte](docs/refonte.md) · [Changelog](CHANGELOG.md) · [Licence](LICENSE)
