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
_QUALIFIED = re.compile(r"(.+) \(INSEE ([0-9A-Z]{5})\)$")


def town_label(place):
    """Keep distinct towns with the same name distinct throughout the existing text-based pipeline."""
    from . import localities
    name = place['name']
    if len(localities.by_name(name)) > 1:
        return f"{name} (INSEE {place['code']})"
    return name


def town_name(label):
    match = _QUALIFIED.fullmatch(label)
    return match[1] if match else label


def town_code(label):
    match = _QUALIFIED.fullmatch(label)
    return match[2] if match else None


def city_match(city, chosen):
    """Three-valued geographic match: unknown when only an ambiguous town name is printed."""
    if not city:
        return None
    if selected_city(city, chosen):
        return True
    key = fold(city)
    if not town_code(city) and any(town_code(label) and fold(town_name(label)) == key for label in chosen.values()):
        return None
    return False


def city_name(value):
    """Validate a place label before using it as text or constructing a catalogue slug."""
    if not isinstance(value, str) or not 1 <= len(value) <= 90:
        raise ValueError("Indique un nom de commune de 1 à 90 caractères.")
    qualified = _QUALIFIED.fullmatch(value)
    if qualified:
        from . import localities
        place = localities.get(qualified[2])
        if place and fold(place['name']) == fold(qualified[1]):
            return town_label(place)
        raise ValueError("Nom et code INSEE incompatibles.")
    value = unicodedata.normalize("NFC", value.strip()).replace("‑", "-").replace("’", "'")
    if '(' in value:
        # A few current INSEE names contain an official parenthetical qualifier.
        from . import localities
        official = next((p['name'] for p in localities.by_name(value)
                         if p['name'].replace("’", "'").casefold() == value.casefold()), None)
        if official:
            return official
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
    if city and _QUALIFIED.fullmatch(city):
        return chosen.get(fold(town_name(city)))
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


def catalogues(zone, cities, *, property_type="any"):
    # Origin selection is driven by actual towns, including in custom or migrated groups.
    regional, national = [], []
    # A homonymous town in another department should not trigger the Var agencies.
    groups = dict.fromkeys(regional_group(city) for city in cities)
    for group in groups:
        if group:
            regional.extend(CATALOGUES[fold(group)])
    for city in cities:
        try:
            name = town_name(city_name(city))
        except ValueError:
            continue
        district = _DISTRICT.fullmatch(name)
        slug = fold(district[1] if district else name).replace(" ", "-")
        if property_type != "house":
            national.extend((f"https://www.orpi.com/location-immobiliere-{slug}/louer-appartement/",
                             f"https://www.century21.fr/annonces/location-appartement/v-{slug}/"))
        if property_type != "apartment":
            national.append(f"https://www.orpi.com/location-immobiliere-{slug}/louer-maison/")
        if property_type == "house":
            national.append(f"https://www.century21.fr/annonces/location-maison/v-{slug}/")
    # Consult house catalogues first when time is bounded and this is the requested dwelling.
    if property_type == "house":
        result = national + [url for url in regional if "appartement" not in url]
    else:
        result = regional + national
    return tuple(dict.fromkeys(result))


def regional_group(city):
    qualified = _QUALIFIED.fullmatch(city)
    if qualified and not qualified[2].startswith('83'):
        return None
    return CITY_GROUP.get(fold(town_name(city)))
