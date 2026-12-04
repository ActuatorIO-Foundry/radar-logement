"""Read current public rental catalogues, then check the individual advertisement."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, deque
from html import unescape
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from .identity import normalize_url
from .public_http import AccessError, SourceRestricted, ReadDeferred, read_page, safe_url
from . import localities, preferences
from .coverage import direct_catalogue_owners
from . import adapters
from .sources import LOCALITIES, catalogues, city_match, city_name, fold, is_detail, publisher, selected_city, town_label, town_name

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
_PAGINATION = re.compile(r"(?:^|[\s_-])(?:pagination|paginator|pager|page-numbers)(?=$|[\s_-])", re.I)
_NEXT_LABELS = {"suivant", "suivante", "page suivante", "aller a la page suivante", "next", "next page"}
_PAGE_LABEL = re.compile(r"(?:(?:aller a la |go to )?page )?[1-9]\d*")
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
        if tag == "link" and "next" in (at.get("rel") or "").lower().split() and at.get("href"):
            self.links.append((at["href"], "suivant", at["rel"]))
        if tag not in _VOID:
            inherited = self.stack[-1] if self.stack else {}
            own_heading = [] if tag == "h1" else inherited.get("h1")
            if tag == "h1":
                self.headings.append(own_heading)
            pagination = inherited.get("pagination") or _PAGINATION.search(
                " ".join(at.get(k) or "" for k in ("class", "id", "aria-label")))
            anchor = inherited.get("a")
            if tag == "a":
                anchor = {"href": at.get("href") if at.get("aria-disabled") != "true" else None,
                          "rel": at.get("rel") or "", "text": [], "label": at.get("aria-label") or at.get("title") or ""}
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
                                   a=anchor, ld=ld, pagination=pagination, title=tag == "title" or inherited.get("title")))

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
                    text = " ".join(a["text"]).strip()
                    rel = a["rel"]
                    if fold(a["label"]) in _NEXT_LABELS or (node["pagination"] and text in {">", "›", "»", "→"}):
                        rel += " next"
                    if (node["pagination"] and _PAGE_LABEL.fullmatch(fold(text))
                            or a["label"] and re.fullmatch(r"(?:aller a la |go to )?page [1-9]\d*", fold(a["label"]))):
                        rel += " pagination"
                    self.links.append((a["href"], text or a["label"], rel))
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
        if node.get("a") and (not node.get("hidden") or node.get("pagination") or node.get("tag") == "a"):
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
    if fold(city) in ("toulon est", "toulon ouest"):
        # These postal sectors belong to a single INSEE commune on the coverage map.
        return "Toulon" if code in ("", "83000", "83100", "83200") else None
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
    adapter = adapters.for_url(url)
    if adapter.parse_detail:
        return adapter.parse_detail(page, row, town_label)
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
    if outcome == "active" and adapter.agency_name:
        agency = adapter.agency_name(page)
        if agency:
            row["agency"] = agency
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
        if is_detail(reply.url) and normalize_url(reply.url) != normalize_url(clean_url):
            return dict(row, siteError=True, reason="Redirection vers une fiche différente ; identité à vérifier.")
        if not is_detail(reply.url):
            return dict(row, siteError=True, reason="Redirection vers le catalogue ou l’accueil.")
        result = parse_listing(reply.url, reply.body, communes=communes)
        return dict(result, pageRead=result["outcome"] != "blocked" and not result.get("siteError"))
    except SourceRestricted as exc:
        return dict(row, outcome="blocked", siteError=False, reason=str(exc))
    except ReadDeferred as exc:
        return dict(row, outcome=exc.outcome, readDeferred=True, attemptedBeforeDeferral=exc.request_started, siteError=False, reason=str(exc))
    except AccessError as exc:
        if exc.outcome == "unavailable" and exc.url:
            if normalize_url(exc.url) != normalize_url(url):
                return dict(row, siteError=True, reason=f"HTTP {exc.status} après redirection vers une autre page ; retrait de la fiche non confirmé.")
            return dict(row, outcome="unavailable", reason=f"Fiche retirée par l’éditeur (HTTP {exc.status}).")
        return dict(row, outcome=exc.outcome, siteError=exc.outcome != "unavailable", reason=str(exc))
    except (ValueError, UnicodeError, RecursionError) as exc:
        return dict(row, siteError=True, reason=f"Page illisible ({type(exc).__name__}).")


def catalogue_links(url, page):
    if re.search(r"\b(?:none|nofollow)\b", page.meta.get("robots", "") + " " + page.meta.get("logementradar", ""), re.I):
        return [], []
    origin = publisher(url)
    links = list(page.links)
    # ListItem.item may be a URL, a nested @id or a nested offer.url.
    for obj in nodes(page.jsonld):
        for key in ("url", "@id", "item"):
            if isinstance(obj.get(key), str):
                links.append((obj[key], clean(obj.get("name")), "jsonld"))
    edges, nofollow, nofollow_paths = [], set(), set()
    for href, label, rel in links:
        if not isinstance(href, str) or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        try:
            candidate = safe_url(urljoin(url, href))
        except (ValueError, AccessError):
            continue
        if publisher(candidate) != origin:
            continue
        if "nofollow" in rel.lower().split():
            nofollow.add(normalize_url(candidate))
            nofollow_paths.add(urlsplit(candidate).path.rstrip("/"))
        else:
            edges.append((candidate, label, rel))

    seen, details, next_pages = set(), [], []
    for candidate, label, rel in edges:
        identity = normalize_url(candidate)
        if identity in nofollow:
            continue
        # A structured copy without a query must not undo an explicit nofollow link.
        if rel == "jsonld" and not urlsplit(candidate).query and urlsplit(candidate).path.rstrip("/") in nofollow_paths:
            continue
        if is_detail(candidate):
            if candidate not in seen:
                # Each published URL can have its own robots rule, including the query.
                seen.add(candidate)
                details.append((candidate, label))
        elif candidate not in seen and ({"next", "pagination"}.intersection(rel.lower().split())
                or fold(label) in _NEXT_LABELS or re.fullmatch(r"(?:aller a la |go to )?page [1-9]\d*", fold(label))):
            seen.add(candidate)
            next_pages.append(candidate)
    adapter = adapters.for_url(url)
    if adapter.catalogue_links:
        return adapter.catalogue_links(url, page, details, next_pages, nofollow)
    return details, next_pages

# Count only messages that explicitly describe this search. A blank catalogue
# or a page rendered by JavaScript does not establish an empty inventory.
_EMPTY_CATALOGUE = re.compile(
    r"^(?:0 (?:bien|annonce|logement|resultat)s?(?: immobilier[e]?s?)?(?: (?:a louer|trouve[e]?s?|"
    r"correspondant[e]?s?)(?: .{0,70})?)?|aucun[e]? (?:bien|annonce|logement|resultat)s?"
    r"(?: (?:ne correspond|correspondant|pour|trouve|disponible|a louer|a afficher|a proposer|dans|sur|en location).*?)?)$"
)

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


def _catalogue_page(page_url, start, cities, owner):
    """Read one publisher page and retain only the data needed to resume discovery."""
    try:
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
        explicit_empty = any(_EMPTY_CATALOGUE.fullmatch(fold(line)) for line in (page.main_lease_words or page.words))
        adapter = adapters.for_url(page_url)
        local_empty = bool(adapter.local_empty and adapter.local_empty(page_url, page, fold))
        readable = bool(page.words or page.jsonld)
        links, following = catalogue_links(reply.url, page)
        if local_empty or (explicit_empty and not links):
            state = "empty"
        elif links or following:
            state = "read"
        else:
            state = "unknown" if readable else "error"
        return dict(taskState=state, final=reply.url, links=links, following=following,
                    readable=readable, explicitEmpty=explicit_empty, localEmpty=local_empty,
                    digest=hashlib.sha256(reply.body.encode()).hexdigest() if following else None)
    except ReadDeferred as exc:
        return dict(taskState="waiting", state="deferred", reason=str(exc), readDeferred=True,
                    attemptedBeforeDeferral=exc.request_started)
    except (AccessError, ValueError, RecursionError) as exc:
        state, reason = "failed", str(exc)
        if isinstance(exc, AccessError) and exc.outcome == "unavailable":
            target = urlsplit(exc.url or page_url)
            original = urlsplit(page_url)
            if (publisher(exc.url or page_url) != publisher(page_url) or
                    target.path.rstrip("/") != original.path.rstrip("/") or target.query != original.query):
                reason = f"HTTP {exc.status} après redirection vers une autre page ; retrait du catalogue non confirmé."
            else:
                state = "gone" if exc.status == 410 else "not_found"
                reason = ("Catalogue retiré (HTTP 410), inventaire inconnu." if state == "gone"
                          else "Page de catalogue introuvable ; inventaire inconnu.")
        elif isinstance(exc, AccessError) and exc.outcome == "blocked":
            state = "blocked"
        return dict(taskState="restricted" if state == "blocked" else "error",
                    state=state, errorUrl=page_url, reason=reason,
                    siteError=not isinstance(exc, SourceRestricted))


def scan_catalogue(start, cities, chosen, queued, deferred_urls, on_catalogue, *, owner=None, hinted_cities=None, log=None, task_queue=None, criteria=None):
    info = dict(rawLinks=0, newLinks=0, duplicates=0, outside=0, deferredLinks=0, pagesRead=0)
    candidates, warnings, failures = [], [], []
    if start in deferred_urls:
        return candidates, dict(info, state="deferred", reason="Nouvelle lecture de ce catalogue différée."), warnings
    on_catalogue(start, dict(state="attempted"))
    explicit_empty, readable, unknown_inventory = False, False, False
    pages = deque([start])
    scheduled, resolved, document_paths = {start}, {}, {}
    progress_at = time.monotonic()
    while pages:
        page_url = pages.popleft()
        if page_url in resolved:
            if task_queue:
                task_queue.reached_via_redirect(resolved[page_url], page_url)
            continue
        if page_url in deferred_urls:
            failures.append(dict(state="deferred", reason="Nouvelle lecture de la page de pagination différée."))
            continue
        def load():
            with adapters.access_scope(criteria or {}):
                return _catalogue_page(page_url, start, cities, owner)
        document = task_queue.read("catalogue", page_url, load) if task_queue else load()
        if "state" in document:
            failures.append(document)
            if document["state"] == "gone":
                info.setdefault("goneUrls", []).append(page_url)
                info.setdefault("goneUrl", page_url)
            if "errorUrl" in document:
                warnings.append(f"{page_url} : {document['reason']}")
            continue
        if document["final"] in resolved:
            continue
        resolved[document["final"]] = page_url
        info["pagesRead"] += 1
        explicit_empty |= document["explicitEmpty"]
        unknown_inventory |= document["taskState"] in {"unknown", "error"}
        if document["localEmpty"]:
            info["localEmpty"] = True
        readable |= document["readable"]
        links, following = document["links"], document["following"]
        info["rawLinks"] += len(links)
        new_pages = [url for url in following if url not in scheduled and url not in resolved]
        if new_pages:
            # A relative "next/" can keep appending itself to an unchanged page.
            # Siblings serving the same template may lead to distinct continuations.
            signature = (document["digest"], tuple(link for link, _ in links))
            previous_paths = document_paths.setdefault(signature, set())
            current = urlsplit(document["final"]).path.rstrip("/") + "/"
            for next_url in new_pages:
                target = urlsplit(next_url).path.rstrip("/") + "/"
                suffix = target[len(current):] if target.startswith(current) else ""
                if suffix and current.endswith(suffix) and current[:-len(suffix)] in previous_paths:
                    warnings.append(f"{page_url} : pagination répétée à l’identique sous une nouvelle adresse.")
                    continue
                scheduled.add(next_url)
                pages.append(next_url)
            previous_paths.add(current)
        if log and time.monotonic() - progress_at >= 10:
            progress_at = time.monotonic()
            log(f"{publisher(start).name} · {info['pagesRead']} page(s) de catalogue lue(s) · {start}")
        detail_plans = []
        for link, label in links:
            city_hint = adapters.for_url(link).city_hint
            town = city_hint(label) if city_hint else None
            town = town or find_city(unquote(urlsplit(link).path), cities) or find_city(label, cities)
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
                if task_queue:
                    detail_plans.append((link, selected_city(town, chosen) if town else owner))
        if task_queue:
            task_queue.plan("catalogue", ((url, owner) for url in new_pages if url in scheduled))
            task_queue.plan("detail", detail_plans)
    if failures:
        # Keep links from the pages successfully read, even when a sibling page fails.
        failure = next((error for error in failures if error["state"] != "deferred"), failures[0])
        if failure.get("readDeferred"):
            failure["attemptedBeforeDeferral"] = bool(info["pagesRead"]) or any(e.get("attemptedBeforeDeferral") for e in failures)
        info["pageIssues"] = [problem for problem in failures if "errorUrl" in problem]
        return candidates, dict(info, **failure), warnings
    if info.get("localEmpty") and not unknown_inventory:
        state, reason = "empty", "L’éditeur annonce zéro résultat pour cette commune. Les suggestions de communes voisines sont comptées séparément."
    elif candidates:
        state, reason = "links", f"{len(candidates)} lien(s) nouveau(x)."
    elif info["duplicates"]:
        state, reason = "duplicates", "Liens déjà repérés dans un autre catalogue de cette zone."
    elif info["deferredLinks"]:
        state, reason = "deferred_links", "Liens vers des fiches récemment retirées ; nouvelle lecture différée."
    elif info["outside"]:
        state, reason = "outside", "Les liens identifiés correspondent à des communes hors zone."
    elif explicit_empty and not unknown_inventory:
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
    """Visit promising cards first while retaining every eligible URL."""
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

    # Alternate catalogues within each priority, without padding shorter catalogues.
    ordered = []
    for catalogue_index, pool in enumerate(pools):
        ranked = sorted(((rank(entry), entry[0]) for entry in pool), key=lambda item: item[0])
        for position, (priority, url) in enumerate(ranked):
            ordered.append((priority, position, catalogue_index, url))
    return [url for _, _, _, url in sorted(ordered)]


def discover(zone: str, cities: list[str], log: callable, *, property_type="any", criteria=None,
             recent_checks=(), diagnostics=None, deferred_urls=(), on_catalogue=None,
             allowed_cities=None, catalogue_urls=None, detail_reader=None, task_queue=None) -> tuple[list[dict], list[str]]:
    """Network discovery only. No account, payment, notification or schedule is involved."""
    if diagnostics is None:
        diagnostics = {}
    diagnostics.update(catalogues={}, retiredListings={}, retiredCatalogues=[], attemptedDetails=[],
                       detailErrors={}, restrictedDetails=[], detailUncertain=[], uninspectedDetails=[])
    if not cities:
        return [], ["Aucune commune sélectionnée dans cette zone."]
    allowed = cities if allowed_cities is None else allowed_cities
    chosen = {fold(c): c for c in allowed}
    starts = dict.fromkeys(catalogues(zone, cities, property_type=property_type) if catalogue_urls is None else catalogue_urls)
    if catalogue_urls is None:
        starts.update(dict.fromkeys(adapters.shared_catalogues(criteria or {})))
    if not starts:
        return [], ["Zone de recherche non reconnue."] if catalogue_urls is None else []
    if on_catalogue is None:
        on_catalogue = lambda url, state: None
    deferred_urls = set(deferred_urls)
    warnings, results, pools = [], [], []
    seen, queued, attempted = set(), set(), set()
    owners = direct_catalogue_owners(cities, property_type=property_type)
    hinted_cities = {}
    town_pools = {city: [] for city in cities}
    for start in starts:
        on_catalogue(start, {"state": "planned"})

    for start in starts:
        owner = owners.get(start)
        candidates, info, problems = scan_catalogue(start, allowed, chosen, queued, deferred_urls,
                                                    on_catalogue, owner=owner, hinted_cities=hinted_cities, log=log,
                                                    task_queue=task_queue, criteria=criteria)
        diagnostics["catalogues"][start] = info
        on_catalogue(start, info)
        diagnostics["retiredCatalogues"].extend(info.get("goneUrls", ()))
        warnings.extend(problems)
        pools.append(candidates)
        for candidate in candidates:
            url = candidate[0]
            town = hinted_cities.get(url, owner if not info.get("localEmpty") else None)
            if town in town_pools:
                town_pools[town].append(candidate)
        log(f"{publisher(start).name} · {info['reason']} · {start}")

    first = [prioritize_catalogue_links([pool], criteria, recent_checks)[0] for pool in town_pools.values() if pool]
    ordered = list(dict.fromkeys(first + prioritize_catalogue_links(pools, criteria, recent_checks)))
    outcomes = Counter()
    waiting = 0
    progress_at = time.monotonic()
    for index, url in enumerate(ordered):
        if index % 25 == 0 or time.monotonic() - progress_at >= 10:
            log(f"{index}/{len(ordered)} liens traités dans ce secteur · {len(attempted)} consultés, {waiting} différés.")
            progress_at = time.monotonic()
        with adapters.access_scope(criteria or {}):
            row = detail_reader(url) if detail_reader else inspect_listing(url, communes=allowed)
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
            if row["outcome"] == "blocked":
                diagnostics["restrictedDetails"].append(url)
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
    diagnostics["detailOutcomes"] = dict(outcomes)
    log(f"{len(attempted)} fiche(s) consultée(s), {len(results)} localisée(s) dans la zone ; états {dict(outcomes)}.")
    return results, list(dict.fromkeys(warnings))
