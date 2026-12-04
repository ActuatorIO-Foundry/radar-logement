"""Validation du profil et comparaison des exigences aux faits d'une fiche publiée."""
from __future__ import annotations

import math
import re
import unicodedata

from .lease import PERIOD_LABELS, iso_day
from .sources import city_match, fold


AMENITY_LABELS = {
    "balcony": "Balcon", "terrace": "Terrasse", "fiber": "Fibre optique",
    "dishwasher": "Lave-vaisselle", "fridge": "Réfrigérateur", "oven": "Four",
    "hob": "Plaques de cuisson", "airConditioning": "Climatisation", "cellar": "Cave",
    "quiet": "Environnement calme", "privateGarden": "Jardin privatif", "bikeStorage": "Local à vélos",
}
PROPERTY_TYPES = {"apartment": "Appartement", "house": "Maison"}
FURNISHINGS = {"unfurnished": "non meublé", "furnished": "meublé"}
GARAGE_DIMENSIONS = (
    ("minGarageLength", "garageLength", "Longueur intérieure du garage"),
    ("minGarageWidth", "garageWidth", "Largeur intérieure du garage"),
    ("minGarageDoorWidth", "garageDoorWidth", "Largeur de passage de la porte du garage"),
)
CONDITIONS = {"needsWork": "Travaux à prévoir", "good": "Bon état", "renovated": "Rénové / neuf"}
PARKING = {"space": "place de stationnement", "garage": "garage", "closed": "box fermé"}


def defaults():
    """Un nouveau profil indépendant à chaque appel."""
    return dict(propertyType="any", minRooms=None, maxRooms=None,
                minBedrooms=2, minArea=None, groundFloor="exclude", furnishing="any",
                parking="any", minGarageLength=None, minGarageWidth=None, minGarageDoorWidth=None,
                maxDpe=None, elevatorFromFloor=None, amenities=[], monthlyAid=None, monthlyTravel=None,
                requiredAmenities=[], studentHousing=False, maxCommuteMinutes=None, condition="any", rankingWeights=None, longTerm=True, leasePeriod="annual", moveInBy=None)


def validate(criteria):
    if not isinstance(criteria, dict):
        raise ValueError("Les critères doivent former un objet.")
    result = defaults()
    if criteria.keys() - result.keys():
        raise ValueError("Critère de recherche inconnu.")
    result.update(criteria)
    if result["propertyType"] not in ("any", *PROPERTY_TYPES):
        raise ValueError("Le type de bien doit être appartement, maison ou indifférent.")
    for key in ("minRooms", "maxRooms"):
        value = result[key]
        if value is not None and (type(value) is not int or not 1 <= value <= 100):
            raise ValueError("Le nombre de pièces doit être un entier entre 1 et 100.")
    if result["minRooms"] and result["maxRooms"] and result["minRooms"] > result["maxRooms"]:
        raise ValueError("Le nombre maximal de pièces doit être au moins égal au minimum.")
    for key, label, minimum in (("minBedrooms", "Nombre de chambres", 0), ("minArea", "Surface", 1),
                                ("elevatorFromFloor", "Étage à partir duquel l’ascenseur est requis", 1)):
        value = result[key]
        if value is None and key != "minBedrooms":
            continue
        if type(value) is not int or value < minimum:
            raise ValueError(f"{label} : indiquez un entier supérieur ou égal à {minimum}.")
    for key, _, label in GARAGE_DIMENSIONS:
        value = result[key]
        if value is not None and not valid_measurement(value):
            raise ValueError(f"{label} : indiquez une mesure entre 0,10 et 30 m.")
    for key, options in (("groundFloor", ("allow", "preferAbove", "exclude")),
                         ("furnishing", ("any", "preferUnfurnished", *FURNISHINGS)), ("parking", ("any", *PARKING))):
        if result[key] not in options:
            raise ValueError(f"Valeur non reconnue pour {key}.")
    dpe = result["maxDpe"]
    if dpe is not None:
        if not isinstance(dpe, str) or dpe.upper() not in tuple("ABCDEFG"):
            raise ValueError("La classe énergétique maximale doit aller de A à G.")
        result["maxDpe"] = dpe.upper()
    if type(result["longTerm"]) is not bool:
        raise ValueError("Le choix de location longue durée doit être vrai ou faux.")
    if "leasePeriod" not in criteria:
        result["leasePeriod"] = "annual" if result["longTerm"] else "any"
    if result["leasePeriod"] not in ("any", "annual", "temporary", "seasonal"):
        raise ValueError("Choisis un type de période de location valide.")
    result["longTerm"] = result["leasePeriod"] == "annual"
    if result["moveInBy"] is not None and not iso_day(result["moveInBy"]):
        raise ValueError("Indique une date limite d’entrée valide au format AAAA-MM-JJ.")
    for key in ("monthlyAid", "monthlyTravel"):
        value = result[key]
        if value is not None and (type(value) not in (int, float) or not 0 <= value <= 1_000_000):
            raise ValueError("Indique un montant mensuel positif ou nul, ou laisse le champ vide.")
    for field in ("amenities", "requiredAmenities"):
        amenities = result[field]
        if not isinstance(amenities, list) or any(not isinstance(a, str) or a not in AMENITY_LABELS for a in amenities):
            raise ValueError("La liste des équipements contient une valeur inconnue.")
        result[field] = list(dict.fromkeys(amenities))
    if result["condition"] not in ("any", "good", "renovated"):
        raise ValueError("État minimal du bien inconnu.")
    minutes = result["maxCommuteMinutes"]
    if minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 1440):
        raise ValueError("Indique un trajet maximal entre 1 et 1 440 minutes.")
    if type(result["studentHousing"]) is not bool:
        raise ValueError("Le choix des logements étudiants doit être vrai ou faux.")
    weights = result["rankingWeights"]
    if weights is not None and (not isinstance(weights, dict)
                                or set(weights) != {"budget", "requirements", "preferences"}
                                or any(type(v) is not int or not 0 <= v <= 100 for v in weights.values())
                                or weights["budget"] < 1 or sum(weights.values()) != 100):
        raise ValueError("Les trois pondérations doivent totaliser 100, avec au moins 1 point pour le budget.")
    return result


# Les mots isolés sont lus dans le descriptif du bien, jamais dans les filtres du portail.
_FEATURES = {
    "balcony": r"balcons?", "terrace": r"terrasses?", "fiber": r"fibre(?: optique)?",
    "dishwasher": r"lave vaisselle", "fridge": r"refrigerateur|frigo",
    "oven": r"four(?:s)?(?! (?:a )?micro ondes)", "hob": r"plaques? (?:de cuisson|(?:a )?induction|vitroceramiques?|electriques?|au gaz)",
    "airConditioning": r"climatisation|climatise(?:e|es|s)?", "cellar": r"caves?",
    "quiet": r"au calme|(?:rue|quartier|residence|environnement|secteur|appartement|logement) (?:tres )?calme",
    "elevator": r"ascenseurs?",
    "privateGarden": r"jardin (?:privatif|prive|a (?:usage|jouissance) (?:privatif|privee?|exclusi(?:f|ve)))",
    "bikeStorage": r"local (?:a |pour (?:les )?)?velos?",
}
_NEGATIVE_BEFORE = re.compile(
    r"\b(?:sans|ni|aucune?|pas|absence d[e]?|depourvu[e]? d[e]?|pas d[e]?|non equipe[e]? d[e]?)"
    r"\s+(?:(?:un|une|de|d|le|la|l)\s+)*$")
_NEGATIVE_AFTER = re.compile(
    r"^\s*(?::\s*)?(?:non(?:\s*[,.;]|\s*$| (?:inclus|installe|fourni|raccorde|disponible))|"
    r"absent|inexistant|hors service|en panne|indisponible|n est pas (?:inclus|installe|fourni|disponible))\b")
_POSSIBLE_BEFORE = re.compile(
    r"\b(?:emplacement|branchement|attente|raccordement possible|pre equipement|preinstallation|"
    r"possibilite|eligible|eligibilite|prevoir|option|demande de)"
    r"(?:\s+(?:prevu|disponible|pour|a|la|le|l|en|de|d|un|une|y|installer|raccorder|installation|mettre)){0,7}\s*$")
_POSSIBLE_AFTER = re.compile(
    r"^\s*(?::\s*)?(?:possible|(?:en|sur) option|facultati|a (?:confirmer|installer|prevoir)|"
    r"(?:sur|uniquement sur) demande|non renseigne|dans la rue|a proximite|prevu|eligible|arrivee prochaine)")


def _normalized(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\t ]+", " ", re.sub(r"[-‐‑–—'’]", " ", text))


def advertised_bedrooms(text):
    """Prefer the labelled total to singular room descriptions or a room number."""
    numbers = {"une": 1, "deux": 2, "trois": 3, "quatre": 4}
    count = r"(\d{1,2}|une|deux|trois|quatre)"
    for pattern in (r"\bnombre de chambre(?:s| s)? " + count + r"\b",
                    r"\b" + count + r" (?:vraies |grandes |belles )?chambres\b",
                    r"\bchambres " + count + r"\b(?! m(?:2)?\b)",
                    r"\b" + count + r" (?:vraie |grande |belle )?chambre\b"):
        match = re.search(pattern, text)
        if match:
            token = match[1]
            return int(token) if token.isdigit() else numbers[token]
    return None


def layout_fields(row):
    """Read the advertised dwelling, not a building, neighbouring lot or search filter."""
    headline = str(row.get("title") or "").split("|", 1)[0]
    title = _normalized(headline).strip()
    subject = re.match(
        r"^(?:(?:location|louer|a louer|en location|bel|belle|beau|joli[e]?|un[e]?|de|d)\b[\s:]+)*"
        r"(appartement|studio|maison|villa)\b", title)
    facts = {}
    if subject and not re.match(r"\s+(?:de (?:retraite|sante|production)|des associations|photo(?:graphique)?|d enregistrement|ou (?:maison|appartement|villa))\b",
                                title[subject.end():]):
        facts["propertyType"] = "house" if subject[1] in ("maison", "villa") else "apartment"
    # A range (T2/3), conversion or multiple dwellings is not a single room count.
    identified = "propertyType" in facts or re.match(r"^(?:(?:location|a louer)\s+)?(?:[tf]\s*\d|\d+\s+pieces?\b)", title)
    ambiguous = (re.search(r"\b(?:transformable|divisible|possibilite|ancien(?:nement)?|lot de|ensemble de)\b|\d\s+(?:a|ou)\s+\d", title)
                 or re.search(r"\d\s*[/–-]\s*\d", headline))
    if identified and not ambiguous:
        counts = {int(t or n) for t, n in re.findall(r"\b[tf]\s*(\d{1,2})\b|\b(\d{1,2})\s+pieces?\b", title)}
        if len(counts) == 1 and 0 not in counts:
            facts["rooms"] = counts.pop()
    if row.get("propertyType") in ("apartment", "house"):
        facts["propertyType"] = row["propertyType"]
    rooms = row.get("rooms")
    if type(rooms) is int and 1 <= rooms <= 100:
        facts["rooms"] = rooms
    return facts


def _presence(clause, match):
    before, after = clause[:match.start()], clause[match.end():]
    # Une mention optionnelle (ou une interrogation) ne prouve ni présence ni absence.
    if clause.rstrip().endswith("?") or _POSSIBLE_AFTER.search(after) or _POSSIBLE_BEFORE.search(before):
        return None
    if _NEGATIVE_BEFORE.search(before) or _NEGATIVE_AFTER.search(after):
        return False
    if re.search(r"\b(?:sans|pas de|aucune?) (?:balcon|terrasse|ascenseur|cave|four|climatisation|fibre|lave vaisselle) (?:et|ou) $", before):
        return False
    # Un point d'intérêt voisin, une terrasse de café ou une cave à vin ne décrivent pas le lot.
    if re.search(r"\b(?:en face|a proximite|proche|voisin|vue sur) (?:de |d |du |des |la |le |l |une? )*$", before):
        return None
    if re.match(r"\s+(?:du (?:cafe|restaurant|voisin|quartier)|a vin|de (?:l immeuble voisin|l appartement voisin|la gare))\b", after):
        return None
    return True


# Seules des lignes explicitement étiquetées en mètres font foi, sans déduction de la surface.
_MEASUREMENTS = {
    "garageLength": r"longueur interieure du (?:garage|box)",
    "garageWidth": r"largeur interieure du (?:garage|box)",
    "garageDoorWidth": r"largeur (?:de passage (?:utile )?de la porte|utile de la porte) du (?:garage|box)",
}


def _measurements(text):
    result = {}
    for key, label in _MEASUREMENTS.items():
        pattern = rf"(?:^|[;.!\n])\s*{label}\s*[:=]\s*(\d{{1,2}}(?:[.,]\d{{1,3}})?)\s*(?:m|metres?)\s*(?=$|[;.!\n])"
        values = {float(m[1].replace(",", ".")) for m in re.finditer(pattern, text)}
        if len(values) == 1 and valid_measurement(value := values.pop()):
            result[key] = value
    return result


def facts_from_text(text):
    """Les champs absents, contradictoires ou uniquement envisagés restent inconnus."""
    facts = {"amenities": {}}
    if not isinstance(text, str) or not text.strip():
        return facts
    normalized = _normalized(text)
    facts.update(_measurements(normalized))
    if re.search(r"(?:^|[;.!\n])\s*(?:le |la |un |une )?(?:garage|box|parking|place de stationnement)"
                 r"(?: ferme| privatif| prive)? (?:est )?(?:inclus[e]?|compris[e]?) dans le loyer"
                 r"\s*(?=$|[;.!\n])", normalized):
        facts["parkingIncluded"] = True
    charges = {float(m[1].replace(",", ".")) for m in re.finditer(
        r"(?:^|[;.!\n])\s*(?:charges mensuelles|provisions? mensuelles? (?:sur|pour) charges)"
        r"\s*[:=]\s*(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:€|euros?)\s*(?=$|[;.!\n])", normalized)}
    if len(charges) == 1:
        facts["charges"] = charges.pop()
    labels = {"bon etat": "good", "neuf": "renovated", "renove": "renovated", "a renover": "needsWork",
              "travaux a prevoir": "needsWork"}
    conditions = {labels[m[1]] for m in re.finditer(
        r"(?:^|[;.!\n])\s*etat (?:du (?:bien|logement)|de l appartement|de la maison)\s*[:=]\s*"
        r"(bon etat|neuf|renove|a renover|travaux a prevoir)\s*(?=$|[;.!\n])", normalized)}
    if len(conditions) == 1:
        facts["condition"] = conditions.pop()

    # Aucune assimilation automatique entre une cuisine équipée et les appareils présents.
    clauses = re.findall(r"[^;.?!\n]+[?]?", normalized)
    clauses = [part.strip() for clause in clauses for part in re.split(r"\b(?:mais|cependant|en revanche)\b", clause)]
    furnishing = set()
    observations = {key: set() for key in _FEATURES}
    for clause in clauses:
        if not clause:
            continue
        if not re.search(r"\b(?:possibilite|peut etre|au choix|eventuellement|en option|sur demande)\b|\?", clause):
            unfurnished = re.search(r"\b(?:non meuble[e]?|sans meubles?|(?:location|bail|loue[e]?|appartement|logement|maison|villa) (?:est )?(?:vide|nu[e]?))\b", clause)
            furnished = re.search(
                r"\b(?:location|bail|loue[e]?|appartement|logement|maison|villa|studio|duplex|[tf][1-9]) "
                r"(?:est |entierement )?meuble[e]?\b|^meuble[e]?\s*(?::\s*oui)?$", clause)
            if unfurnished:
                furnishing.add("unfurnished")
            if furnished:
                furnishing.add("furnished")
            if re.search(r"\b(?:vide|non meuble[e]?) ou meuble[e]?\b|\bmeuble[e]? ou (?:vide|non meuble[e]?)\b", clause):
                furnishing.update(FURNISHINGS)
        for part in clause.split(","):
            for key, pattern in _FEATURES.items():
                for match in re.finditer(r"\b(?:" + pattern + r")\b", part):
                    value = _presence(part, match)
                    if value is not None:
                        observations[key].add(value)
    if len(furnishing) == 1:
        facts["furnishing"] = furnishing.pop()
    for key, values in observations.items():
        if len(values) == 1:
            if key == "elevator":
                facts["elevator"] = values.pop()
            else:
                facts["amenities"][key] = values.pop()
    return facts


def valid_measurement(value):
    return type(value) in (float, int) and 0.1 <= value <= 30


def parking_required(criteria):
    return criteria["parking"] != "any" or any(criteria[key] is not None for key, _, _ in GARAGE_DIMENSIONS)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def evaluate(fresh_listing, settings):
    """L'état d'une exigence s'appuie exclusivement sur les éléments de cette observation."""
    criteria = validate(settings.get("criteria", {}))
    row = fresh_listing
    matched, missing, conflicts, preferences = [], [], [], []
    hits = known = 0

    def require(value, label, detail=None):
        target = missing if value is None else matched if value else conflicts
        full_label = f"{label} — {detail}" if detail else label
        target.append(full_label)
        return {"result": value, "label": full_label}

    def prefer(value, label):
        nonlocal hits, known
        if type(value) is bool:
            known += 1
            hits += int(value)
            state = "annoncé" if value else "absent ou non satisfait"
        else:
            state = "non renseigné"
        preferences.append(f"{label} — {state}")

    price, limit = row.get("price"), settings.get("budgetMax")
    basis = row.get("priceBasis") or row.get("price_basis")
    budget_note = f"Budget maximal de {limit:g} € CC" if _number(limit) else "Loyer charges comprises"
    quoted = row.get("listedPrice")
    housing = row.get("monthlyCost", {}).get("housing")
    if _number(limit) and _number(housing) and housing > limit:
        budget = require(False, budget_note, f"loyer de {housing:g} € CC déjà supérieur au plafond")
    elif _number(limit) and _number(quoted) and quoted > limit and basis in ("CC", "HC"):
        budget = require(False, budget_note, f"loyer affiché de {quoted:g} € {basis} déjà supérieur au plafond")
    elif basis not in ("CC", "HC") or not _number(price) or price <= 0:
        surcharge = _number(housing) and parking_required(criteria) and row.get("monthlyCost", {}).get("parking") is None
        budget = require(None, budget_note, "inclusion ou supplément du stationnement à confirmer" if surcharge else "total mensuel à confirmer")
    elif _number(limit) and price > limit:
        budget = require(False, budget_note, f"{price:g} € CC")
    else:
        budget = require(True, budget_note, f"{price:g} € CC")

    chosen = {fold(city): city for city in settings.get("communes", [])}
    if chosen:
        city = row.get("city")
        require(city_match(city, chosen), "Commune sélectionnée", city or "lieu à confirmer")

    desired = criteria["propertyType"]
    actual = row.get("propertyType")
    if desired != "any":
        require(actual == desired if actual in PROPERTY_TYPES else None, "Type de bien : " + PROPERTY_TYPES[desired],
                PROPERTY_TYPES.get(actual, "à confirmer"))
    minimum, maximum = criteria["minRooms"], criteria["maxRooms"]
    if minimum is not None or maximum is not None:
        rooms = row.get("rooms")
        if minimum == maximum:
            label = f"{minimum} pièce(s) principale(s)"
        elif maximum is None:
            label = f"Au moins {minimum} pièce(s) principale(s)"
        elif minimum is None:
            label = f"Au plus {maximum} pièce(s) principale(s)"
        else:
            label = f"De {minimum} à {maximum} pièces principales"
        documented = type(rooms) is int and 1 <= rooms <= 100
        require((minimum or 1) <= rooms <= (maximum or 100) if documented else None, label,
                f"{rooms} annoncée(s)" if documented else "à confirmer")
    bedrooms, area, floor = row.get("bedrooms"), row.get("area"), row.get("floor")
    for value, threshold, label in ((bedrooms, criteria["minBedrooms"], "chambre(s)"),
                                    (area, criteria["minArea"], "m² habitables")):
        if threshold:
            observed = _number(value) and value >= 0
            rooms = row.get("rooms")
            room_count_known = label == "chambre(s)" and type(rooms) is int and rooms > 0
            if room_count_known and not observed and rooms < threshold:
                require(False, f"Au moins {threshold} {label}", f"seulement {rooms} pièce(s) principale(s) annoncée(s)")
            elif room_count_known and observed and 2 <= threshold <= value and rooms <= threshold:
                require(None, f"Au moins {threshold} {label}",
                        f"{value:g} chambre(s) pour {rooms} pièce(s) principale(s) annoncée(s) : agencement à confirmer")
            else:
                require(value >= threshold if observed else None, f"Au moins {threshold} {label}",
                        f"{value:g} annoncé(s)" if observed else "à confirmer")
    ground = criteria["groundFloor"]
    above = floor > 0 if _number(floor) else None
    if ground == "exclude":
        require(above, "Étage supérieur au rez-de-chaussée")
    elif ground == "preferAbove":
        prefer(above, "Étage supérieur au rez-de-chaussée")

    furnishing = criteria["furnishing"]
    actual = row.get("furnishing")
    if furnishing == "preferUnfurnished":
        prefer(actual == "unfurnished" if actual in FURNISHINGS else None, "Logement non meublé de préférence")
    elif furnishing != "any":
        require(actual == furnishing if actual in FURNISHINGS else None, "Logement " + FURNISHINGS[furnishing],
                FURNISHINGS.get(actual, "à confirmer"))
    parking = criteria["parking"]
    if parking != "any":
        actual = row.get("garage")
        if actual not in (*PARKING, "none") or (actual == "garage" and parking == "closed"):
            satisfied = None
        else:
            order = {"none": 0, "space": 1, "garage": 2, "closed": 3}
            satisfied = order[actual] >= order[parking]
        require(satisfied, "Stationnement requis : " + PARKING[parking],
                PARKING.get(actual, "absent" if actual == "none" else "à confirmer"))
    # A place is sufficient for this profile. Its width cannot be inferred from garage dimensions.
    apply_dimensions = parking != "space" or row.get("garage") in ("garage", "closed")
    dimensions = [(criteria[key], field, label) for key, field, label in GARAGE_DIMENSIONS
                  if apply_dimensions and criteria[key] is not None]
    for index, (minimum, field, label) in enumerate(dimensions):
        observed = row.get(field)
        if row.get("garage") in ("none", "space"):
            fits, detail = False, "aucun garage signalé pour ce stationnement"
        elif valid_measurement(observed):
            fits, detail = observed >= minimum, f"{observed:g} m annoncés"
        else:
            fits, detail = None, "mesure à demander"
        if index == 0:
            detail += ". Manœuvre et pente à vérifier en visite."
        require(fits, f"{label} ≥ {minimum:g} m", detail)
    if criteria["maxDpe"]:
        dpe = row.get("dpe")
        documented = isinstance(dpe, str) and dpe.upper() in tuple("ABCDEFG")
        require(dpe.upper() <= criteria["maxDpe"] if documented else None, "DPE maximal " + criteria["maxDpe"],
                f"classe {dpe.upper()}" if documented else "à confirmer")
    elevator_floor = criteria["elevatorFromFloor"]
    if elevator_floor is not None:
        lift = row.get("elevator")
        if _number(floor) and floor < elevator_floor:
            require(True, f"Ascenseur à partir de l’étage {elevator_floor}", "logement situé en dessous du seuil")
        else:
            satisfies = True if lift is True else False if lift is False and _number(floor) else None
            require(satisfies, f"Ascenseur à partir de l’étage {elevator_floor}")
    period = criteria["leasePeriod"]
    lease_conflict = False
    if period != "any":
        actual = row.get("leasePeriod")
        label = "Période recherchée · " + PERIOD_LABELS[period]
        if actual == "limited" and period in ("temporary", "seasonal"):
            satisfies = None
        else:
            satisfies = actual == period if actual in PERIOD_LABELS else None
        detail = PERIOD_LABELS.get(actual, "durée du bail à confirmer")
        if period == "annual" and row.get("secondaryOnly") is True:
            satisfies, detail = False, "location réservée à une résidence secondaire"
        require(satisfies, label, detail)
        lease_conflict = satisfies is False
    if criteria["moveInBy"]:
        available = iso_day(row.get("availableFrom"))
        require(available <= criteria["moveInBy"] if available else None,
                "Entrée au plus tard le " + criteria["moveInBy"],
                "disponible à partir du " + available if available else "date d’entrée à confirmer")
    amenities = row.get("amenities")
    commute_limit = criteria["maxCommuteMinutes"]
    if commute_limit is not None:
        minutes = row.get("commuteMinutes")
        known_duration = type(minutes) is int and 0 <= minutes <= 1440
        require(minutes <= commute_limit if known_duration else None, f"Trajet maximal de {commute_limit} min",
                f"{minutes} min déclarées" if known_duration else "durée à confirmer")
    condition = criteria["condition"]
    if condition != "any":
        actual = row.get("condition")
        satisfies = actual == "renovated" or (condition == "good" and actual == "good")
        require(satisfies if isinstance(actual, str) and actual in CONDITIONS else None,
                "État minimal · " + CONDITIONS[condition], CONDITIONS.get(actual, "état à confirmer"))
    for key in criteria["requiredAmenities"]:
        require(amenities.get(key) if isinstance(amenities, dict) else None, AMENITY_LABELS[key])
    for key in criteria["amenities"]:
        if key in criteria["requiredAmenities"]:
            continue
        prefer(amenities.get(key) if isinstance(amenities, dict) else None, AMENITY_LABELS[key])
    status = "excluded" if conflicts else "review" if missing else "candidate"
    return dict(status=status, matched=matched, missing=missing, conflicts=conflicts,
                preferences=preferences, preferenceHits=hits, preferenceKnown=known,
                budget=budget, leaseConflict=lease_conflict, requirementCount=len(matched) + len(missing) + len(conflicts) - 1)
