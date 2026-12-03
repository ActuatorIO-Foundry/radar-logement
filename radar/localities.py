"""Offline lookups in the French administrative gazetteer, including PLM districts."""
from __future__ import annotations

import gzip
import json
import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

MAX_RADIUS_KM = 50
_DATA_FILE = Path(__file__).with_name("data") / "communes.json.gz"
_EARTH_RADIUS_KM = 6371.0088

# Selection shortcuts for the Var. Each group can be edited before applying it.
_SECTORS = {
    "Littoral ouest": ("83112", "83009", "83123", "83090", "83129"),
    "Villages du Beausset": ("83016", "83035", "83027", "83053", "83127"),
    "Autour de Toulon": ("83137", "83103", "83090", "83126", "83153", "83144", "83062"),
    "Hyères et son littoral": ("83069", "83047", "83034", "83098", "83071"),
    "Vallée du Gapeau et environs": ("83054", "83130", "83131", "83132", "83017", "83049", "83091"),
}


def sectors():
    return [{'name': name, 'communes': [get(code) for code in codes]} for name, codes in _SECTORS.items()]


def _normalize(value):
    text = unicodedata.normalize("NFKD", value.casefold().replace("œ", "oe").replace("æ", "ae"))
    tokens = re.findall(r"[a-z0-9]+", "".join(char for char in text if not unicodedata.combining(char)))
    return " ".join({"st": "saint", "ste": "sainte"}.get(token, token) for token in tokens)


@dataclass(frozen=True, slots=True)
class _Place:
    code: str
    name: str
    department: str
    postcodes: tuple
    lon: float
    lat: float
    population: int
    parent: str | None
    key: str
    words: tuple

    def public(self):
        return {"code": self.code, "name": self.name, "department": self.department,
                "postcodes": list(self.postcodes), "lat": self.lat, "lon": self.lon,
                "parentCode": self.parent}


@lru_cache(maxsize=1)
def _load():
    places, names = {}, defaultdict(list)
    with gzip.open(_DATA_FILE, "rt", encoding="utf-8") as file:
        for code, official, dept, postcodes, lon, lat, population, parent in json.load(file):
            name = re.sub(r" (\d+)(?:er|e) Arrondissement$", r" \1", official) if parent else official
            key = _normalize(name)
            place = _Place(code, name, dept, tuple(postcodes), lon, lat, population or 0, parent,
                           key, tuple(key.split()))
            places[code] = place
            for alias in {key, _normalize(official)}:
                names[alias].append(place)
    return places, names


def get(code):
    """Look up one exact INSEE code, keeping leading zeros and Corsican letters."""
    place = _load()[0].get(code.upper()) if isinstance(code, str) else None
    return place.public() if place else None


def by_name(name):
    """Return all exact normalized matches; many different municipalities share names."""
    if not isinstance(name, str) or not name.strip():
        return []
    return [p.public() for p in _load()[1].get(_normalize(name), ())]


def _rank(place, query, words):
    if query == place.code.lower() or query == place.key:
        return 0
    if query in place.postcodes:
        return 1 if place.parent else 2
    if query == place.department.lower():
        return 3
    if place.key.startswith(query):
        return 5 if place.parent else 4
    if all(any(word.startswith(part) for word in place.words)
           or part == place.department.lower() or part in place.postcodes for part in words):
        return 6
    if (query.isdigit() or query.startswith(("2a", "2b"))) and (
            place.code.lower().startswith(query) or any(cp.startswith(query) for cp in place.postcodes)):
        return 7
    return None


@lru_cache(maxsize=128)
def _search_codes(query, limit):
    places, names = _load()
    canonical = names.get(query)
    if canonical and canonical[0].parent and len(canonical) == 1:
        query = canonical[0].key
    words = query.split()
    hits = []
    for place in places.values():
        rank = _rank(place, query, words)
        if rank is not None:
            hits.append((rank, -place.population, place.name, place.code))
    return tuple(item[-1] for item in sorted(hits)[:limit])


def search(query, limit=20):
    """Autocomplete by name, INSEE code, postcode, or department. No network access."""
    if not isinstance(query, str) or len(query) > 160:
        return []
    query = _normalize(query)
    if len(query) < 2:
        return []
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Le nombre de suggestions doit être compris entre 1 et 100.")
    return [get(code) for code in _search_codes(query, limit)]


def _km(first, other):
    dy = math.radians(other.lat - first.lat)
    dx = math.radians(other.lon - first.lon)
    chord = math.sin(dy / 2) ** 2 + (
        math.cos(math.radians(first.lat)) * math.cos(math.radians(other.lat)) * math.sin(dx / 2) ** 2)
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(min(1, chord)))


@lru_cache(maxsize=64)
def _distances(code, radius):
    places = _load()[0]
    target = places[code]
    result = [(0.0, code)]
    if radius > 0:
        latitude_limit = math.degrees(radius / _EARTH_RADIUS_KM)
        for place in places.values():
            if place.parent or place.code == code or abs(place.lat - target.lat) > latitude_limit:
                continue
            distance = _km(target, place)
            if distance <= radius:
                result.append((distance, place.code))
    result.sort(key=lambda hit: (hit[0], hit[1] != code, places[hit[1]].name, hit[1]))
    return tuple(result)


def within(code, radius_km):
    """List full municipalities within this centre-to-centre distance; always include the selected anchor."""
    if type(radius_km) not in (int, float) or not 0 <= radius_km <= MAX_RADIUS_KM:
        raise ValueError(f"Indiquez un rayon entre 0 et {MAX_RADIUS_KM} km.")
    if not isinstance(code, str) or code.upper() not in _load()[0]:
        raise ValueError("Le code INSEE du centre est inconnu.")
    return [{**get(result_code), "distanceKm": round(distance, 2)}
            for distance, result_code in _distances(code.upper(), radius_km)]
