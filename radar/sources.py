"""Public rental catalogues and the individual-ad paths each publisher uses."""
from dataclasses import dataclass
from itertools import zip_longest
import re
import unicodedata
from urllib.parse import urlsplit

from .source_access import access_for
from . import localities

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
    "Puget-Ville", "Carqueiranne", "Hyères", "La Londe-les-Maures",
    "Bormes-les-Mimosas", "Vidauban", "Lorgues", "Néoules", "Rocbaron", "Le Luc", "Carnoules",
)
LOCALITIES = {fold(city): city for city in CITY_NAMES}
REGIONAL_GROUPS = {
    'Ouest': ('Saint-Cyr-sur-Mer', 'Bandol', 'Sanary-sur-Mer', 'Le Beausset',
              'Le Castellet', 'La Cadière-d’Azur', 'Évenos'),
    'Centre': ('Ollioules', 'Six-Fours-les-Plages', 'La Seyne-sur-Mer',
               'Saint-Mandrier-sur-Mer', 'Toulon', 'Le Revest-les-Eaux'),
    'Est': ('La Valette-du-Var', 'La Garde', 'La Farlède', 'La Crau',
            'Solliès-Pont', 'Solliès-Toucas', 'Solliès-Ville', 'Cuers',
            'Hyères', 'Carqueiranne', 'Le Pradet', 'La Londe-les-Maures', 'Bormes-les-Mimosas',
            'Pierrefeu-du-Var', 'Puget-Ville', 'Belgentier'),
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
    # Publishers also label the eastern and western postal sectors as localities.
    if key in ("toulon est", "toulon ouest"):
        return chosen.get("toulon") or chosen.get("toulon insee 83137")
    district = _DISTRICT.fullmatch(key)
    return chosen.get(district[1].lower()) if district else None


@dataclass(frozen=True)
class Publisher:
    name: str
    domain: str
    detail: str
    rental_title_required: bool = False

    @property
    def manual_only(self) -> bool:
        return access_for(self.domain).mode == "manual"


# An exact domain (and its www alias) is used. New publishers require explicit review.
_DWELLING = r"(?:appartement|studio|duplex|loft|maison|villa)"
_LOCAL_RENTAL = rf"/location/\d+-[\w-]+/{_DWELLING}/\d+-[\w-]+/?$"
_DEPARTMENTAL_RENTAL = rf"/location/\d+-[\w-]+/\d+-[\w-]+/\d+-{_DWELLING}/[\w-]+/\d+-[\w-]+/?$"
_TYPED_HTM = rf"/location/{_DWELLING}-[\w-]+/[\w-]+\.htm$"
_NUMBERED_PROPERTY = r"/\d+-[\w-]+\.html$"
CROUS = Publisher("Les Crous · logement étudiant", "trouverunlogement.lescrous.fr",
                  r"/tools/[0-9]+/accommodations/[0-9]+/?$")
PUBLISHERS = (
    CROUS,
    Publisher("Beausset Immo", "beausset-immo.com", r"/biens/[^/]+/?$"),
    Publisher("Miralles Immobilier", "miralles-immo.fr", r"/location/[^/]+/[\w-]+\.htm$"),
    Publisher("Consult Méridional", "consult-meridional.com", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("Agence Joly", "agencejoly.com", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("Six Fours Immo", "sixfoursimmo.fr", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("JCG Immo", "jcgimmo.com", r"/location/.+/\d+-[^/]+/?$"),
    Publisher("Victoria Immobilier", "victoria-immobilier.com", _LOCAL_RENTAL),
    Publisher("SUD PROD IMMO", "sudprodimmo.com", _LOCAL_RENTAL),
    Publisher("Agence des Îles d’Hyères", "agencedesilesdhyeres.fr", _DEPARTMENTAL_RENTAL),
    Publisher("Les Agences Boyer", "lesagencesboyer.fr", _DEPARTMENTAL_RENTAL),
    Publisher("Agence du Vieux Port", "agenceduvieuxportstcyr.com", _NUMBERED_PROPERTY, rental_title_required=True),
    Publisher("Logis Service Hyères", "logiservice.immo", _NUMBERED_PROPERTY, rental_title_required=True),
    Publisher("Acor Immo", "acorimmo.fr", _TYPED_HTM),
    Publisher("Immobilière du Cap Brun", "immobiliereducapbrun.fr", _TYPED_HTM),
    Publisher("Immo Center", "immo-center.fr", _LOCAL_RENTAL),
    Publisher("FNAIM Var", "fnaim-var.com", rf"/id-location-{_DWELLING}-\d+-[\w-]+-\d+/?$"),
    Publisher("l’Adresse", "ladresse.com", rf"/annonce/location/{_DWELLING}/[\w-]+/\d+/?$"),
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
    Publisher("AID", "agence-aid.fr", _TYPED_HTM),
    Publisher("Capifrance", "capifrance.fr", r"/fr/immobilier/location/.+/\d+/?$"),
    Publisher("Cabinet Cabanis", "agencecabanis.com", rf"(?:{_TYPED_HTM}|/location/[\w-]+\.htm$)"),
    Publisher("Fidès", "fides-immobilier.com", rf"/annonce/location-{_DWELLING}-[\w-]+/?$"),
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


def manual_lead(url, reason):
    """Expose the original public listing link only if it belongs to a recognised publisher."""
    if not isinstance(url, str) or len(url) > 2500 or re.search(r"[\x00-\x20\\\x7f]", url):
        return None
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
                or parsed.port not in (443, None) or not is_detail(url)):
            return None
    except ValueError:
        return None
    return {"url": url, "site": publisher(url).name, "reason": reason}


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

# Local agencies publish a single multi-town catalogue. Consult it once per batch,
# only when at least one of the selected Var towns belongs to its catchment.
EAST_AGENCIES = {
    "https://www.victoria-immobilier.com/location/1": (
        "Hyères", "La Crau", "La Garde", "Carqueiranne", "La Londe-les-Maures", "Le Pradet"),
    "https://www.agencedesilesdhyeres.fr/location/1": (
        "Hyères", "La Crau", "Carqueiranne", "Bormes-les-Mimosas"),
    "https://www.sudprodimmo.com/location/1": (
        "Hyères", "Pierrefeu-du-Var", "Cuers", "Puget-Ville", "Solliès-Pont",
        "Solliès-Toucas", "Belgentier", "La Farlède"),
}

# Public rental inventories with links to individual homes. The town lists
# describe the agency's catchment. Each returned home still needs its own locality.
VAR_RENTALS = {
    # Member portfolios on FNAIM. Keep their direct websites' access policies separate.
    "https://www.fnaim-var.com/agence-immobiliere-3018-citya-estublier-toulon/1/": (
        "Toulon", "La Seyne-sur-Mer", "Le Beausset", "Bormes-les-Mimosas", "Le Luc"),
    "https://www.fnaim-var.com/agence-immobiliere-3940-citya-sabl-immo-la-seyne-sur-mer/1/": (
        "La Seyne-sur-Mer",),
    "https://www.fnaim-var.com/agence-immobiliere-951-century-21-ouest-immo-toulon-ouest/1/": ("Toulon",),
    "https://www.fnaim-var.com/agence-immobiliere-3436-jcg-immobilier-cuers/1/": (
        "Cuers", "La Valette-du-Var", "Carnoules"),
    "https://www.lesagencesboyer.fr/location/1": ("Bandol", "Toulon"),
    "https://www.agenceduvieuxportstcyr.com/a-louer/1": ("Saint-Cyr-sur-Mer", "Signes", "Le Beausset"),
    "https://www.agence-aid.fr/fr/location-immobilier-cuges.htm": ("Cuges-les-Pins", "Signes"),
    "https://www.acorimmo.fr/fr/location-appartement-la-seyne-sur-mer.htm": (
        "La Seyne-sur-Mer", "Saint-Mandrier-sur-Mer", "Six-Fours-les-Plages", "Sanary-sur-Mer"),
    "https://www.acorimmo.fr/fr/location-maison-villa-la-seyne-sur-mer.htm": (
        "La Seyne-sur-Mer", "Saint-Mandrier-sur-Mer", "Six-Fours-les-Plages", "Sanary-sur-Mer"),
    "https://www.immobiliereducapbrun.fr/fr/louer-biens-immobiliers.htm": ("Toulon",),
    "https://www.fides-immobilier.com/location-la-seyne-sur-mer/": (
        "La Seyne-sur-Mer", "Toulon", "La Garde", "Solliès-Pont"),
    "https://www.logiservice.immo/a-louer/1": ("Hyères", "La Londe-les-Maures", "Solliès-Pont", "Toulon"),
    "https://www.immo-center.fr/locations/1": ("Solliès-Pont", "Hyères", "Toulon"),
}

# FNAIM uses its own locality IDs. Store observed catalogue paths rather than
# substituting an INSEE code or sending a broad department-wide request.
FNAIM_PLACES = {
    "Toulon": "35000-toulon",
    "Ollioules": "24369-ollioules",
    "Bandol": "2206-bandol",
    "La Seyne-sur-Mer": "16358-la-seyne-sur-mer",
    "Six-Fours-les-Plages": "29429-six-fours-les-plages",
    "Sanary-sur-Mer": "28387-sanary-sur-mer",
    "Hyères": "14473-hyeres",
    "La Crau": "15716-la-crau",
    "La Farlède": "15763-la-farlede",
    "La Valette-du-Var": "16432-la-valette-du-var",
    "Solliès-Pont": "29481-sollies-pont",
    # The portal's city pages publish these paths under « Biens à la location ».
    "Saint-Cyr-sur-Mer": "30587-st-cyr-sur-mer",
    "Le Beausset": "17514-le-beausset",
    "Le Castellet": "17629-le-castellet",
    "La Cadière-d’Azur": "15387-la-cadiere-d-azur",
    "Évenos": "11106-evenos",
    "Le Revest-les-Eaux": "18204-le-revest-les-eaux",
    "Saint-Mandrier-sur-Mer": "32111-st-mandrier-sur-mer",
    "La Garde": "15868-la-garde",
    "Solliès-Toucas": "29482-sollies-toucas",
    "Solliès-Ville": "29483-sollies-ville",
    "Cuers": "9313-cuers",
    "Belgentier": "2933-belgentier",
    "Signes": "29335-signes",
    "Puget-Ville": "26560-puget-ville",
    "Méounes-lès-Montrieux": "21350-meounes-les-montrieux",
    "Néoules": "23600-neoules",
    "Rocbaron": "27498-rocbaron",
    "Pierrefeu-du-Var": "25410-pierrefeu-du-var",
    "Le Pradet": "18169-le-pradet",
    "Carqueiranne": "5856-carqueiranne",
    "La Londe-les-Maures": "16006-la-londe-les-maures",
}


def var_town_catalogues(city, *, property_type="any"):
    """Town-specific Var searches only; regional agencies span several municipalities."""
    code = town_code(city)
    if code and not code.startswith("83"):
        return ()
    name = LOCALITIES.get(fold(town_name(city)))
    results = []
    if name in FNAIM_PLACES:
        places = [FNAIM_PLACES[name]]
        if name == "Toulon":
            places.extend(("38195-toulon-est", "38196-toulon-ouest"))
        results.extend(f"https://www.fnaim-var.com/{place}/locations/1" for place in places)
    if name in {"Hyères", "La Crau", "La Farlède", "Toulon"}:
        kinds = {"house": ("maison",), "apartment": ("appartement",)}.get(property_type, ("appartement", "maison"))
        place = next(p for p in localities.by_name(name) if p["department"] == "83")
        locality = f"{fold(name).replace(' ', '-')}-{place['postcodes'][0]}"
        results.extend(f"https://www.ladresse.com/recherche/location/{kind}/{locality}" for kind in kinds)
    return tuple(results)


def _var_catalogues(cities, property_type):
    results = []
    for label in cities:
        code = town_code(label)
        name = LOCALITIES.get(fold(town_name(label)))
        if not name or (code and not (code.startswith("83") or name == "Cuges-les-Pins" and code.startswith("13"))):
            continue
        results.extend(url for url, towns in VAR_RENTALS.items() if name in towns)
        results.extend(var_town_catalogues(label, property_type=property_type))
    if property_type == "apartment":
        results = [url for url in results if "location-maison-" not in url]
    return list(dict.fromkeys(results))


def town_catalogues(city, *, property_type="any"):
    """Direct public rental catalogues, in each publisher's own place-name format."""
    try:
        name = town_name(city_name(city))
    except ValueError:
        return ()
    district = _DISTRICT.fullmatch(name)
    base_name = fold(district[1] if district else name)
    slug = base_name.replace(" ", "-")
    century = "%2B".join({"saint": "st", "sainte": "ste"}.get(word, word) for word in base_name.split())
    types = {"apartment": ("appartement",), "house": ("maison",)}.get(property_type, ("appartement", "maison"))
    place = localities.get(town_code(city)) if town_code(city) else None
    if not place:
        matches = localities.by_name(name)
        place = matches[0] if len(matches) == 1 else None
    postal_urls = []
    if place and place['postcodes']:
        postal_slug = fold(place['name']).replace(' ', '-')
        locality = f"{postal_slug}-{place['postcodes'][0]}"
        postal_urls = [f"https://www.lesiteimmo.com/louer/{kind}/{locality}" for kind in types]
    urls = []
    for kind in types:
        urls.append(f"https://www.orpi.com/location-immobiliere-{slug}/louer-{kind}/")
        urls.append(f"https://www.century21.fr/annonces/location-{kind}/v-{century}/")
    return tuple(postal_urls + urls if regional_group(city) == "Est" else urls + postal_urls)


def catalogues(zone, cities, *, property_type="any"):
    # Origin selection is driven by actual towns, including in custom or migrated groups.
    regional, by_city = [], []
    east = {fold(town_name(city)) for city in cities if regional_group(city) == "Est"}
    local = [url for url, towns in EAST_AGENCIES.items() if any(fold(town) in east for town in towns)]
    # A homonymous town in another department should not trigger the Var agencies.
    groups = dict.fromkeys(regional_group(city) for city in cities)
    for group in groups:
        if group:
            regional.extend(CATALOGUES[fold(group)])
    for city in cities:
        urls = town_catalogues(city, property_type=property_type)
        if urls:
            first = len(by_city) % len(urls)
            by_city.append(urls[first:] + urls[:first])
    # One catalogue per town and different publishers first, so slow origins don't
    # eat the whole time budget before the newly selected towns have a turn.
    national = [url for turn in zip_longest(*by_city) for url in turn if url]
    agencies = [url for turn in zip_longest(local + regional, _var_catalogues(cities, property_type))
                for url in turn if url]
    if property_type == "house":
        streams = (national, [url for url in agencies if "appartement" not in url])
    else:
        streams = (agencies, national)
    return tuple(dict.fromkeys(url for turn in zip_longest(*streams) for url in turn if url))


def regional_group(city):
    qualified = _QUALIFIED.fullmatch(city)
    if qualified and not qualified[2].startswith('83'):
        return None
    return CITY_GROUP.get(fold(town_name(city)))
