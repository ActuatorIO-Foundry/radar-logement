# Radar Logement

Un assistant de recherche locative qui tourne sur votre ordinateur. Choisissez vos communes et vos critères, rassemblez les annonces, comparez les logements et gardez une trace de vos visites. Le code est sous licence MIT. L’application fonctionne sans compte, sans clé d’IA et sans abonnement.

## Démarrer

Prérequis pour le lancement natif : **Python 3.10 ou plus récent**. La bibliothèque standard suffit.

```sh
git clone https://github.com/ActuatorIO-Foundry/radar-logement.git
cd radar-logement
python3 server.py --open
```

Sous macOS, **Radar.command** ouvre aussi l’application par double-clic. Sous Windows, utilisez **Lancer-Radar.cmd** ou `py -3 server.py --open`. Gardez le terminal ouvert. L’adresse par défaut est [127.0.0.1:8766](http://127.0.0.1:8766/).

## De la première annonce à la visite

1. **Définissez votre profil.** Dans les réglages, cherchez une commune par nom ou code postal, puis choisissez-la dans les suggestions. Le département permet de distinguer les homonymes. Gardez la commune seule ou ajoutez un rayon jusqu’à 50 km. Vous pouvez combiner plusieurs points de départ et consulter la liste des communes couvertes avant d’enregistrer.
2. **Lancez une recherche ou ajoutez une fiche.** Le radar parcourt les catalogues configurés et vérifie les fiches accessibles. Vous pouvez aussi saisir les informations d’une annonce que vous avez trouvée vous-même. Une saisie personnelle garde sa provenance.
3. **Vérifiez les écarts.** Chaque fiche indique les exigences satisfaites, les incompatibilités et les informations à demander. Le radar distingue un loyer hors charges d’un total charges comprises. Une donnée absente reste à confirmer.
4. **Comparez et organisez les visites.** Placez deux ou trois biens côte à côte. Enregistrez une date, une note et l’étape de chaque dossier. Le suivi reste sur votre machine. L’export CSV porte sur les résultats filtrés et omet vos notes personnelles.

Pour repartir de zéro avec le même profil, utilisez **Effacer la recherche** dans la veille ou le journal. Après confirmation, Radar efface l’historique, les résultats automatiques sans suivi et la mémoire des pages déjà consultées. Vos ajouts manuels, vos archives et les logements avec une note, une visite ou une étape de suivi sont conservés. Une recherche en cours doit se terminer avant l’effacement.

| Votre choix | Paramètres disponibles |
|---|---|
| Budget et surface | Budget cible mensuel, plafond exploratoire, surface minimale, nombre minimal de chambres |
| Logement | Appartement ou maison, nombre minimal et maximal de pièces principales, rez-de-chaussée accepté, étage préféré ou obligatoire, meublé ou vide exigé, vide préféré |
| Durée et disponibilité | Location à l’année pour résidence principale, temporaire, saisonnière ou toutes durées. Date limite d’emménagement facultative |
| Accès et confort | Type de stationnement exigé, ascenseur à partir d’un étage choisi, classe DPE maximale |
| Garage | Longueur intérieure, largeur intérieure et largeur de passage de la porte, avec un seuil réglable pour chaque mesure |
| Préférences | Jardin privatif, local à vélos, balcon, terrasse, fibre, lave-vaisselle, réfrigérateur, four, plaques, climatisation, cave, calme déclaré |

La notation explique l’adéquation aux critères. Modifier le profil reclasse aussi les fiches déjà enregistrées. Une cuisine « aménagée » ne suffit pas pour compter un lave-vaisselle. Si vous exigez des dimensions de garage, chaque mesure manquante apparaît comme une question à poser. La pente, le débattement de la portière et l’espace de manœuvre se vérifient en visite.

Pour vous installer plusieurs années, choisissez **À l’année**. Une location proposée uniquement de septembre à juin ou avec un bail mobilité apparaît dans les biens écartés. Si l’agence affiche uniquement un prix mensuel, la durée reste à vérifier. Le logement peut être loué à l’année et se libérer plus tard. Renseignez la date limite d’emménagement seulement si vous avez une échéance.

## Sources et couverture

Le sélecteur fonctionne hors ligne avec le référentiel français de 2026. Le rayon est calculé entre les centres des communes. Pour chercher un studio, choisissez « Appartement », au maximum une pièce et zéro chambre minimum. Pour une maison familiale, choisissez « Maison » et réglez séparément les pièces, les chambres et le jardin privatif.

Chaque recherche programme toutes les communes sélectionnées, y compris celles ajoutées par rayon. Vous pouvez prévisualiser un secteur et exclure des communes individuellement. Radar parcourt chaque catalogue configuré et suit les pages suivantes identifiées jusqu’à la fin. Il contrôle tous les liens de fiches repérés dans le périmètre et recontrôle les annonces déjà enregistrées par la collecte. Les accès refusés, les retraits et les pages illisibles sont consignés. Le journal dénombre, pour chaque commune, les catalogues prévus, tentés et lus, ainsi que les fiches vérifiées à cette adresse géographique. Une agence qui couvre plusieurs communes peut fournir une fiche dans chacune, mais sa page de recherche générale ne compte comme catalogue municipal pour aucune d’elles. Le nombre de pages, le nombre de fiches et le temps total de la recherche ne sont plus plafonnés. Une grande sélection peut prendre du temps, notamment si un éditeur impose un délai entre deux accès. [Provenance et licence ODbL des données géographiques](radar/data/README.md)

Les sources actives sont déclarées dans [radar/sources.py](radar/sources.py). Des catalogues d’agences locales couvrent notamment le Var. Les connecteurs nationaux utilisent les communes choisies. La lisibilité des pages et les restrictions des éditeurs déterminent quelles annonces peuvent être vérifiées. L’ajout manuel reste disponible pour chaque commune.

Autour d’Hyères, les catalogues incluent [Victoria Immobilier](https://www.victoria-immobilier.com/location/1), [l’Agence des Îles d’Hyères](https://www.agencedesilesdhyeres.fr/location/1), [SUD PROD IMMO](https://www.sudprodimmo.com/location/1) et les recherches locales de [LeSiteImmo](https://www.lesiteimmo.com/louer/appartement/la-farlede-83210). Les agences interrogées dépendent des communes choisies.

Dans le Var, Radar consulte aussi les catalogues communaux de [FNAIM Var](https://www.fnaim-var.com/15763-la-farlede/locations/1) et de [l’Adresse](https://www.ladresse.com/recherche/location/appartement/la-crau-83260). Les agences locales comprennent AID, l’Agence du Vieux Port et Les Agences Boyer à l’ouest, Acor Immo, Fidès et l’Immobilière du Cap Brun autour de Toulon, ainsi que [Logis Service Hyères](https://www.logiservice.immo/a-louer/1) et [Immo Center](https://www.immo-center.fr/locations/1) vers Hyères et Solliès-Pont. Une même agence peut couvrir plusieurs communes. Radar vérifie la commune sur la fiche du logement.

Pour le parc social ou intermédiaire, consultez aussi [les locations de Var Habitat](https://www.varhabitat.com/annonces/locations/), [la plateforme du logement abordable d’Action Logement](https://logement-actionlogement.fr/welcome) et [les conditions d’accès à AL’in](https://www.actionlogement.fr/guides/trouver-un-logement/faire-sa-demande-de-logement). Ces démarches se font directement auprès des organismes.

Le journal distingue une page publiée, un retrait signalé et une vérification impossible. La disponibilité se confirme auprès du bailleur. Un blocage du site ou une panne DNS peut produire zéro fiche vérifiée. Le radar conserve les diagnostics et les informations déjà enregistrées. Les recherches sont lancées à la demande. Les candidatures et prises de contact restent à votre initiative.

Dans **Journal → Sites en erreur**, ouvrez le compteur pour voir les éditeurs concernés et les motifs. Une même agence peut fournir des résultats et refuser certaines pages. Le tableau par commune distingue les catalogues non tentés, ceux dont l’éditeur annonce zéro résultat et ceux que Radar a lus sans y identifier de lien vers un logement. Le bilan indique combien de catalogues et de liens ont été contrôlés. Le volet **Fiches à ouvrir sur le site** conserve les liens de fiches à vérifier manuellement. Pour un refus robots.txt, le motif indique la règle appliquée et précise si le refus est intervenu après une redirection.

**Leboncoin et SeLoger se consultent manuellement depuis la veille.** Ouvrez le portail, puis utilisez **Ajouter une annonce** pour enregistrer son lien et les informations repérées. Les fiches ainsi ajoutées portent la mention « Saisie personnelle ». [Règles d’accès de Leboncoin](https://www.leboncoin.fr/robots.txt) · [Conditions de SeLoger, article 9](https://www.seloger.com/Conditions_Generales_d_Utilisation.html)

## Stockage et intégration

Si une collecte signale plusieurs échecs DNS, consultez le dernier diagnostic dans la veille ou le journal. Le lecteur HTTPS utilise le proxy HTTP configuré pour HTTPS et respecte `NO_PROXY` ; en accès direct il vérifie les adresses publiques des éditeurs. Sur Mac, le lanceur proposé dans l’interface locale permet de reprendre une prévisualisation depuis le Terminal avec le même profil et le même historique.

Les recherches sont persistées en SQLite. Le suivi personnel est conservé dans une base de données distincte. L’emplacement s’affiche dans le terminal au démarrage. Pour le changer, renseignez `RADAR_DATA_DIR`. Pour une installation portable, créez le dossier `.local/data` dans le dépôt avant de lancer le serveur. Pour sauvegarder l’installation, arrêtez le service et copiez le dossier de données entier.

| Interface HTTP | Usage |
|---|---|
| `GET /health` | Disponibilité du processus et version |
| `GET /api/metrics` | Indicateurs et dernière recherche pour un dashboard |
| `POST /api/runs` avec `{}` | Lancement d’une recherche, réponse 202 ou 409 lorsqu’une recherche est active |
| `POST /api/search/clear` avec `{"confirm":true}` | Effacement de l’historique et des résultats sans suivi. Répond 409 pendant une recherche |
| `GET /api/runs/{id}` | Progression, diagnostics et résultat |
| `GET /api/state` | Annonces, suivi local, réglages et recherches récentes |
| `GET` ou `PUT /api/settings` | Lecture ou enregistrement du profil |
| `POST /api/listings/manual` | Ajout manuel d’un logement |
| `PUT /api/listings/{id}/followup` | Étape du dossier, note et date de visite |

Pour relier une installation de **Scope** équipée du connecteur Radar logement, ouvrez **Administration → Connexion au radar logement** dans votre espace. Côté serveur Scope, renseignez `LOGEMENT_RADAR_WORKSPACE_ID` avec l’identifiant affiché et `LOGEMENT_RADAR_URL=http://127.0.0.1:8766` si les deux services tournent sur le même hôte. Si le radar utilise un jeton, renseignez aussi `LOGEMENT_RADAR_TOKEN` côté Scope. Redémarrez Scope, puis ouvrez **Radar logement**. Une installation existante peut continuer à fonctionner séparément sur le port 8765.

## Docker

Depuis le dépôt, créez un fichier local `.env` contenant un `RADAR_TOKEN` aléatoire d’au moins 24 caractères. Pour en générer un, utilisez `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. Puis exécutez :

```sh
docker compose up --build -d
```

Le port publié est limité à la machine locale, les données sont conservées dans le volume `radar_data`. Vous pouvez choisir le port hôte avec `RADAR_PORT`. Si vous déployez le service à distance, conservez le jeton côté serveur et utilisez une connexion HTTPS privée. L’API accepte l’en-tête `Authorization: Bearer <jeton>`.

## Contribuer

```sh
python3 -m unittest discover -s tests -v
```

Pour proposer une source, indiquez un catalogue public de locations, son périmètre et des exemples de formats de page. Les connecteurs doivent respecter les règles d’accès et distinguer un refus de lecture d’une annonce retirée. Utilisez des exemples fictifs pour les tests. La licence s’applique au code de ce dépôt. Les annonces et photographies restent soumises aux conditions de leurs éditeurs.

[Licence MIT](LICENSE) · [Historique des versions](CHANGELOG.md)
