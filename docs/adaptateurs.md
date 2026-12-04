# Ajouter une source de logements

Une **source** est un éditeur identifié par domaine. Un **catalogue** est une page d’inventaire. Une **fiche** décrit un logement. Un même catalogue peut desservir plusieurs communes et une fiche peut réapparaître chez un autre éditeur. L’accès autorisé au catalogue, l’identité du logement et le droit d’afficher une photo se vérifient séparément.

## Vérifier l’accès avant de créer le lecteur

Cherchez en premier lieu une API officielle exploitable dans une installation communautaire. Documentez ses conditions, ses quotas, son authentification éventuelle et son périmètre. Une API qui demande un contrat n’est utilisable qu’avec les droits correspondants. Dans la version communautaire, LeSiteImmo est orienté vers la consultation manuelle. [Documentation de l’API de l’éditeur](https://api.lesiteimmo.com/doc)

Ajoutez la politique de l’éditeur dans `radar/source_access.py`. `access_for(domain)` reçoit le domaine déclaré sur `Publisher` et renvoie un `AccessPolicy`. Le domaine inconnu utilise la politique manuelle. Conservez l’URL des conditions avec la raison affichable. Renseignez `api_url` si une documentation officielle existe. [Registre des politiques et des conditions](source-access.md)

| Mode | Comportement attendu |
|---|---|
| `manual` | L’utilisateur ouvre le lien de consultation et peut enregistrer les faits observés par l’ajout manuel. |
| `public_facts` | Le lecteur extrait les faits nécessaires au profil sur les routes dont l’accès est permis. |
| `nonprofit` | Les contenus et leur attribution suivent les conditions de la source. Pour le Crous, l’usage non lucratif exige source et date de capture et exclut l’iconographie. [Mentions légales du Crous](https://trouverunlogement.lescrous.fr/pages/mentions-legales) |

## Relier le domaine, la géographie et le parseur

1. Dans `radar/sources.py`, déclarez le `Publisher` avec son nom, son domaine exact et une expression qui reconnaît le chemin d’une **fiche de location**. Testez au moins un catalogue, une vente et une URL sans rapport qui doivent rester hors de cette catégorie.
2. Enregistrez ses URL de départ selon l’identifiant communal réellement utilisé par l’éditeur. `town_catalogues(city, property_type=...)` associe des catalogues à une commune. `catalogues(zone, cities, property_type=...)` réunit les entrées applicables à la zone, y compris les inventaires multi-communes. Faites apparaître les catalogues partagés une seule fois.
3. Réutilisez les lecteurs HTML/JSON-LD communs de `radar/discover.py` lorsque leur contrat suffit. Isolez un format particulier dans `radar/adapters/`. Les fonctions d’extraction reçoivent le contenu à décoder et doivent être testables avec une page synthétique. Le lecteur réseau et ses règles d’accès restent centralisés dans `radar/public_http.py`.
4. Renvoyez le lien source, la date d’observation et les attributs établis. Préservez la distinction entre loyer hors charges et charges comprises. Une surface approximative ou un étage inconnu ne doit pas servir de preuve de correspondance. Pour une photo il faut un droit d’utilisation propre à l’image.

Le registre `_ADAPTERS` dans `radar/adapters/__init__.py` associe un domaine à un `HTMLAdapter`. Renseignez seulement les hooks propres à l’éditeur. `parse_detail` extrait les faits d’une fiche, `catalogue_links` renvoie les fiches et paginations et `city_hint` identifie une commune sur une carte d’annonce. `local_empty` reconnaît les zéros explicites propres à l’éditeur. Une source optionnelle peut déclarer une clé de profil `option`, un catalogue partagé `catalogue_url` et un `access_context`.

### Exemple du Crous

`radar/adapters/crous.py` expose `is_source(url)`, `request_permitted(url)`, `catalogue_links(url, page, details, following, denied)` et `parse_detail(page, row, town_label)`. Le catalogue de départ est le plan du site. L’adaptateur identifie les campagnes présentes, suit les pages de recherche annoncées et vérifie commune et code postal sur les offres. `request_permitted` limite la navigation aux chemins attendus lorsque le profil active le logement étudiant. Un tarif fourni sous forme de fourchette reste indéterminé. Les photos du Crous sont exclues.

## Pagination, limites et diagnostics

Le moteur planifie les pages découvertes dans `CollectionQueue`. `plan(kind, entries)` reçoit des paires `(url, commune)` et `read(kind, url, load)` exécute la lecture ou renvoie un résultat déjà enregistré pendant la même recherche. Les valeurs de `kind` sont `catalogue` et `detail`. Le cache contient le résultat normalisé et persiste pendant la recherche active. À la clôture, la publication conserve les compteurs dans le journal et libère les tâches. Les délais imposés par les éditeurs sont conservés entre recherches. Les nouvelles recherches servent à vérifier les changements du marché.

Le parseur distingue un inventaire explicitement vide, des liens vers des fiches, une pagination et un contenu sans format reconnu. Le transport vérifie les hôtes et redirections autorisés, les règles robots et les temporisations. Toute restriction doit se retrouver dans le journal avec son motif. Une panne DNS laisse la disponibilité d’un logement indéterminée. Une erreur 404 sur un catalogue ne suffit pas à retirer ses logements.

Les colonnes de progression se recoupent. Une page vide peut être prévue, tentée, lue et vide. Une page refusée par politique d’accès peut figurer au plan même si aucune requête HTTP n’est envoyée à l’éditeur. Une tâche encore dépourvue de résultat reste visible dans la file.

## Tester une proposition

Prévoyez des fixtures synthétiques pour la première et la dernière page, une pagination avec un lien répété, une fiche de la commune et une fiche hors périmètre. Ajoutez un zéro explicite, un format modifié, un accès restreint et une erreur réseau. Pour une API, ajoutez une réponse de quota atteint. Contrôlez les faits, la provenance, les compteurs par commune et la reprise avec le même identifiant de recherche. Les tests ne dépendent pas de la mise en ligne quotidienne d’une offre réelle.

```sh
python3 -m unittest discover -s tests -v
```

[Choix de persistance et reprise](decisions/001-collecte-locale.md) · [Guide de contribution](../CONTRIBUTING.md)
