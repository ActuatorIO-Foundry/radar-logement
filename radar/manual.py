"""Save a user's observations about a public listing without visiting the source."""
import hashlib
import ipaddress
import json
import math
import re
from urllib.parse import urlsplit

from . import pipeline
from .photos import read_photo
from .lease import PERIOD_LABELS, iso_day
from .preferences import AMENITY_LABELS, PROPERTY_TYPES
from .sources import city_name
from .store import encode, now

GARAGE_MEASURES = {"garageLength": "la longueur intérieure du garage",
                  "garageWidth": "la largeur intérieure du garage",
                  "garageDoorWidth": "la largeur utile de la porte du garage"}
FIELDS = {"title", "city", "url", "price", "priceBasis", "area", "bedrooms", "floor", "propertyType", "rooms", "amenities",
          "photoData", "photoAuthorized", "garage", "charges", "parkingIncluded", "garageExtra", "commuteMinutes", "monthlyTravel", "condition", "lease", "availableFrom", "text", "dpe", "furnishing", "elevator", *GARAGE_MEASURES}


def _text(payload, key, label, maximum, required=False):
    value = payload.get(key, "")
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise ValueError(f"{label} : indique un texte de {1 if required else 0} à {maximum} caractères.")
    if any((ord(c) < 32 and c not in "\n\r\t") or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError(f"{label} : le texte contient un caractère non pris en charge.")
    return value.strip()


def _public_link(payload):
    url = _text(payload, "url", "Lien de l’annonce", 2048, required=True)
    message = "Indique le lien public HTTP ou HTTPS de l’annonce, sans identifiants."
    if "\\" in url or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError(message)
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        if not host or parts.username is not None or parts.password is not None or not pipeline.normalize_url(url):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            labels = host.split(".")
            if (len(labels) < 2 or labels[-1] in {"localhost", "local", "internal"} or
                    not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1]) or
                    any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                        for label in labels)):
                raise ValueError
        else:
            if not address.is_global:
                raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError(message) from None
    return url, host


def _number(payload, key, label, *, integer=False, minimum=None, maximum=None):
    value = payload.get(key)
    if value is None:
        return None
    if (type(value) not in (int, float) or abs(value) > 10**15 or not math.isfinite(value) or
            (integer and value != int(value)) or (minimum is not None and value < minimum)
            or (maximum is not None and value > maximum)):
        raise ValueError(f"Vérifie la valeur indiquée pour {label}.")
    return int(value) if integer else value


def _choice(payload, key, allowed):
    value = payload.get(key, "unknown")
    if value is None or value == "unknown":
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"Valeur non reconnue pour le champ {key}.")
    return value


def _listing(payload):
    if not isinstance(payload, dict) or set(payload) - FIELDS:
        raise ValueError("Champs de saisie non reconnus.")
    title = _text(payload, "title", "Titre", 200, required=True)
    city = city_name(payload.get("city"))
    url, host = _public_link(payload)
    price = _number(payload, "price", "le loyer", minimum=0.01)
    basis = _choice(payload, "priceBasis", ("CC", "HC"))
    if price is None and basis:
        raise ValueError("Indique un montant pour préciser le type de loyer.")
    text = _text(payload, "text", "Description", 5000)
    furnishing = _choice(payload, "furnishing", ("furnished", "unfurnished"))
    elevator = payload.get("elevator")
    if elevator is not None and type(elevator) is not bool:
        raise ValueError("Vérifie le champ ascenseur.")
    amenities = payload.get("amenities", {})
    if not isinstance(amenities, dict) or any(
        name not in AMENITY_LABELS or type(value) is not bool for name, value in amenities.items()
    ):
        raise ValueError("Vérifie les équipements renseignés.")
    lease = _choice(payload, "lease", ("longTerm", *PERIOD_LABELS))
    if lease == "longTerm":
        lease = "annual"
    available = payload.get("availableFrom")
    if available is not None and not iso_day(available):
        raise ValueError("Indique une date de disponibilité valide au format AAAA-MM-JJ.")
    parking_included = payload.get("parkingIncluded")
    if parking_included is not None and type(parking_included) is not bool:
        raise ValueError("Indique si le stationnement est compris dans le loyer.")
    extra = _number(payload, "garageExtra", "le supplément de stationnement", minimum=0)
    if parking_included is True and extra:
        raise ValueError("Un stationnement inclus ne peut pas avoir de supplément.")
    charges = _number(payload, "charges", "les charges mensuelles", minimum=0)
    if charges is not None and basis == "CC" and charges > price:
        raise ValueError("Les charges ne peuvent pas dépasser le loyer charges comprises.")
    date = now()
    row = {
        "id": "manual-" + hashlib.sha256(pipeline.normalize_url(url).encode()).hexdigest()[:24],
        "url": url, "source": host, "city": city, "title": title, "origin": "manual",
        "verification": "manual", "verificationNote": "Saisie personnelle. Publication et disponibilité à confirmer.",
        "firstSeenAt": date, "addedAt": date, "notes": text, "listedPrice": price,
        "price": price if basis == "CC" else None, "priceBasis": basis, "charges": charges,
        "condition": _choice(payload, "condition", ("needsWork", "good", "renovated")),
        "commuteMinutes": _number(payload, "commuteMinutes", "le trajet", minimum=0, maximum=1440, integer=True),
        "monthlyTravel": _number(payload, "monthlyTravel", "les déplacements mensuels", minimum=0, maximum=1_000_000),
        "parkingIncluded": parking_included, "garageExtra": extra,
        "propertyType": _choice(payload, "propertyType", PROPERTY_TYPES),
        "rooms": _number(payload, "rooms", "les pièces principales", minimum=1, maximum=100, integer=True),
        "amenities": amenities,
        "area": _number(payload, "area", "la surface", minimum=0.01),
        "bedrooms": _number(payload, "bedrooms", "les chambres", minimum=0, integer=True),
        "floor": _number(payload, "floor", "l’étage", integer=True),
        "garage": _choice(payload, "garage", ("none", "space", "garage", "closed")) or "unknown",
        "leasePeriod": lease, "availableFrom": available, "longTerm": None, "seasonal": None,
        "dpe": _choice(payload, "dpe", tuple("ABCDEFG")), "elevator": elevator, "furnishing": furnishing,
    }
    for key, label in GARAGE_MEASURES.items():
        row[key] = _number(payload, key, label, minimum=0.1, maximum=30)
    row.update(pipeline.fresh_facts({**row, "text": text}, observed_on=date[:10]))
    return row


def add_manual(store, payload):
    """Return (listing, created); keep existing listings, aliases and visit notes intact."""
    row = _listing(payload)
    photo = read_photo(payload)
    key = pipeline.normalize_url(row["url"])
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        duplicate = None
        for (encoded,) in db.execute("SELECT payload FROM listings"):
            existing = json.loads(encoded)
            if any(pipeline.normalize_url(url) == key for url in pipeline.all_urls(existing)):
                if existing.get("origin") == "live":
                    return existing, False
                duplicate = existing
        if duplicate is not None:
            return duplicate, False
        settings = json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])
        row.update(pipeline.assess_listing(row, settings))
        if photo is not None:
            row["photoUrl"] = "/api/listings/" + row["id"] + "/photo"
        db.execute("INSERT INTO listings(id, payload) VALUES(?, ?)", (row["id"], encode(row)))
        if photo is not None:
            db.execute("INSERT INTO listing_photos(listing_id,jpeg) VALUES(?,?)", (row["id"], photo))
        store.record_listing(db, row)
        return row, True
