"""Read current public rental catalogues, then check the individual advertisement."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from html import unescape
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from .public_http import AccessError, read_page, safe_url
from . import localities
from .sources import LOCALITIES, catalogues, city_match, city_name, fold, is_detail, publisher, selected_city, town_label, town_name

MAX_OFFERS = 27  # per zone, not per commune
MAX_PER_CATALOGUE = 8
ZONE_SECONDS = 100
_AMOUNT = r"(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+(?:,\d{1,2})?|\d{1,6}(?:[,.]\d{1,2})?)"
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


def _price(text, item, page, title):
    amount = _AMOUNT + r"\s*(?:€|euros?)"
    # Explicit all-inclusive amounts precede base rent and unrelated euro amounts.
    checks = [
        (r"(?:loyer[^€.;]{0,40}charges (?:comprises|incluses)|loyer (?:mensuel )?cc\*?(?:\s*/\s*mois)?)\s*[:=]?\s*" + amount, "CC"),
        (amount + r"\s*(?:(?:/\s*mois|par mois)\s*)?(?:charges (?:comprises|incluses)|c\.?c\.?)\b", "CC"),
        (r"(?:loyer (?:mensuel )?hors charges|loyer de base|loyer (?:mensuel )?hc)\s*[:=]?\s*" + amount, "HC"),
        (amount + r"\s*(?:/\s*mois\s*)?(?:hors charges|h\.?c\.?)\b", "HC"),
        (r"(?:loyer (?:mensuel|par mois)|loyer)\s*[:=]?\s*" + amount, None),
        (amount + r"\s*(?:/\s*mois|par mois|mensuel)", None),
    ]
    for pattern, basis in checks:
        match = re.search(pattern, text, re.I)
        if match:
            return number(match[1]), basis
    for offer in nodes(item.get("offers", [])):
        if offer.get("priceCurrency", "EUR") == "EUR" and number(offer.get("price")):
            return number(offer["price"]), None
    if page.meta.get("product:price:currency", "EUR") == "EUR" and number(page.meta.get("product:price:amount")):
        return number(page.meta["product:price:amount"]), None
    match = re.search(amount, title)
    return (number(match[1]), None) if match else (None, None)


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
    if re.search(r"\b(?:sans|aucun|pas de) (?:stationnement|parking)|\bstationnement(?:s)? (?:public|dans la rue)", text):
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
        return dict(row, outcome="blocked", reason="Page de contrôle d’accès.")
    availability_text = fold(title + " " + description + " " + body[:1700])
    if (re.search(r"\bdeja louee?\b$", fold(title)) or _GONE.search(availability_text)
            or re.search(r"\bannonce (?:actuellement )?en pause\b", availability_text)):
        return dict(row, outcome="unavailable", reason="Le site signale que cette annonce est indisponible.")
    if not is_detail(url):
        return dict(row, reason="La destination n’est pas une fiche individuelle reconnue.")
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
        words = {"une": 1, "deux": 2, "trois": 3, "quatre": 4}
        m = re.search(r"\b(\d{1,2}|une|deux|trois|quatre) (?:vraies |grandes |belles )?chambres?\b|\b(?:nombre de )?chambres?\s+(\d{1,2})\b", normalized)
        if m:
            token = m[1] or m[2]
            bedrooms = words.get(token) if token in words else int(token)
    floor = _floor(item, normalized)
    is_rent = re.search(r"\b(?:location|louer|loyer|rent|locataire)\b", fold(urlsplit(url).path + " " + text[:2200]))
    dwelling = re.search(r"\b(?:appartement|maison|villa|duplex|studio|triplex|logement|t[1-9]|f[1-9])\b", fold(title + " " + description + " " + body[:550] + " " + unquote(urlsplit(url).path))) or types(item) & {"house", "apartment"}
    evidence = price is not None or area is not None or bedrooms is not None
    outcome = "active" if is_rent and dwelling and evidence and len(body + description) > 45 else "unverified"
    if re.search(r"\b(?:a vendre|vente)\b", fold(title + " " + meta_title)):
        outcome = "unverified"
    return dict(row, city=city, propertyType=property_type, rooms=rooms, price=price, price_basis=basis, area=area, bedrooms=bedrooms, floor=floor,
                garage=_parking(normalized), title=title[:350], text=text[:5600], leaseText=_lease_text(page, url), outcome=outcome,
                reason="Fiche locative publiée ; disponibilité à confirmer." if outcome == "active" else "Données insuffisantes pour identifier une fiche locative publiée.")


def inspect_listing(url: str, *, communes=()) -> dict:
    row = base(url)
    try:
        clean_url = safe_url(url)
        if not is_detail(clean_url):
            return dict(row, reason="Source ou chemin de fiche hors périmètre.")
        reply = read_page(clean_url)
        if urlsplit(reply.url).path.rstrip("/") != urlsplit(clean_url).path.rstrip("/") and is_detail(reply.url):
            return dict(row, reason="Redirection vers une fiche différente ; identité à vérifier.")
        if not is_detail(reply.url):
            return dict(row, reason="Redirection vers le catalogue ou l’accueil.")
        return parse_listing(reply.url, reply.body, communes=communes)
    except AccessError as exc:
        return dict(row, outcome=exc.outcome, reason=str(exc))
    except (ValueError, UnicodeError, RecursionError) as exc:
        return dict(row, reason=f"Page illisible ({type(exc).__name__}).")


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


def discover(zone: str, cities: list[str], log: callable, *, property_type="any") -> tuple[list[dict], list[str]]:
    """Network discovery only. No account, payment, notification or schedule is involved."""
    if not cities:
        return [], ["Aucune commune sélectionnée dans cette zone."]
    chosen = {fold(c): c for c in cities}
    starts = catalogues(zone, cities, property_type=property_type)
    if not starts:
        return [], ["Zone de recherche non reconnue."]
    warnings, results, pools = [], [], []
    deadline = time.monotonic() + ZONE_SECONDS
    seen, queued, attempted = set(), set(), set()
    quiet = set()
    for start in starts:
        if time.monotonic() > deadline or (queued and time.monotonic() > deadline - ZONE_SECONDS * 0.45):
            warnings.append("Durée limite atteinte pendant les catalogues ; couverture partielle.")
            break
        host = urlsplit(start).hostname
        if host in quiet:
            continue
        page_url = start
        candidates = []
        try:
            for _ in range(2):
                reply = read_page(page_url)
                if publisher(reply.url) != publisher(start) or is_detail(reply.url):
                    raise AccessError("La destination n’est plus le catalogue d’origine.")
                page = Page(reply.body)
                if _CHALLENGE.search(fold(" ".join(page.title_bits) + " " + " ".join(page.words[:12]))):
                    raise AccessError("Page de contrôle d’accès.", "blocked")
                links, following = catalogue_links(reply.url, page)
                for link, label in links:
                    town = find_city(unquote(urlsplit(link).path), cities) or find_city(label, cities)
                    if town and city_match(town, chosen) is False:
                        continue
                    if link not in queued:
                        candidates.append(link)
                        queued.add(link)
                if not following or following == page_url or len(candidates) >= MAX_PER_CATALOGUE or time.monotonic() > deadline:
                    break
                page_url = following
            if not candidates:
                warnings.append(f"{start} : aucune nouvelle fiche exploitable sur les pages lues ; inventaire inconnu.")
        except (AccessError, ValueError, RecursionError) as exc:
            warnings.append(f"{page_url} : {exc}")
            if isinstance(exc, AccessError) and (exc.outcome == "blocked" or "réseau" in str(exc)):
                # Do not keep querying a throttled, disallowing or unreachable origin.
                # A path-specific robots block still allows other paths on this host.
                if "refusé par robots.txt" not in str(exc):
                    quiet.add(host)
        pools.append(candidates[:MAX_PER_CATALOGUE])
        log(f"{publisher(start).name} · {len(candidates)} lien(s) repéré(s) · {start}")
    outcomes = Counter()
    # Interleave publishers so the first agency cannot exhaust the zone's inspection budget.
    for index in range(MAX_PER_CATALOGUE):
        for pool in pools:
            if index >= len(pool):
                continue
            if time.monotonic() > deadline or len(attempted) >= MAX_OFFERS:
                break
            url = pool[index]
            if url in attempted:
                continue
            attempted.add(url)
            row = inspect_listing(url, communes=cities)
            outcomes[row["outcome"]] += 1
            if row["outcome"] != "active":
                warnings.append(f"{url} : {row['reason']}")
                continue
            if row["city"] is None:
                warnings.append(f"{url} : commune non vérifiée, fiche omise.")
                continue
            selected = selected_city(row["city"], chosen)
            if not selected and city_match(row["city"], chosen) is None:
                warnings.append(f"{url} : commune homonyme sans code postal probant, fiche omise.")
            if selected and row["url"] not in seen:
                seen.add(row["url"])
                row["city"] = chosen.get(fold(row["city"]), row["city"])
                row["_inspectedByDiscovery"] = True
                results.append(row)
        else:
            continue
        break
    if queued.difference(attempted):
        warnings.append(f"Inspection bornée : {len(queued - attempted)} lien(s) supplémentaire(s) repéré(s) sans inspection.")
    if not results:
        warnings.append("Aucune fiche active vérifiée dans la zone sur les sources lues ; le marché peut contenir d’autres offres.")
    log(f"{len(attempted)} fiche(s) consultée(s), {len(results)} localisée(s) dans la zone ; états {dict(outcomes)}.")
    return results, list(dict.fromkeys(warnings))
