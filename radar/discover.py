"""Read current public rental catalogues, then check the individual advertisement."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from html import unescape
from html.parser import HTMLParser
from itertools import zip_longest
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from .public_http import AccessError, ReadDeferred, read_page, safe_url
from . import localities, preferences
from .coverage import direct_catalogue_owners
from .sources import LOCALITIES, catalogues, city_match, city_name, fold, is_detail, publisher, selected_city, town_catalogues, town_label, town_name

MAX_OFFERS = 27
MIN_EXTRA_OFFERS = 10
MAX_PER_CATALOGUE = 8
ZONE_SECONDS = 100
PRICE_PARSER_VERSION = 2
_AMOUNT = r"(?<![\w.,])(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+(?:,\d{1,2})?|\d{1,6}(?:[,.]\d{1,2})?)"
_REFERENCE = re.compile(r"\b(?:r[eé]f(?:[eé]rence)?|mandat)\.?\s*(?:n[°ºo]\s*)?[:#=]?\s*(?:[a-z]+[-/]?)?\d[\w/-]*\b", re.I)
_NON_MONTHLY_UNIT = re.compile(r"\s*(?:(?:charges (?:comprises|incluses)|hors charges|[ch]\.?c\.?)\s*)?"
                               r"(?:/|par\s+|la\s+|à la\s+)\s*(?:m[²2]|semaine|nuit(?:ée)?|jour(?:née)?|an(?:née)?)\b", re.I)
_TYPES = {"apartment", "house", "residence", "singlefamilyresidence", "realestatelisting", "product", "accommodation", "room"}
_GONE = re.compile(r"(?:cette annonce|cette offre|ce bien|ce logement|cet appartement) (?:n est plus (?:disponible|en ligne|diffuse)|a (?:deja )?ete (?:loue|retire|supprime))|annonce (?:expiree|supprimee|desactivee)|ce bien est (?:deja )?loue")
_CHALLENGE = re.compile(r"just a moment|checking your browser|verify (?:that )?you are human|verifiez que vous etes (?:un )?humain|access denied|attention required . cloudflare|confirmez que vous etes humain")
_SKIP = {"script", "style", "svg", "nav", "footer", "noscript", "template", "form"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_RELATED = re.compile(r"(?:simil(?:ar|air)|recommend|recommand|related|suggestion|breadcrumb|fil-ariane|sidebar|footer|navigation|menu|newsletter|cookie|carousel|advertis|contact-agent|agency-description)", re.I)
_AFTER_LISTING = re.compile(
    r"\b(?:biens?|annonces?|logements?|offres?)\s+similaires?\b|\b(?:ces annonces (?:peuvent|pourraient)|"
    r"vous (?:aimerez|pourriez aimer) (?:aussi|également)|découvrez nos autres (?:biens|offres)|"
    r"à propos de (?:cette |l[’'])agence|présentation de l[’']agence|questions fréquentes)", re.I)


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.links, self.jsonld, self.headings, self.words = [], [], [], []
        self.meta = {}
        self.title_bits = []
        self.lease_words, self.lease_jsonld = [], []
        self.main_lease_words = []
        self.lease_heading = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag == "meta" and at.get("content"):
            self.meta[(at.get("property") or at.get("name") or "").lower()] = at["content"]
        if tag == "link" and "next" in (at.get("rel") or "").split() and at.get("href"):
            self.links.append((at["href"], "suivant", "next"))
        if tag not in _VOID:
            inherited = self.stack[-1] if self.stack else {}
            own_heading = [] if tag == "h1" else inherited.get("h1")
            if tag == "h1":
                self.headings.append(own_heading)
            anchor = {"href": at.get("href"), "rel": at.get("rel") or "", "text": []} if tag == "a" else inherited.get("a")
            ld = [] if tag == "script" and "ld+json" in (at.get("type") or "").lower() else inherited.get("ld")
            hidden = inherited.get("hidden") or tag in _SKIP or "hidden" in at or at.get("aria-hidden") == "true"
            ancillary = (inherited.get("ancillary") or tag in {"a", "aside", "nav", "footer", "form"}
                         or at.get("role") in {"navigation", "complementary", "banner", "dialog", "contentinfo"}
                         or _RELATED.search(" ".join(at.get(k) or "" for k in ("id", "class", "data-testid"))))
            main = inherited.get("main") or tag == "main" or at.get("role") == "main"
            primary = main or inherited.get("primary") or at.get("itemprop") == "description"
            if tag == "h1" and self.lease_heading is None and not hidden and not ancillary:
                self.lease_heading = own_heading
            self.stack.append(dict(tag=tag, hidden=hidden, ancillary=ancillary, primary=primary, main=main, h1=own_heading,
                                   a=anchor, ld=ld, title=tag == "title" or inherited.get("title")))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] != tag:
                continue
            for node in self.stack[i:]:
                if node["tag"] == "a" and node["a"]["href"]:
                    a = node["a"]
                    self.links.append((a["href"], " ".join(a["text"]), a["rel"]))
                if node["tag"] == "script" and node["ld"]:
                    try:
                        data = json.loads("".join(node["ld"]))
                        self.jsonld.append(data)
                        if not node["ancillary"]:
                            self.lease_jsonld.append(data)
                    except (ValueError, RecursionError):
                        pass
            del self.stack[i:]
            break

    def handle_data(self, data):
        node = self.stack[-1] if self.stack else {}
        if node.get("ld") is not None:
            node["ld"].append(data)
        if node.get("title"):
            self.title_bits.append(data.strip())
        if node.get("a") and not node.get("hidden"):
            node["a"]["text"].append(data.strip())
        if node.get("hidden") or node.get("title"):
            return
        s = " ".join(data.split())
        if s:
            if node.get("h1") is not None:
                node["h1"].append(s)
            self.words.append(s)
            if not node.get("ancillary") and (node.get("primary") or self.lease_heading is not None):
                self.lease_words.append(s)
                if node.get("main"):
                    self.main_lease_words.append(s)


def nodes(tree, depth=0):
    if depth > 16:
        return
    if isinstance(tree, dict):
        yield tree
        for v in tree.values():
            yield from nodes(v, depth + 1)
    elif isinstance(tree, list):
        for v in tree:
            yield from nodes(v, depth + 1)


def types(node):
    value = node.get("@type", [])
    values = value if isinstance(value, list) else [value]
    return {str(v).split("/")[-1].lower() for v in values}


def clean(value):
    return " ".join(unescape(re.sub(r"<[^>]{1,250}>", " ", str(value or ""))).split())


def number(value):
    if isinstance(value, dict):
        value = value.get("value")
    s = str(value).strip().replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", ".")
    if s.count(".") == 1 and len(s.split(".")[1]) == 3:
        s = s.replace(".", "")
    try:
        n = float(s)
        return n if 0 < n < 10000000 else None
    except (ValueError, OverflowError):
        return None


def integer(value, allow_zero=False):
    if isinstance(value, dict):
        value = value.get("value")
    if re.fullmatch(r"\d{1,2}", str(value)) and (allow_zero or int(value) > 0):
        return int(value)
    return None


_DISTRICT_TEXT = re.compile(r"\b(paris|lyon|marseille) (\d{1,2})(?:er|ere|e|eme)?\b(?! (?:pieces?|chambres?|m2|euros?)\b)")
_DISTRICT_POSTCODES = {"paris": ("750", 20), "lyon": ("690", 9), "marseille": ("130", 16)}


def find_city(text, communes=()):
    hay = " " + fold(text) + " "
    labels = {**LOCALITIES, **{fold(town_name(c)): town_name(c) for c in communes}}
    matches = {}
    for key, city in labels.items():
        if _DISTRICT_TEXT.fullmatch(key):
            continue
        offset = hay.find(f" {key} ")
        if offset >= 0 and not re.search(r"\b(?:proche|proximite|pres|portes|minutes?|km) (?:de|d|du)$", hay[:offset]):
            # Only a postcode adjacent to this place is evidence of its identity.
            postcode = re.search(rf"\b{re.escape(key)} (\d{{5}})\b|\b(\d{{5}}) {re.escape(key)}\b", hay)
            matches[key] = _postcode_town(city, (postcode[1] or postcode[2]) if postcode else '')
    for match in _DISTRICT_TEXT.finditer(hay):
        try:
            district = city_name(f"{match[1]} {match[2]}")
        except ValueError:
            continue
        matches.pop(match[1], None)
        matches[fold(district)] = district
    for name, (prefix, maximum) in _DISTRICT_POSTCODES.items():
        postcode = re.search(rf"\b{name} {prefix}([0-9]{{2}})\b", hay)
        if postcode and 1 <= int(postcode[1]) <= maximum:
            district = f"{name.title()} {int(postcode[1])}"
            matches.pop(name, None)
            matches[fold(district)] = district
    if len(matches) == 1:
        return next(iter(matches.values()))
    return None


def _postcode_town(city, postcode):
    if postcode:
        places = [place for place in localities.by_name(city) if postcode in place['postcodes']]
        if len(places) == 1:
            return town_label(places[0])
    return city


def _locality(address):
    if not isinstance(address, dict):
        return None
    try:
        city = city_name(address.get("addressLocality"))
    except ValueError:
        return None
    code = str(address.get("postalCode") or "")
    if fold(city) in _DISTRICT_POSTCODES:
        prefix, maximum = _DISTRICT_POSTCODES[fold(city)]
        if re.fullmatch(prefix + r"\d{2}", code) and 1 <= int(code[-2:]) <= maximum:
            return f"{city.title()} {int(code[-2:])}"
    return _postcode_town(city, code)


def _text_for(page):
    h1 = clean(" ".join(" ".join(h) for h in page.headings))
    meta_title = clean(page.meta.get("og:title") or " ".join(page.title_bits))
    title = h1 or meta_title
    body = " ".join(page.words)
    if h1 and h1 in body:
        body = body[body.index(h1):]
    body = re.split(r"biens similaires|annonces similaires|ces annonces (?:peuvent|pourraient)|vous (?:aimerez|pourriez aimer) (?:aussi|également)|découvrez nos autres (?:biens|offres)", body, flags=re.I)[0][:9000]
    desc = clean(page.meta.get("og:description") or page.meta.get("description"))
    items = [n for n in nodes(page.jsonld) if types(n) & _TYPES]
    item = next((n for n in items if n.get("floorSize") or n.get("numberOfBedrooms") or n.get("address")), items[0] if items else {})
    if not title:
        title = clean(item.get("name"))
    description = clean(item.get("description")) or desc
    text = " ".join(dict.fromkeys(x for x in (title, description, body) if x))
    return title, description, body, text, item, meta_title


def _lease_text(page, url):
    # Catalogues in JSON-LD ItemList and adjacent recommendations describe other homes.
    # Traverse only the publisher's main entity and the item attached to its own offer.
    def descriptions(tree, depth=0):
        if depth > 16:
            return
        if isinstance(tree, list):
            for entry in tree:
                yield from descriptions(entry, depth + 1)
        if not isinstance(tree, dict):
            return
        entry_types = types(tree)
        if entry_types & {"itemlist", "listitem", "breadcrumblist"}:
            return
        if entry_types & _TYPES and tree.get("description"):
            href = tree.get("url") or tree.get("@id")
            yield (href if isinstance(href, str) else "", clean(tree["description"]))
        for field in ("@graph", "mainEntity", "itemOffered", "offers"):
            if field in tree:
                yield from descriptions(tree[field], depth + 1)

    def identity(value):
        address = urlsplit(value)
        return (address.hostname or "").removeprefix("www."), address.path.rstrip("/")

    matched, unnamed = [], []
    for href, description in descriptions(page.lease_jsonld):
        if not href:
            unnamed.append(description)
        else:
            try:
                if identity(urljoin(url, href)) == identity(url):
                    matched.append(description)
            except ValueError:
                continue
    # Multiple unlabelled, distinct descriptions cannot safely be attributed to this home.
    structured = matched or (unnamed[:1] if len(set(unnamed)) == 1 else [])
    visible = _AFTER_LISTING.split(" ".join(page.main_lease_words or page.lease_words), maxsplit=1)[0]
    heading = " ".join(page.lease_heading or [])
    return "\n".join(dict.fromkeys(part for part in (heading, *structured, visible) if part))[:22000]


def needs_price_recheck(row):
    """Revisit legacy Century 21 outliers without inferring their price from the saved digits."""
    listed = row.get("listedPrice")
    return (row.get("origin") == "live" and row.get("source") == "Century 21"
            and row.get("verification") == "active" and not row.get("priceParserVersion")
            and isinstance(listed, (float, int)) and listed > 20000)


def _euro_value(value):
    if isinstance(value, str) and re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", value):
        value = value.replace(".", "")
    return number(value)


def _price(text, item, page, title):
    # HTML text nodes are joined with spaces. A mandat number directly before a
    # price (e.g. "Réf : 42 960 €") is not a French thousands group.
    text = _REFERENCE.sub(" ", text)
    title = _REFERENCE.sub(" ", title)
    amount = _AMOUNT + r"\s*(?:€|euros?)"
    # Explicit all-inclusive amounts precede base rent and unrelated euro amounts.
    checks = [
        (r"(?:loyer[^€.;]{0,40}charges (?:comprises|incluses)|loyer (?:mensuel )?cc\*?(?:\s*/\s*mois)?)\s*[:=]?\s*" + amount, "CC"),
        (amount + r"\s*(?:(?:/\s*mois|par mois)\s*)?(?:charges (?:comprises|incluses)|c\.?c\.?)\b", "CC"),
        (r"\bloyer(?: mensuel| par mois)?\s*[:=]?\s*" + amount +
         r"(?:\s*(?:/\s*mois|par mois))?\s*[.,;–-]?\s*"
         r"(?:absence de charges?|aucune charge|pas de charges?)(?: locatives?)?\s*"
         r"(?=$|[,.;!?]|dg\b|dépôt de garantie\b)", "CC"),
        (r"(?:loyer (?:mensuel )?hors charges|loyer de base|loyer (?:mensuel )?hc)\s*[:=]?\s*" + amount, "HC"),
        (amount + r"\s*(?:/\s*mois\s*)?(?:hors charges|h\.?c\.?)\b", "HC"),
        (r"(?:loyer (?:mensuel|par mois)|loyer)\s*[:=]?\s*" + amount, None),
        (amount + r"\s*(?:/\s*mois|par mois|mensuel)", None),
    ]
    for pattern, basis in checks:
        for match in re.finditer(pattern, text, re.I):
            if not _NON_MONTHLY_UNIT.match(text, match.end()):
                return _euro_value(match[1]), basis
    for offer in nodes(item.get("offers", [])):
        if offer.get("priceCurrency", "EUR") == "EUR" and _euro_value(offer.get("price")):
            return _euro_value(offer["price"]), None
    if page.meta.get("product:price:currency", "EUR") == "EUR" and _euro_value(page.meta.get("product:price:amount")):
        return _euro_value(page.meta["product:price:amount"]), None
    for match in re.finditer(amount, title):
        if not _NON_MONTHLY_UNIT.match(title, match.end()):
            return _euro_value(match[1]), None
    return None, None


def _parking(text):
    # A cave/parking in a "garage collectif" is not a private locked box.
    negative = r"\b(?:sans|pas de|aucun) (?:garage|box)(?: ni (?:parking|stationnement))?\b"
    negatives = re.search(negative, text)
    positive = re.sub(negative, " ", text)
    positive = re.sub(r"(?:possibilite|option|supplement|a proximite).{0,38}?\b(?:box|garage)\b|\b(?:garage|box) (?:ferme )?(?:en (?:sus|option|supplement)|a louer (?:separement|en sus))\b", " ", positive)
    if re.search(r"\b(?:box|garage)\s+(?:(?:individuel|privatif)\s+)?ferme\b|\bbox (?:individuel|privatif)\b", positive):
        return "closed"
    if re.search(r"\bgarage (?:collectif|commun)\b|\bplace (?:de |dans (?:un|le) )?garage\b", positive):
        return "space"
    if re.search(r"\b(?:garage|box)\b", positive):
        return "garage"
    if re.search(r"\b(?:sans|aucune?|pas de) (?:place(?:s)? de )?(?:stationnement|parking)\b|\bstationnement(?:s)? (?:public|dans la rue)", text):
        return "none"
    if re.search(r"\b(?:place de (?:parking|stationnement)|parking (?:privatif|prive|en sous sol|en sous terrain)|stationnement privatif)\b", positive):
        return "space"
    return "none" if negatives and " ni " in negatives[0] else "unknown"


def _floor(item, text):
    structured = integer(item.get("floorLevel"), allow_zero=True)
    if structured is not None:
        return structured
    if re.search(r"\betage (?:rdc|r d c|rez de (?:chaussee|jardin))\b", text):
        return 0
    m = re.search(r"(?<!d )\betage\s+(\d{1,2})\b|\b(\d{1,2})\s*(?:er|ere|e|eme|nd|de|ieme)?\s+(?:et (?:le )?dernier )?etage\b", text)
    if m:
        return int(m[1] or m[2])
    # Floors of a basement box, cave or cellier say nothing about the apartment's floor.
    dwelling_text = re.sub(r"\b(?:garage|box|cellier|cave|parking|local velo)\s+(?:(?:est|situee?|se trouve)\s+){0,2}(?:en|au|du) (?:rdc|r d c|rez de (?:chaussee|jardin))\b", "", text)
    if re.search(r"\b(?:au|en|situe en|appartement|logement|t[1-9]|f[1-9]) (?:rdc|r d c|rez de (?:chaussee|jardin))\b", dwelling_text):
        return 0
    if re.search(r"\b(?:au |situe au )?premier (?:et dernier )?etage\b", text):
        return 1
    return None


def base(url):
    p = publisher(url)
    return dict(url=url, source=p.name if p else None, title="", text="", city=None, price=None, price_basis=None, area=None, bedrooms=None, floor=None, garage="unknown", outcome="unverified", reason="")


def parse_listing(url, html, *, communes=()):
    row = base(url)
    page = Page(html)
    title, description, body, text, item, meta_title = _text_for(page)
    row["title"] = title[:350]
    # Inspect the primary heading/description; do not infer availability from a challenge or catalogue.
    if _CHALLENGE.search(fold(title + " " + body[:380])):
        return dict(row, outcome="blocked", siteError=True, reason="Page de contrôle d’accès.")
    availability_text = fold(title + " " + description + " " + body[:1700])
    if (re.search(r"\bdeja louee?\b$", fold(title)) or _GONE.search(availability_text)
            or re.search(r"\bannonce (?:actuellement )?en pause\b", availability_text)):
        return dict(row, outcome="unavailable", reason="Le site signale que cette annonce est indisponible.")
    if not is_detail(url):
        return dict(row, reason="La destination n’est pas une fiche individuelle reconnue.")
    if not (body or description or item):
        return dict(row, siteError=True, reason="Le contenu de la fiche est illisible ou vide.")
    address = item.get("address")
    city = _locality(address)
    chosen = {fold(c): c for c in communes}
    if not city or city_match(city, chosen) is None:
        # Descriptions often mention neighbouring towns and agency addresses.
        # Only titles, the detail path and a town next to its postcode locate a lot.
        nearby = re.findall(r"(?:[\wÀ-ÿ’'-]+[\s-]+){0,4}[\wÀ-ÿ’'-]+\s*[(-]?\s*\b\d{5}\b", body[:1500])
        for clue in (title.split("|")[0], meta_title.split("|")[0], unquote(urlsplit(url).path), *nearby):
            candidate = find_city(clue, communes)
            if candidate and (not city or fold(town_name(candidate)) == fold(town_name(city))):
                city = candidate
                if city_match(city, chosen) is not None:
                    break
    normalized = fold(text.replace("(s)", "s"))
    price, basis = _price(text, item, page, meta_title + " " + title)
    dwelling_types = types(item)
    house = bool(dwelling_types & {"house", "singlefamilyresidence"})
    apartment = "apartment" in dwelling_types
    property_type = ("house" if house else "apartment") if house != apartment else None
    rooms = integer(item.get("numberOfRooms"))
    size = item.get("floorSize")
    metric = not isinstance(size, dict) or size.get("unitCode", "MTK") in ("MTK", "m²", "m2")
    area = number(size) if metric else None
    if area is None:
        square_metres = r"(\d{1,3}(?:[.,]\d{1,2})?)\s*m(?:²|2)(?![a-z])"
        measured = re.search(r"\bsurface(?: habitable| carrez)?\s*[:=]?\s*" + square_metres, text, re.I)
        if not measured:
            measured = re.search(square_metres, title + " " + meta_title.split("|")[0], re.I)
        if not measured:
            measured = re.search(r"\b(?:appartement|maison|logement|studio|duplex|t[1-9]|f[1-9])(?:\s+(?:de|d.environ|d.une surface de|meublé|rénové))?\s+" + square_metres, text, re.I)
        if measured:
            area = number(measured[1])
    bedrooms = integer(item.get("numberOfBedrooms"), allow_zero=True)
    if bedrooms is None:
        bedrooms = preferences.advertised_bedrooms(normalized)
    floor = _floor(item, normalized)
    is_rent = re.search(r"\b(?:location|louer|loyer|rent|locataire)\b", fold(urlsplit(url).path + " " + text[:2200]))
    lease_text = _lease_text(page, url)
    if publisher(url).rental_title_required:
        # These agencies share a numeric URL format for sales, garages and holiday lets.
        # Navigation and investment descriptions can mention a rent on all three.
        heading_text = " ".join(page.title_bits) + " " + meta_title + " " + title
        headline = fold(heading_text)
        is_rent = (re.search(r"\b(?:locations?|louer)\b", headline)
                   and re.search(r"\b(?:appartement|studio|maison|villa|duplex|loft|triplex|[tf][1-9])\b", headline)
                   and not re.search(r"\bvente\b", headline))
        if re.search(r"\blocations? (?:de )?(?:vacances|saisonnieres?)\b", headline):
            lease_text = heading_text + "\n" + lease_text
    dwelling = re.search(r"\b(?:appartement|maison|villa|duplex|studio|triplex|logement|t[1-9]|f[1-9])\b", fold(title + " " + description + " " + body[:550] + " " + unquote(urlsplit(url).path))) or types(item) & {"house", "apartment"}
    evidence = price is not None or area is not None or bedrooms is not None
    outcome = "active" if is_rent and dwelling and evidence and len(body + description) > 45 else "unverified"
    if re.search(r"\b(?:a vendre|vente)\b", fold(title + " " + meta_title)):
        outcome = "unverified"
    return dict(row, city=city, propertyType=property_type, rooms=rooms, price=price, price_basis=basis,
                priceParserVersion=PRICE_PARSER_VERSION, area=area, bedrooms=bedrooms, floor=floor,
                garage=_parking(normalized), title=title[:350], text=text[:5600], leaseText=lease_text, outcome=outcome,
                reason="Fiche locative publiée ; disponibilité à confirmer." if outcome == "active" else "Données insuffisantes pour identifier une fiche locative publiée.")


def inspect_listing(url: str, *, communes=()) -> dict:
    row = base(url)
    try:
        clean_url = safe_url(url)
    except AccessError as exc:
        return dict(row, outcome=exc.outcome, siteError=False, reason=str(exc))
    except ValueError:
        return dict(row, siteError=False, reason="Adresse de fiche invalide.")
    if not is_detail(clean_url):
        return dict(row, reason="Source ou chemin de fiche hors périmètre.")
    try:
        reply = read_page(clean_url)
        if is_detail(reply.url) and (publisher(reply.url) != publisher(clean_url) or
                                     urlsplit(reply.url).path.rstrip("/") != urlsplit(clean_url).path.rstrip("/")):
            return dict(row, siteError=True, reason="Redirection vers une fiche différente ; identité à vérifier.")
        if not is_detail(reply.url):
            return dict(row, siteError=True, reason="Redirection vers le catalogue ou l’accueil.")
        return parse_listing(reply.url, reply.body, communes=communes)
    except ReadDeferred as exc:
        return dict(row, outcome=exc.outcome, readDeferred=True, siteError=False, reason=str(exc))
    except AccessError as exc:
        if exc.outcome == "unavailable" and exc.url:
            target = urlsplit(exc.url)
            original = urlsplit(url)
            if publisher(exc.url) != publisher(url) or target.path.rstrip("/") != original.path.rstrip("/"):
                return dict(row, siteError=True, reason=f"HTTP {exc.status} après redirection vers une autre page ; retrait de la fiche non confirmé.")
            return dict(row, outcome="unavailable", reason=f"Fiche retirée par l’éditeur (HTTP {exc.status}).")
        return dict(row, outcome=exc.outcome, siteError=exc.outcome != "unavailable", reason=str(exc))
    except (ValueError, UnicodeError, RecursionError) as exc:
        return dict(row, siteError=True, reason=f"Page illisible ({type(exc).__name__}).")


def catalogue_links(url, page):
    seen = set()
    if re.search(r"\b(?:none|nofollow)\b", page.meta.get("robots", "") + " " + page.meta.get("logementradar", ""), re.I):
        return [], None
    links = list(page.links)
    # ListItem.item may be a URL, a nested @id or a nested offer.url.
    for obj in nodes(page.jsonld):
        for key in ("url", "@id", "item"):
            if isinstance(obj.get(key), str):
                links.append((obj[key], clean(obj.get("name")), ""))
    details, next_page = [], None
    origin = publisher(url)
    for href, label, rel in links:
        if "nofollow" in rel.lower().split():
            continue
        if not isinstance(href, str) or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        try:
            candidate = safe_url(urljoin(url, href))
        except (ValueError, AccessError):
            continue
        if publisher(candidate) != origin or candidate in seen:
            continue
        if is_detail(candidate):
            # Listing identity on the supported publishers lives in the path.
            candidate = urlunsplit((*urlsplit(candidate)[:3], "", ""))
            if candidate in seen:
                continue
            seen.add(candidate)
            details.append((candidate, label))
        elif "next" in rel.lower().split() or fold(label) in {"suivant", "suivante", "page suivante"}:
            next_page = candidate
    return details, next_page


# Count only messages that explicitly describe this search. A blank catalogue
# or a page rendered by JavaScript does not establish an empty inventory.
_EMPTY_CATALOGUE = re.compile(
    r"^(?:0 (?:bien|annonce|logement|resultat)s?(?: immobilier[e]?s?)?(?: (?:a louer|trouve[e]?s?|"
    r"correspondant[e]?s?)(?: .{0,70})?)?|aucun[e]? (?:bien|annonce|logement|resultat)s?"
    r"(?: (?:ne correspond|correspondant|pour|trouve|disponible|a louer|a afficher|a proposer|dans|sur|en location).*?)?)$"
)

def _empty_orpi_local(url, page):
    match = re.fullmatch(r"/location-immobiliere-([^/]+)/louer-(?:maison|appartement)/?", urlsplit(url).path)
    if not match or publisher(url).name != "Orpi":
        return False
    town = re.escape(fold(unquote(match[1])))
    # Orpi prints the local count and immediately follows its local results
    # heading with the neighbouring municipalities' section when the count is zero.
    return bool(re.search(rf"\b0 decouvrez tou(?:te)?s nos (?:maisons|appartements) a louer a {town} "
                          rf"(?:maisons|appartements) a louer dans les communes a proximite d(?:e)? {town}\b",
                          fold(" ".join(page.words))))


def _catalogue_redirect_matches(start, final, page, cities, owner=None):
    before, after = urlsplit(start), urlsplit(final)
    if unquote(before.path).rstrip("/") == unquote(after.path).rstrip("/") and before.query == after.query:
        return True
    if not after.path.rstrip("/"):
        return False
    heading = fold(" ".join(" ".join(parts) for parts in page.headings))
    town = owner or find_city(unquote(before.path), cities)
    if town:
        scope = {fold(town): town}
        stated = find_city(heading, cities)
        if not stated or fold(town_name(stated)) != fold(town_name(town)):
            return False
        if not selected_city(stated, scope):
            # A bare homonym can be disambiguated by the final town/postcode route.
            if stated != town_name(stated) or not selected_city(find_city(unquote(after.path), cities), scope):
                return False
    return bool(re.search(r"\b(?:locations?|louer)\b", heading))


def scan_catalogue(start, cities, chosen, queued, deferred_urls, quiet, deadline, on_catalogue,
                   *, owner=None, hinted_cities=None):
    info = dict(rawLinks=0, newLinks=0, duplicates=0, outside=0, deferredLinks=0, pagesRead=0, ownerLinks=0)
    candidates, warnings = [], []
    host = urlsplit(start).hostname
    if start in deferred_urls:
        return candidates, dict(info, state="deferred", reason="Catalogue précédemment retiré (HTTP 410), prochain essai après le délai."), warnings
    if host in quiet:
        return candidates, dict(info, state="skipped", reason="Source déjà bloquée ou inaccessible lors de cette recherche."), warnings
    on_catalogue(start, dict(state="attempted"))
    page_url, explicit_empty, readable = start, False, False
    try:
        for _ in range(2):
            if page_url in deferred_urls:
                return candidates, dict(info, state="deferred", reason="Page de pagination précédemment retirée."), warnings
            reply = read_page(page_url)
            if publisher(reply.url) != publisher(start) or is_detail(reply.url):
                raise AccessError("La destination n’est plus le catalogue d’origine.")
            page = Page(reply.body)
            if _CHALLENGE.search(fold(" ".join(page.title_bits) + " " + " ".join(page.words[:12]))):
                raise AccessError("Page de contrôle d’accès.", "blocked")
            if not _catalogue_redirect_matches(page_url, reply.url, page, cities, owner):
                raise AccessError("Redirection vers une page générale ou un autre périmètre ; catalogue non vérifié.")
            if re.search(r"\b(?:none|nofollow)\b", page.meta.get("robots", "") + " " + page.meta.get("logementradar", ""), re.I):
                raise AccessError("L’éditeur interdit le suivi des liens de cette page.", "blocked")
            info["pagesRead"] += 1
            explicit_empty |= any(_EMPTY_CATALOGUE.fullmatch(fold(line)) for line in (page.main_lease_words or page.words))
            if _empty_orpi_local(page_url, page):
                info["localEmpty"] = True
            readable |= bool(page.words or page.jsonld)
            links, following = catalogue_links(reply.url, page)
            info["rawLinks"] += len(links)
            for link, label in links:
                town = find_city(unquote(urlsplit(link).path), cities) or find_city(label, cities)
                if owner and link not in deferred_urls and (not town or selected_city(town, {fold(owner): owner})):
                    info["ownerLinks"] += 1
                if town and city_match(town, chosen) is False:
                    info["outside"] += 1
                elif link in deferred_urls:
                    info["deferredLinks"] += 1
                elif link in queued:
                    info["duplicates"] += 1
                else:
                    queued.add(link)
                    candidates.append((link, label))
                    if hinted_cities is not None and town:
                        hinted_cities[link] = selected_city(town, chosen)
                    info["newLinks"] += 1
            if not following or following == page_url or len(candidates) >= MAX_PER_CATALOGUE or time.monotonic() > deadline:
                break
            page_url = following
    except ReadDeferred as exc:
        return candidates, dict(info, state="deferred", reason=str(exc), readDeferred=True,
                                attemptedBeforeDeferral=exc.request_started or info["pagesRead"] > 0), warnings
    except (AccessError, ValueError, RecursionError) as exc:
        state, reason = "failed", str(exc)
        if isinstance(exc, AccessError):
            if exc.outcome == "unavailable" and exc.url and (
                    publisher(exc.url) != publisher(page_url) or
                    urlsplit(exc.url).path.rstrip("/") != urlsplit(page_url).path.rstrip("/") or
                    urlsplit(exc.url).query != urlsplit(page_url).query):
                reason = f"HTTP {exc.status} après redirection vers une autre page ; retrait du catalogue non confirmé."
            elif exc.outcome == "unavailable":
                state = "gone" if exc.status == 410 else "not_found"
                reason = "Catalogue retiré (HTTP 410), inventaire inconnu." if state == "gone" else "Page de catalogue introuvable ; inventaire inconnu."
                if state == "gone":
                    info["goneUrl"] = page_url
            elif exc.outcome == "blocked":
                state = "blocked"
            if ((exc.outcome == "blocked" and "refusé par robots.txt" not in reason and "suivi des liens" not in reason)
                    or "réseau" in reason or "Résolution DNS" in reason):
                quiet.add(host)
        warnings.append(f"{page_url} : {reason}")
        return candidates, dict(info, state=state, reason=reason, errorUrl=page_url), warnings
    if info.get("localEmpty"):
        state, reason = "empty", "L’éditeur annonce zéro résultat pour cette commune. Les suggestions de communes voisines sont comptées séparément."
    elif candidates:
        state, reason = "links", f"{len(candidates)} lien(s) nouveau(x)."
    elif info["duplicates"]:
        state, reason = "duplicates", "Liens déjà repérés dans un autre catalogue de cette zone."
    elif info["deferredLinks"]:
        state, reason = "deferred_links", "Liens vers des fiches récemment retirées ; nouvelle lecture différée."
    elif info["outside"]:
        state, reason = "outside", "Les liens identifiés correspondent à des communes hors zone."
    elif explicit_empty:
        state, reason = "empty", "L’éditeur indique explicitement zéro résultat sur cette page."
    elif readable:
        state, reason = "no_links", "Aucun lien de fiche identifiable sur les pages lues ; inventaire inconnu."
    else:
        state, reason = "unreadable", "Page sans contenu locatif lisible ; inventaire inconnu."
    if state in ("no_links", "unreadable"):
        warnings.append(f"{start} : {reason}")
    if state == "unreadable":
        info["errorUrl"] = page_url
    return candidates, dict(info, state=state, reason=reason), warnings


def prioritize_catalogue_links(pools, criteria, recent_checks):
    """Hints order the finite inspection budget; only a detail page can qualify a listing."""
    recent = {url: index for index, url in enumerate(recent_checks)}
    criteria = criteria or {}
    minimum = criteria.get("minRooms") or 0
    maximum = criteria.get("maxRooms") or 100
    bedrooms = criteria.get("minBedrooms") or 0
    property_type = criteria.get("propertyType", "any")

    def rank(candidate):
        url, label = candidate
        hint = fold(label + " " + unquote(urlsplit(url).path))
        rooms = {int(t or n) for t, n in re.findall(r"\b[tf]\s*([1-9]\d?)\b|\b([1-9]\d?)\s+pieces?\b", hint)}
        if not rooms and "studio" in hint.split():
            rooms.add(1)
        indicators = []
        if len(rooms) == 1 and (minimum or maximum < 100 or bedrooms):
            room_count = rooms.pop()
            if room_count < max(minimum, bedrooms) or room_count > maximum:
                indicators.append(False)
            elif room_count > bedrooms:
                # T2 and two bedrooms is possible, but less promising than an advertised T3.
                indicators.append(True)
        if bedrooms:
            beds = preferences.advertised_bedrooms(hint)
            if beds is not None:
                indicators.append(beds >= bedrooms)
        if property_type in ("house", "apartment"):
            house = re.search(r"\b(?:maison|villa)\b", hint)
            flat = re.search(r"\b(?:appartement|studio)\b", hint)
            if bool(house) != bool(flat):
                indicators.append(property_type == ("house" if house else "apartment"))
        tier = 2 if False in indicators else 0 if indicators else 1
        return (recent.get(url, -1), tier)

    # Alternate catalogues within each priority, so a single agency cannot use up the quota.
    batches = [sorted(pool, key=rank)[:MAX_PER_CATALOGUE] for pool in pools]
    ordered = [entry for group in zip_longest(*batches) for entry in group if entry is not None]
    return [url for url, _ in sorted(ordered, key=rank)]


def discover(zone: str, cities: list[str], log: callable, *, property_type="any", criteria=None,
             recent_checks=(), diagnostics=None, deferred_urls=(), on_catalogue=None,
             allowed_cities=None) -> tuple[list[dict], list[str]]:
    """Network discovery only. No account, payment, notification or schedule is involved."""
    if diagnostics is None:
        diagnostics = {}
    diagnostics.update(catalogues={}, retiredListings={}, retiredCatalogues=[], attemptedDetails=[],
                       detailErrors={}, detailUncertain=[], uninspectedDetails=[])
    if not cities:
        return [], ["Aucune commune sélectionnée dans cette zone."]
    allowed = cities if allowed_cities is None else allowed_cities
    chosen = {fold(c): c for c in allowed}
    starts = catalogues(zone, cities, property_type=property_type)
    if not starts:
        return [], ["Zone de recherche non reconnue."]
    if on_catalogue is None:
        on_catalogue = lambda url, state: None
    deferred_urls = set(deferred_urls)
    warnings, results, pools = [], [], []
    catalogue_deadline = time.monotonic() + ZONE_SECONDS
    seen, queued, attempted = set(), set(), set()
    quiet, visited = set(), set()
    owners = direct_catalogue_owners(cities, property_type=property_type)
    hinted_cities = {}
    town_pools = {city: [] for city in cities}
    for start in starts:
        on_catalogue(start, {"state": "planned"})

    def visit(start):
        visited.add(start)
        owner = owners.get(start)
        candidates, info, problems = scan_catalogue(start, allowed, chosen, queued, deferred_urls, quiet,
                                                    catalogue_deadline, on_catalogue, owner=owner, hinted_cities=hinted_cities)
        diagnostics["catalogues"][start] = info
        on_catalogue(start, info)
        if info.get("goneUrl"):
            diagnostics["retiredCatalogues"].append(info["goneUrl"])
        warnings.extend(problems)
        pools.append(candidates)
        for candidate in candidates:
            url = candidate[0]
            town = hinted_cities.get(url, owner if not info.get("localEmpty") else None)
            if town in town_pools:
                town_pools[town].append(candidate)
        log(f"{publisher(start).name} · {info['reason']} · {start}")
        return info

    # One round per municipality before a second source for the same place.
    # Keep shared or ambiguous town-name routes unattributed; address evidence on
    # the detail page may still identify a home in the selected municipality.
    routes = {}
    general_domains = set()
    for city in cities:
        direct = [url for url in starts if owners.get(url) == city]
        named = town_catalogues(city, property_type=property_type)
        general_domains.update(publisher(url).domain for url in named)
        if not direct:
            direct = [url for url in starts if url in named]
        by_source = {}
        for url in direct:
            by_source.setdefault(publisher(url).domain, []).append(url)
        routes[city] = [url for group in zip_longest(*by_source.values()) for url in group if url]
    covered = set()
    for route_round in zip_longest(*routes.values()):
        for city, start in zip(routes, route_round):
            if not start or city in covered:
                continue
            info = diagnostics["catalogues"].get(start) or visit(start)
            if owners.get(start) == city and (info["state"] == "empty" or
                    info["state"] in {"links", "duplicates"} and info["ownerLinks"]):
                covered.add(city)

    # A slow municipal pass must leave time for local agencies. Visit one new
    # publisher apiece before repeating other routes on a national catalogue.
    remaining = [url for url in starts if url not in visited]
    visited_domains = {publisher(url).domain for url in visited if
                       diagnostics["catalogues"][url]["state"] not in {"deferred", "skipped"}}
    new_publishers = {}
    for url in remaining:
        domain = publisher(url).domain
        if domain not in visited_domains:
            new_publishers.setdefault(domain, url)
    agency_first = [new_publishers[domain] for domain in sorted(new_publishers, key=lambda domain: domain in general_domains)]
    catalogue_deadline = time.monotonic() + ZONE_SECONDS
    skipped = 0
    for start in dict.fromkeys(agency_first + remaining):
        if visited and time.monotonic() >= catalogue_deadline:
            info = dict(state="skipped", reason="Délai des catalogues complémentaires atteint.")
            diagnostics["catalogues"][start] = info
            on_catalogue(start, info)
            skipped += 1
            continue
        visit(start)
    if skipped:
        warnings.append(f"Délai atteint pour {skipped} catalogue(s) complémentaire(s) ; couverture partielle.")

    # Give each batch municipality a chance even when a large regional catalogue
    # puts all its offers past that catalogue's supplementary quota.
    first = [prioritize_catalogue_links([pool], criteria, recent_checks)[0] for pool in town_pools.values() if pool]
    supplementary = prioritize_catalogue_links(pools, criteria, recent_checks)
    first_urls = set(first)
    detail_limit = max(MAX_OFFERS, len(first_urls) + MIN_EXTRA_OFFERS)
    detail_deadline = time.monotonic() + ZONE_SECONDS
    outcomes = Counter()
    waiting = 0
    for url in dict.fromkeys(first + supplementary):
        if url not in first_urls and (time.monotonic() >= detail_deadline or len(attempted) >= detail_limit):
            break
        row = inspect_listing(url, communes=allowed)
        if row.get("readDeferred"):
            waiting += 1
            continue
        attempted.add(url)
        diagnostics["attemptedDetails"].append(url)
        outcomes[row["outcome"]] += 1
        if row["outcome"] == "unavailable":
            diagnostics["retiredListings"][url] = row["reason"]
            continue
        if row["outcome"] != "active":
            warnings.append(f"{url} : {row['reason']}")
            if row["outcome"] == "unverified":
                diagnostics["detailUncertain"].append(url)
            if row.get("siteError", row["outcome"] == "blocked"):
                diagnostics["detailErrors"][url] = dict(outcome=row["outcome"], reason=row["reason"],
                                                       city=selected_city(row.get("city"), chosen))
            continue
        if row["city"] is None:
            diagnostics["detailUncertain"].append(url)
            warnings.append(f"{url} : commune non vérifiée, fiche omise.")
            continue
        selected = selected_city(row["city"], chosen)
        if not selected and city_match(row["city"], chosen) is None:
            diagnostics["detailUncertain"].append(url)
            warnings.append(f"{url} : commune homonyme sans code postal probant, fiche omise.")
        if selected and row["url"] not in seen:
            seen.add(row["url"])
            row["city"] = chosen.get(fold(row["city"]), row["city"])
            row["_inspectedByDiscovery"] = True
            results.append(row)
    diagnostics["uninspectedDetails"] = sorted(queued - attempted)
    if waiting:
        warnings.append(f"Lecture différée pour {waiting} fiche(s) en raison du délai entre deux requêtes.")
    remaining = len(diagnostics["uninspectedDetails"]) - waiting
    if remaining:
        warnings.append(f"Inspection bornée : {remaining} lien(s) supplémentaire(s) repéré(s) sans inspection.")
    diagnostics["detailOutcomes"] = dict(outcomes)
    log(f"{len(attempted)} fiche(s) consultée(s), {len(results)} localisée(s) dans la zone ; états {dict(outcomes)}.")
    return results, list(dict.fromkeys(warnings))
