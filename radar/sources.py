"""Public rental catalogues and the individual-ad paths each publisher uses."""
from dataclasses import dataclass
import re
import unicodedata
from urllib.parse import urlsplit


def fold(value):
    text = unicodedata.normalize("NFKD", str(value).casefold().replace("œ", "oe").replace("æ", "ae"))
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in text if not unicodedata.combining(c)).lower()).strip()


CITY_NAMES = (
    "Ollioules", "Sanary-sur-Mer", "Bandol", "Saint-Cyr-sur-Mer", "Le Beausset",
    "Le Castellet", "La Cadière-d’Azur", "Évenos", "Le Revest-les-Eaux",
    "Six-Fours-les-Plages", "La Seyne-sur-Mer", "Saint-Mandrier-sur-Mer", "Toulon",
    "La Valette-du-Var", "La Garde", "La Farlède", "La Crau", "Solliès-Pont",
    "Solliès-Toucas", "Solliès-Ville", "Cuers", "Belgentier", "Signes",
    "Cuges-les-Pins", "Méounes-lès-Montrieux", "Pierrefeu-du-Var", "Le Pradet",
    "Puget-Ville", "Carqueiranne", "Hyères", "Vidauban", "Lorgues",
)
LOCALITIES = {fold(city): city for city in CITY_NAMES}
REGIONAL_GROUPS = {
    'Ouest': ('Saint-Cyr-sur-Mer', 'Bandol', 'Sanary-sur-Mer', 'Le Beausset',
              'Le Castellet', 'La Cadière-d’Azur', 'Évenos'),
    'Centre': ('Ollioules', 'Six-Fours-les-Plages', 'La Seyne-sur-Mer',
               'Saint-Mandrier-sur-Mer', 'Toulon', 'Le Revest-les-Eaux'),
    'Est': ('La Valette-du-Var', 'La Garde', 'La Farlède', 'La Crau',
            'Solliès-Pont', 'Solliès-Toucas', 'Solliès-Ville', 'Cuers'),
}
CITY_GROUP = {fold(city): zone for zone, cities in REGIONAL_GROUPS.items() for city in cities}
CUSTOM_ZONE = "Autres communes"
_DISTRICT = re.compile(r"(Paris|Lyon|Marseille)[ -]+(\d{1,2})(?:er|ère|e|ème)?(?: arrondissement)?", re.I)


def city_name(value):
    """Validate a place label before using it as text or constructing a catalogue slug."""
    if not isinstance(value, str) or not 1 <= len(value) <= 90:
        raise ValueError("Indique un nom de commune de 1 à 90 caractères.")
    value = unicodedata.normalize("NFC", value.strip()).replace("‑", "-").replace("’", "'")
    if not value or not all(c.isalpha() and "LATIN" in unicodedata.name(c, "") or c in " '-" for c in value):
        district = _DISTRICT.fullmatch(value)
        if district and 1 <= int(district[2]) <= {"paris": 20, "lyon": 9, "marseille": 16}[district[1].lower()]:
            return f"{district[1].title()} {int(district[2])}"
        raise ValueError("Utilise un nom de commune, par exemple Rennes, L’Haÿ-les-Roses ou Lyon 3.")
    value = " ".join(value.split())
    if not value[0].isalpha() or not value[-1].isalpha() or not fold(value):
        raise ValueError("Nom de commune incomplet.")
    return LOCALITIES.get(fold(value), value)


def selected_city(city, chosen):
    """Match a verified town to the search, optionally including all its districts."""
    key = fold(city or "")
    if key in chosen:
        return chosen[key]
    district = _DISTRICT.fullmatch(key)
    return chosen.get(district[1].lower()) if district else None


@dataclass(frozen=True)
class Publisher:
    name: str
    domain: str
    detail: str


# An exact domain (and its www alias) is used. New publishers require explicit review.
PUBLISHERS = (
    Publisher("Beausset Immo", "beausset-immo.com", r"/biens/[^/]+/?$"),
    Publisher("Miralles Immobilier", "miralles-immo.fr", r"/location/[^/]+/[\w-]+\.htm$"),
    Publisher("Consult Méridional", "consult-meridional.com", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("Agence Joly", "agencejoly.com", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("Six Fours Immo", "sixfoursimmo.fr", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("JCG Immo", "jcgimmo.com", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("Dufour Immobilier", "dufour.immo", r"/immobilier/[^/]*location-fr_l[a-z]\d+\.htm$"),
    Publisher("Orpi", "orpi.com", r"/annonce-location-(?:appartement|maison|villa|duplex|loft)[^/]+/?$"),
    Publisher("Laforêt", "laforet.com", r"/agence-immobiliere/[^/]+/louer/[^/]+/[^/]+-\d+/?$"),
    Publisher("Citya", "citya.com", r"/annonces/location/(?:appartement|maison)/[^/]+/[^/]+/?$"),
    Publisher("Century 21", "century21.fr", r"/trouver_logement/detail/\d+/?$"),
    Publisher("SeLoger", "seloger.com", r"/(?:annonce/[^?]+|annonces/locations/.+\.htm)/?$"),
    Publisher("Logic-Immo", "logic-immo.com", r"/(?:detail-annonce/location/.+|annonce/.+)/?$"),
    Publisher("Leboncoin", "leboncoin.fr", r"/ad/locations/\d+/?$"),
    Publisher("Bien’ici", "bienici.com", r"/annonce/location/.+/[^/]+/?$"),
    Publisher("ParuVendu", "paruvendu.fr", r"/immobilier/location/(?:appartement|maison)/[\w-]+/?$"),
    Publisher("PAP", "pap.fr", r"/annonces/[^/]+-r\d+/?$"),
    Publisher("Figaro Immobilier", "immobilier.lefigaro.fr", r"/annonces/annonce-\d+\.html$"),
    Publisher("Ouest-France Immo", "ouestfrance-immo.com", r"/immobilier/location/.+/[^/]+-\d+\.htm$"),
    Publisher("LocService", "locservice.fr", r"/[\w-]+/location-[\w-]+/\d+/?$"),
    Publisher("Agence Saint-Jean", "agence-saint-jean-immobilier.com", r"/biens-immobiliers/location-[^/]+/\d+/?$"),
    Publisher("AID", "agence-aid.fr", r"/location/[^/]+/[\w-]+\.htm$"),
    Publisher("Capifrance", "capifrance.fr", r"/fr/immobilier/location/.+/\d+/?$"),
    Publisher("Cabinet Cabanis", "agencecabanis.com", r"/location/[\w-]+\.htm$"),
    Publisher("Fidès", "fides-immobilier.com", r"/annonce/location-[^/]+/?$"),
    Publisher("LeSiteImmo", "lesiteimmo.com", r"/louer/[^/]+/[^/]+/\d+/?$"),
    Publisher("Foncia", "fr.foncia.com", r"/location/[^/]+/[^/]+/\d+\.htm$"),
    Publisher("Nestenn", "nestenn.com", r"/location/.+-ref-\d+/?$"),
    Publisher("Toit pour Toi", "toitpourtoi.fr", r"/location/[^/]+/details/[^/]+/?$"),
    Publisher("AFEDIM", "afedim.fr", r"/fr/location/annonces/.+/fiche/?$"),
    Publisher("L’Agence du Soleil", "lagencedusoleil.fr", r"/fiches/[\w-]+/[^/]+\.html$"),
    Publisher("Immonot", "immonot.com", r"/immobilier-notaire/detail/[^/]+/location-[^/]+\.html$"),
    Publisher("Human Immobilier", "human-immobilier.fr", r"/annonce-location-[^/]+$"),
    Publisher("in’li", "inli.fr", r"/location-[^/]+/ipa-[\d-]+/?$"),
    Publisher("Idealista", "idealista.fr", r"/immeuble/\d+/?$"),
)
HOSTS = {host: p for p in PUBLISHERS for host in (p.domain, "www." + p.domain)}


def publisher(url):
    try:
        return HOSTS.get((urlsplit(url).hostname or "").lower())
    except ValueError:
        return None


def is_detail(url):
    source = publisher(url)
    return bool(source and re.fullmatch(source.detail, urlsplit(url).path, re.I))


# Optional agency catalogues for the three regional presets.
CATALOGUES = {
    "ouest": (
        "https://beausset-immo.com/location/",
        "https://www.miralles-immo.fr/fr/locations-biens-immobiliers.htm",
        "https://www.citya.com/annonces/agence/243/location/appartement",
        "https://www.orpi.com/immobilier-la-cadiere-d-azur/",
        "https://www.century21.fr/annonces/location-appartement/v-bandol/",
    ),
    "centre": (
        "https://www.agencejoly.com/location/1",
        "https://www.consult-meridional.com/location/1",
        "https://www.sixfoursimmo.fr/location/1",
        "https://www.orpi.com/location-immobiliere-ollioules/louer-appartement/",
        "https://www.laforet.com/ville/location-appartement-six-fours-les-plages-83140",
    ),
    "est": (
        "https://www.dufour.immo/nos-biens-location",
        "https://www.jcgimmo.com/location/1",
        "https://www.laforet.com/ville/location-appartement-sollies-pont-83210",
    ),
}


def catalogues(zone, cities):
    # Origin selection is driven by actual towns, including in custom or migrated groups.
    result = []
    groups = dict.fromkeys(CITY_GROUP.get(fold(city)) for city in cities)
    for group in groups:
        if group:
            result.extend(CATALOGUES[fold(group)])
    for city in cities:
        try:
            name = city_name(city)
        except ValueError:
            continue
        district = _DISTRICT.fullmatch(name)
        slug = fold(district[1] if district else name).replace(" ", "-")
        result.extend((
            f"https://www.orpi.com/location-immobiliere-{slug}/louer-appartement/",
            f"https://www.century21.fr/annonces/location-appartement/v-{slug}/",
            f"https://www.orpi.com/location-immobiliere-{slug}/louer-maison/",
        ))
    return tuple(dict.fromkeys(result))
