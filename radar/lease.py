"""Extract advertised lease conditions separately from the publication date and rent."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

PERIOD_LABELS = {
    "annual": "À l’année / longue durée",
    "temporary": "Location temporaire",
    "seasonal": "Location saisonnière",
    "limited": "Durée limitée, type de bail à confirmer",
}

_MONTHS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()
_MONTH = r"(?:" + "|".join(_MONTHS) + ")"
_DAY = r"(?:(?:0?[1-9]|[12]\d|3[01])(?:er)?)"
_ISO = r"(?:\d{4}-\d{2}-\d{2})"
_NUMERIC = r"(?:\d{1,2}[/-]\d{1,2}(?:[/-]\d{4})?)"
_BOUND = rf"(?:{_ISO}|{_NUMERIC}|(?:(?:debut |mi[- ]|fin )?(?:{_DAY} )?{_MONTH}(?: \d{{4}})?))"
_RANGE = rf"(?:(?:du|de|d[ '])\s*)?{_BOUND}\s*(?: a | au | jusqu[ '](?:a|au) |[-–—])\s*(?:la )?{_BOUND}"
_LIMIT = rf"(?:disponible|libre|(?:location|bail) (?:possible |consenti )?|a louer|loue[e]?)\s*(?:uniquement |seulement )?jusqu[ '](?:a|au)\s+(?:la )?{_BOUND}"
# Only lease/occupancy terms are evidence. Monthly rent, move-in or publication dates alone are not.
_MATCH = {
    "seasonal": re.compile(r"\b(?:locations? (?:uniquement |exclusivement )?(?:saisonnieres?|(?:de )?vacances|touristiques?)|"
                           r"(?:bail|logement|studio) saisonnier|(?:uniquement|exclusivement) saisonni(?:er|ere)|"
                           r"(?:location|disponible|loue[e]?) (?:uniquement )?(?:hors saison|en saison estivale)|"
                           r"meuble de tourisme|(?:prix|tarif|loyer|location|loue[e]?) (?:par |a la )(?:semaine|nuitee)|"
                           r"(?:a louer|location|loue[e]?) (?:pour |pendant )(?:la saison (?:estivale|hivernale)|les vacances)|"
                           r"(?:location |sejour )?a la (?:nuit(?:ee)?|semaine))\b"),
    "temporary": re.compile(r"\b(?:bail (?:de )?mobilite|(?:bail|location) (?:reserve[e]? (?:aux |a un )?)?etudiant[e]?s?|"
                            r"(?:annee|periode) (?:universitaire|scolaire) uniquement|"
                            r"(?:location|bail|sejour) (?:meuble[e]? )?(?:de |a )?(?:courte|moyenne) duree|"
                            r"(?:location|bail|logement) temporaire|"
                            r"(?:bail|location) (?:d[ ']|de |pour |limite[e]? a |d une duree de )?(?:[1-9]|10|11|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix) mois|"
                            r"(?:location |sejour |bail |duree )(?:(?:d une duree |de |d |pour ){0,3})(?:\d{1,2}|une?) (?:a \d{1,2} )?semaines?|"
                            r"(?:bail|contrat) (?:[^.!?;]{0,28}? )?(?:non renouvelable|sans reconduction))\b"),
    "limited": re.compile(rf"\b(?:{_RANGE}|{_LIMIT})\b"),
    "annual": re.compile(r"\b(?:"
                         r"(?:location|louer|loue[e]?|disponible|bail|logement|appartement|maison|studio) "
                         r"(?:(?:uniquement|exclusivement|vide|meuble[e]?) )?(?:a l annee|toute l annee|longue duree|annuel(?:le)?)|"
                         r"(?:location (?:de |en )?|bail (?:de |pour )?)longue duree|"
                         r"(?:bail|location) (?:(?:nue?|vide|meublee?) )?(?:d[ ']|de |pour )?(?:(?:3|6|trois|six) ans|(?:36|72) mois)|"
                         r"bail (?:meuble )?(?:d[ ']|de )?(?:un an|1 an|12 mois) (?:tacitement renouvelable|renouvelable|reconductible|avec tacite reconduction)|"
                         r"bail (?:de location )?d habitation|(?:bail|location) (?:de |pour |en )?residence principale|"
                         r"residence principale(?: uniquement)?"
                         r")\b"),
}
_NEGATED = re.compile(r"\b(?:pas|sans|aucun[e]?|ni|hors|impossible|interdit[e]?|non)(?: (?:de|d|la|le|l|en|pour|location|bail|possibilite)){0,4} $")
_REJECTED = re.compile(r"^\s*(?:[:=]\s*)?(?:impossible|interdit[e]?|non autorise[e]?|exclu[e]?|refuse[e]?|non\b)")
_UNCERTAIN = re.compile(r"^\s*(?:\?|a confirmer|envisageable|possible sur demande|a negocier|sur demande)")
_SECONDARY = re.compile(r"\b(?:(?:uniquement|exclusivement|seulement) (?:en |pour )(?:la )?residence secondaire|"
                        r"residence secondaire (?:uniquement|exclusivement|seulement)|"
                        r"(?:bail|location) (?:de |en )?residence secondaire(?! (?:et|ou) ))\b")
_OCCUPANCY = re.compile(r"\b(?:bail|location|louee?|louer|disponible|libre|disponibilite|occupation|sejour|logement|appartement|studio|maison|uniquement)\b")
_UNRELATED = re.compile(r"\b(?:travaux|visites?|permanences?|chauffage|piscine|dpe|factures?|consommation|tarifs?|charges?|"
                        r"syndic|concierge|agence|dossiers?|depenses|commerces?|transports?|ouvert(?:e|ure)?s?|ferme[e]?s?|interruption|horaires?)\b")
_EXACT_DATE = rf"(?:{_ISO}|\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{4}}|{_DAY} {_MONTH} \d{{4}})"
_START = re.compile(r"\b(?:disponibilite|disponible|libre|entree dans les lieux|date d entree|debut (?:de|du) bail)"
                    r"\s*[:=]?\s*(?:(?:a (?:partir|compter) (?:du|de)|des le|des|au|du|le|en date du) )?"
                    rf"(?P<value>{_EXACT_DATE}|immediatement|de suite|des maintenant)\b")


def iso_day(value):
    if not isinstance(value, str) or not re.fullmatch(_ISO, value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _normalized(text):
    # Keep one normalized character for each original one, so evidence can be quoted verbatim.
    return "".join(unicodedata.normalize("NFD", ch.lower())[0]
                   if ch not in "'’ʼ" else " " for ch in text)


def _asserted(text, match):
    before, after = text[:match.start()].rstrip(), text[match.end():]
    return (not _NEGATED.search(before + " ") and not _REJECTED.match(after)
            and not _UNCERTAIN.match(after))


def _housing_range(normalized, match):
    # A range hanging on its own (e.g. "BAIL ÉTUDIANT – DE SEPTEMBRE À JUIN")
    # describes occupancy. An open pool, visit window or energy estimate does not.
    preceding = re.split(r"[.;!?]", normalized[:match.start()])[-1].strip()
    if _UNRELATED.search(preceding[-110:]):
        return False
    return (not preceding or preceding.endswith(("-", "–", ":", "—"))
            or _OCCUPANCY.search(preceding[-100:]) is not None
            or normalized[match.start():].startswith(("disponible", "libre", "location", "bail", "a louer", "loue")))


def _occupancy_availability(normalized, match):
    preceding = re.split(r"[.;!?,:]", normalized[:match.start()])[-1]
    return not re.search(r"\b(?:parking|stationnement|box|garage|visite|agence|piscine|dossier|proprietaire)"
                         r"(?: est| sera| egalement| supplementaire| en sous[- ]sol)? $", preceding)


def _parse_start(value, observed_on):
    if value in ("immediatement", "de suite", "des maintenant"):
        return iso_day(observed_on)
    if iso_day(value):
        return value
    numeric = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", value)
    if numeric:
        day, month, year = map(int, numeric.groups())
    else:
        french = re.fullmatch(rf"(\d{{1,2}})(?:er)? ({_MONTH}) (\d{{4}})", value)
        if not french:
            return None
        day, month, year = int(french[1]), _MONTHS.index(french[2]) + 1, int(french[3])
    return iso_day(f"{year:04d}-{month:02d}-{day:02d}")


def listing_facts(row, observed_on=None):
    """Classify a single property's advertised terms. A known restriction wins over generic annual wording."""
    text = row.get("leaseText")
    if text is None:
        description = row.get("text") or (row.get("notes") if row.get("origin") == "manual" else "")
        text = "\n".join(filter(None, (row.get("title"), description)))
    text = unicodedata.normalize("NFC", " ".join(str(text).split()))
    normalized = _normalized(text)
    found = {}
    for period, pattern in _MATCH.items():
        match = next((m for m in pattern.finditer(normalized) if _asserted(normalized, m)
                      and (period != "limited" or _housing_range(normalized, m))
                      and _occupancy_availability(normalized, m)), None)
        if match:
            found[period] = text[match.start():match.end()]
    declared = row.get("leasePeriod")
    if isinstance(declared, str) and declared in PERIOD_LABELS:
        found.setdefault(declared, row.get("leaseEvidence") or "")
    elif row.get("seasonal") is True or row.get("longTerm") is False:
        found.setdefault("limited", "")
    elif row.get("longTerm") is True:
        found.setdefault("annual", "")
    facts = {}
    if row.get("secondaryOnly") is True or any(_asserted(normalized, m) for m in _SECONDARY.finditer(normalized)):
        facts["secondaryOnly"] = True
    if found:
        # Legacy seasonal=True also covered student/mobility leases. Keep its exact subtype unknown.
        period = next(p for p in ("seasonal", "temporary", "limited", "annual") if p in found)
        facts.update(leasePeriod=period, longTerm=period == "annual", seasonal=period != "annual")
        if found[period]:
            facts["leaseEvidence"] = found[period]
    dates = {_parse_start(m["value"], observed_on) for m in _START.finditer(normalized)
             if _asserted(normalized, m) and _occupancy_availability(normalized, m)}
    dates.discard(None)
    explicit = iso_day(row.get("availableFrom"))
    if explicit:
        dates.add(explicit)
    if len(dates) == 1:
        facts["availableFrom"] = dates.pop()
    return facts
