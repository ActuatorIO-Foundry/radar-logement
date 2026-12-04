"""Public listings from the current Crous campaign, for non-commercial student housing searches."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import re
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urljoin, urlsplit

from .. import localities, preferences
from ..identity import normalize_url
from ..sources import CROUS, town_label

if TYPE_CHECKING:
    from ..discover import Page

DOMAIN = CROUS.domain
CATALOGUE_URL = f"https://{DOMAIN}/sitemap"
DETAIL = CROUS.detail
_SEARCH = re.compile(r"/tools/[0-9]+/search/?$")
_STUDENT_ACCESS = ContextVar("student_housing_access", default=False)


@contextmanager
def student_access(enabled: bool) -> Iterator[None]:
    token = _STUDENT_ACCESS.set(enabled is True)
    try:
        yield
    finally:
        _STUDENT_ACCESS.reset(token)


def is_source(url: str) -> bool:
    try:
        return urlsplit(url).hostname == DOMAIN
    except (TypeError, ValueError):
        return False


def request_permitted(url: str) -> bool:
    if not _STUDENT_ACCESS.get() or not is_source(url):
        return False
    parts = urlsplit(url)
    if _SEARCH.fullmatch(parts.path):
        return not parts.query or bool(re.fullmatch(r"page=[1-9][0-9]*", parts.query))
    return not parts.query and (parts.path in {"/sitemap", "/robots.txt"} or bool(re.fullmatch(DETAIL, parts.path)))


def _place(address: str) -> dict | None:
    match = re.search(r"\b(\d{5})\s+([^\d]+?(?:\s+\d{1,2})?)\s*$", address)
    if not match:
        return None
    postcode, name = match.groups()
    name = re.sub(r"\s+cedex.*$", "", name, flags=re.I).strip()
    # Paris, Lyon and Marseille have selectable municipal districts.
    if name.casefold() in {"paris", "lyon", "marseille"}:
        district = localities.by_name(f"{name} {int(postcode[-2:])}")
        if len(district) == 1 and postcode in district[0]["postcodes"]:
            return district[0]
    places = [place for place in localities.by_name(name) if postcode in place["postcodes"]]
    if len(places) == 1:
        return places[0]
    return None


def card_city(label: str) -> str | None:
    if re.fullmatch(r"\d{5}\s+.+", label):
        place = _place(label)
        if place:
            return town_label(place)
    return None


def _address_after(words: list[str], start: int) -> dict | None:
    # Some pages split the street, postcode and town into separate text nodes.
    for size in (1, 2, 3):
        place = _place(" ".join(words[start:start + size]))
        if place:
            return place
    return None


def catalogue_links(url: str, page: Page, details: list[tuple[str, str]], following: list[str],
                    denied: set[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Navigation is limited to the public campaign links and its advertised page count."""
    parts = urlsplit(url)
    if parts.path == "/sitemap":
        campaigns = []
        for href, _label, _rel in page.links:
            try:
                target = urljoin(url, href)
                route = urlsplit(target)
            except ValueError:
                continue
            if (route.scheme == "https" and route.netloc == DOMAIN and _SEARCH.fullmatch(route.path)
                    and not route.query and normalize_url(target) not in denied):
                campaigns.append(target)
        return [], list(dict.fromkeys(campaigns))

    if not _SEARCH.fullmatch(parts.path):
        return [], []
    # The publisher puts the page count in the document title even if its navigation is rendered by JS.
    title = " ".join(page.title_bits)
    counts = re.search(r"\bpage\s+(\d+)\s+sur\s+(\d+)\b", title, re.I)
    next_pages = [link for link in following if urlsplit(link).path == parts.path]
    if counts:
        current = int(counts[1])
        requested = parse_qs(parts.query).get("page", ["1"])
        if requested == [str(current)] and current < int(counts[2]):
            target = f"https://{DOMAIN}{parts.path}?page={current + 1}"
            if normalize_url(target) not in denied:
                next_pages.append(target)
    # A card contains its own address directly after its heading. If a card cannot
    # be located with confidence, keep its URL for normal inspection.
    labelled = []
    position = 0
    for target, label in details:
        try:
            index = page.words.index(label, position)
        except ValueError:
            labelled.append((target, label))
            continue
        position = index + 1
        place = _address_after(page.words, position)
        # Exact localities, including homonyms, can then be filtered before a detail fetch.
        labelled.append((target, (place["postcodes"][0] + " " + place["name"]) if place else label))
    return labelled, list(dict.fromkeys(next_pages))


def _single_amount(section: str, symbol: str) -> float | None:
    # Ranges and different rates (couple / single) must not be presented as one exact figure.
    if re.search(r"\bde\s+\d|\bà\s+\d", section, re.I):
        return None
    values = re.findall(r"(?<![\d.,-])(\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?)\s*" + symbol, section)
    amounts = {float("".join(value.split()).replace(",", ".")) for value in values}
    if len(amounts) == 1:
        amount = amounts.pop()
        if 0 < amount < 10_000_000:
            return amount
    return None


def parse_detail(page: Page, row: dict, town_label: Callable[[dict], str]) -> dict:
    words = page.words
    title = " ".join(page.headings[0]) if page.headings else ""
    section = next((i for i, word in enumerate(words) if "caractéristiques du logement" in word.casefold()), None)
    if section is None or not title:
        return dict(row, reason="Caractéristiques de l’offre étudiante introuvables.")
    header = words[:section]
    place = next((place for i in range(len(header)) if (place := _address_after(header, i))), None)
    body = " ".join(words[section:])
    rent = re.search(r"\bLoyer\s*:\s*(.+?)(?=\b(?:Avance|Équipements|Lits|Description|Accessibilité)\b|$)", body, re.I)
    size = re.search(r"\bSuperficie\s*:\s*(.+?)(?=\b(?:Type|Loyer|Avance|Équipements)\b|$)", body, re.I)
    if not rent or not place:
        return dict(row, reason="Loyer ou commune de la fiche étudiante non identifiables.")
    price = _single_amount(rent[1], "€")
    area = _single_amount(size[1], r"m(?:²|2)") if size else None
    if not re.search(r"\d\s*€", rent[1]):
        return dict(row, reason="Le logement étudiant ne présente pas de tarif identifiable.")
    equipment = re.search(r"\bÉquipements?\s*:\s*(.+?)(?=\b(?:Lits|Description|Accessibilité)\b|$)", body, re.I)
    amenities = preferences.facts_from_text(equipment[1])["amenities"] if equipment else {}
    # Keep a short title, factual fields and source attribution. Contact details,
    # images and general information about other units in the residence are omitted.
    return dict(row, title=title[:350], city=town_label(place), price=price, area=area, amenities=amenities,
                text="Logement étudiant en résidence Crous.", outcome="active",
                reason="Fiche étudiante publiée. Éligibilité et disponibilité à confirmer auprès du Crous.")
