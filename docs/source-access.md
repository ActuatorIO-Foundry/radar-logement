# Accès des sources de logements

Revue des catalogues et des conditions publiées le 4 décembre 2026. La politique de la distribution communautaire est définie par domaine dans `radar/source_access.py`. Un domaine reconnu peut servir à identifier une ancienne annonce ou à enregistrer un lien saisi par l’utilisateur. Le registre le laisse en consultation manuelle tant qu’une politique de lecture n’a pas été examinée.

## Portée de la couverture

| Source | Choix pour la distribution communautaire | Document de l’éditeur |
|---|---|---|
| Les Crous | Option de recherche étudiante désactivée à l’installation. L’éditeur autorise la reproduction non lucrative sous condition de citer la source et la date de capture et en exclut les images. | [Mentions légales](https://trouverunlogement.lescrous.fr/pages/mentions-legales) |
| Orpi | Consultation manuelle. L’éditeur réserve la reproduction et l’utilisation des éléments de son site à un accord écrit. | [Informations légales, propriété intellectuelle](https://www.orpi.com/informations-legales/) |
| Century 21 | Consultation manuelle. La clause de reproduction vise explicitement les pages et les données. | [Mentions légales, propriété intellectuelle](https://www.century21.fr/fiches/mentions/) |
| LeSiteImmo | Consultation manuelle. Les CGU limitent la copie numérique à la visualisation des pages. L’API officielle de lecture dessert les annonces de l’abonnement et requiert une clé délivrée par l’éditeur. La distribution communautaire ne dispose pas d’une telle clé. | [CGU](https://www.lesiteimmo.com/cgu-politique-de-confidentialite-cookies) · [API du portail](https://api.lesiteimmo.com/doc) |
| Laforêt | Consultation manuelle. Les conditions encadrent l’extraction et la réutilisation de la base. | [Informations légales](https://www.laforet.com/mentions-legales) |
| Citya | Consultation manuelle. La clause 8 destine le contenu à l’usage privé et prévoit un accord pour copier ou publier les contenus. | [CGU](https://www.citya.com/conditions-generales-utilisation) |
| SeLoger | Consultation manuelle. La société exprime son opposition à la collecte automatisée. | [CGU, article 9](https://www.seloger.com/Conditions_Generales_d_Utilisation.html) |
| Leboncoin | Consultation manuelle. L’article 10 requiert un accord préalable pour utiliser un robot d’exploration. | [CGU](https://www.leboncoin.fr/dc/cgu) |
| Idealista | Domaine reconnu pour les liens historiques. La Search API de l’éditeur s’obtient sur demande. Aucun accès aux annonces françaises par cette API n’a été validé. | [Demande d’accès à la Search API](https://developers.idealista.com/access-request) |

Les catalogues nationaux d’Orpi, Century 21 et LeSiteImmo restent dans le plan des communes concernées. L’application retourne la restriction et le lien de consultation avant tout téléchargement. Un titulaire d’un contrat propre peut proposer un adaptateur distinct pour le flux couvert par ses droits. Sa clé, ses conditions de redistribution, ses quotas et ses territoires doivent correspondre à ce flux.

## Catalogues d’agences

| Traitement | Éditeurs et conditions consultées |
|---|---|
| Consultation manuelle. Leurs notices réservent l’exploitation des données de la base à un accord de l’éditeur. | [Consult Méridional](https://www.consult-meridional.com/mentions-legales), [Agence Joly](https://www.agencejoly.com/mentions-legales), [Six Fours Immo](https://www.sixfoursimmo.fr/mentions-legales), [JCG Immo](https://www.jcgimmo.com/mentions-legales), [Victoria Immobilier](https://www.victoria-immobilier.com/mentions-legales), [SUD PROD IMMO](https://www.sudprodimmo.com/mentions-legales), [Agence des Îles d’Hyères](https://www.agencedesilesdhyeres.fr/mentions-legales), [Agences Boyer](https://www.lesagencesboyer.fr/mentions-legales), [Immo Center](https://www.immo-center.fr/mentions-legales), [Agence du Vieux Port](https://www.agenceduvieuxportstcyr.com/i/redac/legals), [Logis Service Hyères](https://www.logiservice.immo/i/redac/legals) |
| Recherche personnelle de faits. Le registre limite l’usage aux caractéristiques des biens. Les notices comportent des réserves sur les contenus, notamment les textes et images. Aucune licence générale de réutilisation n’est établie. | [Beausset Immo](https://beausset-immo.com/mentions-legales/), [Miralles Immo](https://www.miralles-immo.fr/fr/mentions.htm), [Acor Immo](https://www.acorimmo.fr/fr/mentions.htm), [Immobilière du Cap Brun](https://www.immobiliereducapbrun.fr/fr/mentions.htm), [Agence AID](https://www.agence-aid.fr/fr/mentions.htm), [Dufour Immobilier](https://www.dufour.immo/page/mentions-legales-fr_20.htm), [FNAIM Var](https://www.fnaim-var.com/mentions-legales/), [l’Adresse](https://www.ladresse.com/mentions-legales) |
| Recherche personnelle de faits. Les mentions examinées décrivent l’accès au site et la confidentialité. Une licence de redistribution reste à établir. | [Fidès Immobilier](https://www.fides-immobilier.com/mentions-legales/) |

Le lecteur contrôle les chemins autorisés dans `robots.txt`, les redirections, les refus HTTP et les délais de l’hôte. L’accès peut donc être restreint au moment de la recherche même pour un catalogue de faits. Les photos d’éditeurs et les informations de contact ne sont pas redistribuées. Une nouvelle clause, un refus d’éditeur ou un accord documenté justifie une modification de la politique et de son test de transport. Les parcours communaux disponibles se trouvent dans `radar/sources.py`.

### Locations rediffusées dans le Var

Les agences adhérentes publient une partie de leurs mandats sur FNAIM Var. Pour les communes concernées, Radar parcourt les catalogues municipaux de location et les portefeuilles de Citya Estublier, Citya Sabl Immo, Century 21 Ouest Immo et JCG Immobilier Cuers. Le catalogue de Toulon comprend aussi des éditions Est et Ouest. Les portefeuilles peuvent contenir des ventes et des parkings. Le lecteur suit les liens individuels de location de logements publiés par FNAIM et vérifie leur commune. [Annuaire des agences adhérentes](https://www.fnaim-var.com/nos-agences/15) · [Portefeuille JCG](https://www.fnaim-var.com/agence-immobiliere-3436-jcg-immobilier-cuers/1/)

La fiche affiche FNAIM Var comme éditeur et le nom de l’agence lorsqu’il est indiqué dans la rubrique d’attribution. Une publication FNAIM compte comme une lecture sur ce domaine uniquement. Le nombre de biens supplémentaires présents exclusivement sur les portails restreints reste inconnu. La lecture personnelle de caractéristiques factuelles conserve les limites documentées pour FNAIM Var. [Conditions de l’éditeur](https://www.fnaim-var.com/mentions-legales/)

## Exemple national sous conditions

Le catalogue Crous est partagé entre secteurs. Le radar lit le plan du site, suit les liens de campagne publiés et les numéros de page annoncés par l’éditeur. Il applique les communes du profil aux adresses. L’identifiant de campagne peut changer chaque année. Une chambre disponible uniquement après identification reste à vérifier sur le portail. Les photos, la candidature, le dossier et les espaces authentifiés restent sous contrôle de l’étudiant. [Plan du site](https://trouverunlogement.lescrous.fr/sitemap)

Le 4 décembre 2026, la fiche publique « Résidence Les Tertiales » présentait à Valenciennes un logement individuel, sa surface, son loyer et une avance distincte. Le portail invitait à se connecter pour confirmer la disponibilité. C’est le format d’une offre publiée, distinct d’une fiche descriptive de résidence. Les tests reproduisent cette structure avec une adresse et une résidence fictives. [Offre Crous consultée le 4 décembre 2026](https://trouverunlogement.lescrous.fr/tools/48/accommodations/209)

Le jeu de données « Logements étudiants » du CNOUS est un répertoire sous Licence Ouverte. Il permet de localiser des résidences. Une entrée dans ce répertoire ne suffit pas à établir une disponibilité actuelle. [Jeu de données du CNOUS](https://www.data.gouv.fr/datasets/logements-etudiants)

[Développer un adaptateur](adaptateurs.md)
