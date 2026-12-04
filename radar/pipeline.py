"""Orchestration d'une recherche déclenchée par l'utilisateur, sans contact sortant."""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import preferences, lease
from .coverage import TownCoverage
from .discover import PRICE_PARSER_VERSION, discover, inspect_listing, needs_price_recheck
from .public_http import DNS_FAILURE
from .sources import fold as fold_text, selected_city
from .store import now

REGION_LIMIT = 12
STOCK_LIMIT = 6
UNKNOWN = (None, "", "unknown")
TRACKING = {"fbclid", "gclid", "msclkid", "xtor", "at_campaign", "at_medium"}
STATUS = {"active", "unavailable", "blocked", "unverified"}


def fold(value):
    return fold_text(value or "")


def normalize_url(value):
    """Enlève le suivi sans effacer les identifiants fonctionnels d'une annonce."""
    if not isinstance(value, str):
        return ""
    try:
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            return ""
        host = parts.hostname.lower().removeprefix("www.")
        port = parts.port
        if ":" in host:
            host = f"[{host}]"
        if port and port != {"http": 80, "https": 443}[parts.scheme]:
            host += ":" + str(port)
        query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_") and k.lower() not in TRACKING)
        # Certaines applications identifient chaque annonce par une route dans le fragment.
        fragment = parts.fragment if parts.fragment.startswith(("/", "!/")) else ""
        return urlunsplit(("https", host, parts.path.rstrip("/") or "/", urlencode(query), fragment))
    except ValueError:
        return ""


def all_urls(row):
    aliases = row.get("aliases") or []
    if not isinstance(aliases, list):
        aliases = []
    return {u for u in [row.get("url"), *aliases] if isinstance(u, str) and normalize_url(u)}


def publisher_refs(row):
    """Références diffusées par la même enseigne sur ses fiches et ses mandataires."""
    links = " ".join(sorted(all_urls(row)))
    text = " ".join(str(row.get(field) or "") for field in ("source", "text", "agency", "title"))
    evidence = (links + " " + text).upper()
    refs = {ref for ref in row.get("publisherRefs", []) if isinstance(ref, str) and
            re.fullmatch(r"(?:CITYA:GES[A-Z]?\d{5,12}-\d{1,5}|ORPI:[A-Z0-9]{4}-[A-Z0-9]{3}-[A-Z0-9]{3})", ref)}
    if "CITYA" in evidence:
        refs.update("CITYA:" + ref for ref in re.findall(r"(?<![A-Z0-9])(GES[A-Z]?\d{5,12}-\d{1,5})(?![A-Z0-9])", evidence))
    if "ORPI" in evidence:
        refs.update("ORPI:" + ref for ref in re.findall(
            r"(?:R[ÉE]F(?:[ÉE]RENCE)?\.?\s*(?:ORPI|ANNONCE|AGENCE)?\s*[:#]?\s*)([A-Z0-9]{4}-[A-Z0-9]{3}-[A-Z0-9]{3})(?![A-Z0-9])",
            evidence))
    # Plusieurs références dans le même texte peuvent provenir d'annonces apparentées.
    return refs if len(refs) == 1 else set()


def identity_keys(row):
    keys = {("mandat diffuse", ref, fold(row["city"])) for ref in publisher_refs(row) if row.get("city")}
    for url in all_urls(row):
        normalized = normalize_url(url)
        keys.add(("url", normalized))
        parts = urlsplit(normalized)
        if parts.hostname == "leboncoin.fr":
            match = re.search(r"/(?:[^/]+/)*(\d{7,})(?:\.htm)?$", parts.path)
            if match:
                keys.add(("leboncoin", match.group(1)))
        if parts.hostname == "seloger.com":
            match = re.search(r"/(\d{7,})\.htm$", parts.path)
            if match:
                keys.add(("seloger", match.group(1)))
    # Une référence seule peut appartenir à deux agences. Pas de fusion par montant ou titre.
    agency = fold(row.get("agency") or row.get("agencyName"))
    ref = fold(row.get("agencyReference") or row.get("agency_reference") or row.get("reference"))
    city = fold(row.get("city"))
    if agency and ref and city:
        keys.add(("mandat", agency, city, ref))
    return keys


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def text_facts(row):
    title = row.get("title") or ""
    body = fold(row.get("text"))
    text = fold(title) + " " + body
    facts = {}
    if row.get("floor") is None:
        match = re.search(r"\b([1-9]\d?)\s*(?:er|ere|eme|e)\s+etage\b", text)
        if match:
            facts["floor"] = int(match.group(1))
        elif re.search(r"\b(?:appartement|logement|t[234]|f[234]) (?:situe |en location )?(?:au |en )?"
                       r"(?:rez de (?:chaussee|jardin)|rdc)\b", text):
            facts["floor"] = 0
    if row.get("bedrooms") is None:
        bedrooms = preferences.advertised_bedrooms(text)
        if bedrooms is not None:
            facts["bedrooms"] = bedrooms
    energy = re.search(r"\b(?:classe (?:energie|energetique)|dpe)\s+([a-g])\b", text)
    if energy:
        facts["dpe"] = energy.group(1).upper()
    return facts


def fresh_facts(row, observed_on=None):
    facts = preferences.facts_from_text("\n".join(str(row.get(k) or "") for k in ("title", "text")))
    facts.update(text_facts(row))
    facts.update(preferences.layout_fields(row))
    amenities = row.get("amenities")
    if isinstance(amenities, dict):
        facts["amenities"].update({key: value for key, value in amenities.items()
                                   if key in preferences.AMENITY_LABELS and type(value) is bool})
    for _, field, _ in preferences.GARAGE_DIMENSIONS:
        if preferences.valid_measurement(row.get(field)):
            facts[field] = row[field]
    fields = ("city", "area", "bedrooms", "floor", "garage", "dpe",
              "furnishing", "elevator", "parkingIncluded", "garageExtra", "agency", "agencyName",
              "agencyReference", "reference")
    for field in fields:
        value = row.get(field)
        if value in UNKNOWN:
            continue
        if field in ("elevator", "parkingIncluded") and type(value) is not bool:
            continue
        if field in ("area", "bedrooms", "floor", "garageExtra") and not numeric(value):
            continue
        if field == "furnishing" and value not in ("furnished", "unfurnished"):
            continue
        if field == "garage" and value not in ("closed", "garage", "space", "none"):
            continue
        if field == "dpe" and (not isinstance(value, str) or value.upper() not in tuple("ABCDEFG")):
            continue
        if field in ("area", "bedrooms", "garageExtra") and value < 0:
            continue
        facts[field] = value.upper() if field == "dpe" else value
    original = unicodedata.normalize("NFKC", str(row.get("text") or "")).lower()
    optional = re.search(r"\b(?:garage|box)(?: (?:fermé|privatif|individuel)){0,2} "
                         r"(?:est )?(?:en sus|en supplément|en option|facultatif)\b", original)
    if optional and not re.search(r"\b(?:sans|aucun|aucune|pas de) $", original[:optional.start()]):
        facts["parkingIncluded"] = False
        if facts.get("garage") in ("unknown", None):
            facts["garage"] = "closed" if "fermé" in optional[0] else "garage"
        # Le prix doit suivre directement la clause du supplément, sans traverser une phrase.
        surcharge = re.match(r"[ :,(]*(?:de |à |pour )?(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:€|euros?)",
                             original[optional.end():optional.end()+45])
        if surcharge and "garageExtra" not in facts:
            facts["garageExtra"] = float(surcharge.group(1).replace(",", "."))
    listed = row.get("price")
    if numeric(listed) and listed > 0:
        basis = row.get("price_basis") or row.get("priceBasis")
        facts.update(listedPrice=listed, priceBasis=basis if basis in ("CC", "HC") else None)
        if row.get("priceParserVersion") == PRICE_PARSER_VERSION:
            facts["priceParserVersion"] = PRICE_PARSER_VERSION
    facts.update(lease.listing_facts(row, observed_on))
    return facts


def assess_listing(row, settings):
    """Résultat reproductible à partir des faits de la fiche et du profil courant."""
    criteria = preferences.validate(settings.get("criteria", {}))
    listed = row.get("listedPrice")
    if not numeric(listed):
        listed = row.get("price")
        # Les anciens suivis live ne distinguaient pas toujours le prix affiché du total avec garage.
        extra = row.get("garageExtra")
        if (row.get("origin") == "live" and row.get("scoreMode") != "profile" and row.get("parkingIncluded") is False
                and numeric(listed) and numeric(extra) and 0 <= extra < listed):
            listed = round(listed - extra, 2)
    basis = row.get("priceBasis") or row.get("price_basis")
    total = listed if numeric(listed) and listed > 0 and basis == "CC" else None
    if total is not None and preferences.parking_required(criteria) and row.get("parkingIncluded") is False:
        extra = row.get("garageExtra")
        total = round(total + extra, 2) if numeric(extra) and extra >= 0 else None
    prices = dict(price=total, listedPrice=listed, priceBasis=basis)
    layout = preferences.layout_fields(row)
    terms = lease.listing_facts(row)
    match = preferences.evaluate({**row, **layout, **prices, **terms}, settings)
    budget = match["budget"]
    requirements = match["requirementCount"]
    wanted = len(match["preferences"])
    preference_weight = 15 if wanted else 0
    budget_weight = 30 if requirements else 100 - preference_weight
    details = {}
    def give(key, points, maximum, evidence):
        details[key] = dict(points=points, max=maximum, evidence=evidence)

    target = settings.get("budgetTarget")
    limit = settings.get("budgetMax")
    budget_points = 0
    if budget["result"] is True:
        budget_points = budget_weight
        if numeric(target) and numeric(limit) and limit > target and total > target:
            # Du budget cible au plafond, la composante décroît jusqu'à la moitié.
            budget_points = round(budget_weight * (1 - 0.5 * (total - target) / (limit - target)))
    give("budget", budget_points, budget_weight, budget["label"])
    if requirements:
        weight = 100 - budget_weight - preference_weight
        hits = len(match["matched"]) - int(budget["result"] is True)
        give("requirements", round(weight * hits / requirements), weight,
             f"{hits} exigence(s) documentée(s) sur {requirements}, hors budget.")
    if wanted:
        hits = match["preferenceHits"]
        give("preferences", round(preference_weight * hits / wanted), preference_weight,
             f"{hits} préférence(s) documentée(s) sur {wanted}.")
    coverage = (len(match["matched"]) + len(match["conflicts"]) + match["preferenceKnown"]) / (1 + requirements + wanted)
    confidence = "high" if coverage == 1 else "medium" if coverage >= 0.5 else "low"
    status = match["status"]
    if row.get("verification") == "unavailable":
        status, confidence = "unavailable", "low"
    elif row.get("origin") == "live" and row.get("verification") in ("unverified", "blocked"):
        # A failed refresh cannot turn a previously documented short lease into an annual lead.
        status, confidence = ("excluded" if match["leaseConflict"] else "review"), "low"
    return dict(**prices, **layout, **terms, match=match, status=status, score=sum(v["points"] for v in details.values()),
                scoreDetails=details, scoreWeights={k: v["max"] for k, v in details.items()},
                scoreBreakdown={k: v["points"] for k, v in details.items()}, scoreMode="profile",
                confidence=confidence)


def latest_index(known):
    index = {}
    # Les suivis live existants sont prioritaires sur leur photographie historique.
    for row in sorted(known, key=lambda x: x.get("origin") == "live"):
        for key in identity_keys(row):
            index[key] = row
    return index


def lookup(index, *rows):
    matches = {index[k]["id"]: index[k] for r in rows for k in identity_keys(r) if k in index}
    if not matches:
        return None
    live = [r for r in matches.values() if r.get("origin") == "live"]
    if len(live) == 1:
        return live[0]
    return next(iter(matches.values())) if len(matches) == 1 else None


def live_id(previous, url):
    if previous.get("origin") in ("live", "manual"):
        return previous["id"]
    stable = previous.get("id") or normalize_url(url)
    return "live-" + hashlib.sha256(stable.encode()).hexdigest()[:20]


def observation(source, candidate, previous, settings, checked_at):
    """Retourne la version live. Le dépôt historique est conservé tel quel."""
    outcome = source["outcome"]
    old = previous or {}
    if old.get("origin") == "manual":
        return None
    if outcome != "active" and not previous:
        return None
    if outcome in ("blocked", "unverified") and old.get("origin") != "live":
        return None
    link = source.get("url") if outcome == "active" else None
    link = link if normalize_url(link) else old.get("url") or candidate["url"]
    # Reconstituer les faits à chaque lecture publiée. Une valeur ancienne ne prouve
    # aucun critère de l'annonce actuelle. Seule l'identité survit au rafraîchissement.
    row = dict(old) if outcome != "active" else {}
    row["id"] = live_id(old, link)
    if old.get("origin") != "live" and old.get("id"):
        row["baselineId"] = old["id"]
    elif old.get("baselineId"):
        row["baselineId"] = old["baselineId"]
    row.update(origin="live", url=link, checkedAt=checked_at, verification=outcome,
               firstSeenAt=old.get("firstSeenAt") or checked_at)
    row["aliases"] = sorted((all_urls(old) | all_urls(source) | all_urls(candidate)) - {link})
    if outcome != "active":
        if outcome == "unavailable":
            row.update(status="unavailable", confidence="low")
        else:
            row.update(assess_listing(row, settings))
        row["verificationNote"] = source.get("reason") or "Contrôle non concluant."
        return row
    facts = fresh_facts(source, observed_on=checked_at[:10])
    row.update(facts, seenAt=checked_at, verificationNote="Fiche publiée. Disponibilité auprès du bailleur à confirmer.")
    row["title"] = source.get("title") or candidate.get("title") or "Annonce de location"
    row["city"] = source.get("city") or candidate.get("city")
    row["source"] = source.get("source") or candidate.get("source") or old.get("source")
    refs = publisher_refs(source) or publisher_refs(candidate) or publisher_refs(old)
    if refs:
        row["publisherRefs"] = sorted(refs)
    row.setdefault("garage", "unknown")
    for field in ("area", "bedrooms", "floor"):
        row.setdefault(field, None)
    row.update(assess_listing(row, settings))
    row["notes"] = " · ".join(row["match"]["conflicts"] + row["match"]["missing"])
    row["notesMode"] = "automated"
    if (numeric(old.get("price")) and numeric(row.get("price")) and old["price"] != row["price"]
            and not needs_price_recheck(old)):
        row["previousPrice"] = old["price"]
    return row


def changed(old, updated, outcome):
    if outcome == "unavailable":
        return old.get("status") != "unavailable"
    if outcome != "active":
        return False
    if old.get("status") == "unavailable":
        return True
    for field in ("listedPrice", "priceBasis", "garageExtra", "garage", "area", "bedrooms", "floor",
                  "parkingIncluded", "furnishing", "elevator", "amenities", "longTerm", "seasonal", "leasePeriod", "secondaryOnly", "availableFrom", "dpe",
                  "garageLength", "garageWidth", "garageDoorWidth", "rooms", "propertyType"):
        before, after = old.get(field), updated.get(field)
        if field == "floor" and isinstance(before, str):
            match = re.fullmatch(r"(\d+)(?:er|e|eme)?(?:/\d+)?", fold(before).replace(" ", "/"))
            if match:
                before = int(match.group(1))
        if before != after:
            return True
    return False


def run(settings, known, discover_fn, inspect_fn, emit, save):
    stats = dict(status="failed", discovered=0, verified=0, new=0, changed=0, failures=0,
                 blocked=0, unverified=0, unavailable=0, outside=0, duplicates=0,
                 truncated=0, checkedUrls=[], warnings=[])
    allowed = {fold(city): city for city in settings.get("communes", [])}
    zones = {z: [c for c in cities if fold(c) in allowed] for z, cities in settings.get("zones", {}).items()}
    zones = {z: cities for z, cities in zones.items() if cities}
    if not zones:
        stats["error"] = "Aucune commune sélectionnée dans un secteur."
        return stats
    zone_diagnostics = {z: {} for z in zones}
    criteria = settings.get("criteria", {})
    coverage = TownCoverage(allowed.values(), criteria.get("propertyType", "any"), settings.get("_saveCoverage"))
    dns_domains = set()
    def warn(msg):
        # La découverte et l’inspection transmettent le même diagnostic, préfixé par leur URL.
        _, marker, detail = str(msg).partition(DNS_FAILURE)
        if marker:
            host, delimiter, _ = detail.partition(" ;")
            if delimiter and re.fullmatch(r"[a-z0-9.-]+", host, re.I):
                dns_domains.add(host.lower().removeprefix("www."))
        stats["failures"] += 1
        stats["warnings"].append(str(msg)[:500])
    def find(zone, cities):
        stage = "Recherche " + zone
        emit(stage, "running", ", ".join(cities))
        def progress(detail):
            emit(stage, "running", str(detail))
        if discover_fn is discover:
            return discover_fn(zone, cities, progress, property_type=criteria.get("propertyType", "any"),
                               criteria=criteria, recent_checks=settings.get("_recentChecks", ()),
                               diagnostics=zone_diagnostics[zone], deferred_urls=settings.get("_deferredUrls", ()),
                               on_catalogue=coverage.record, allowed_cities=settings.get("communes", []))
        return discover_fn(zone, cities, progress)
    gathered = {}
    incomplete_cities = set()
    blocked_urls, uncertain_urls, uninspected_urls = set(), set(), set()
    with ThreadPoolExecutor(max_workers=min(3, len(zones))) as workers:
        futures = {workers.submit(find, zone, cities): zone for zone, cities in zones.items()}
        for future in as_completed(futures):
            zone = futures[future]
            try:
                rows, warnings = future.result()
                gathered[zone] = rows
            except Exception as exc:
                stats["siteErrorsPartial"] = True
                incomplete_cities.update(zones[zone])
                warnings = [f"Recherche impossible ({type(exc).__name__})."]
            report = zone_diagnostics[zone]
            for url, problem in report.get("detailErrors", {}).items():
                coverage.detail_error(url, selected_city(problem.get("city"), allowed), problem["reason"])
                if problem["outcome"] == "blocked":
                    blocked_urls.add(normalize_url(url))
            uncertain_urls.update(normalize_url(url) for url in report.get("detailUncertain", ()))
            uninspected_urls.update(normalize_url(url) for url in report.get("uninspectedDetails", ()))
            for message in warnings:
                warn(f"{zone} · {message}")
            emit("Recherche " + zone, "warning" if warnings else "completed",
                 f"{len(gathered.get(zone, []))} lien(s). " + " ".join(map(str, warnings))[:350])
    recent = settings.get("_recentChecks", [])
    if isinstance(recent, dict):
        recent = sorted(recent, key=lambda url: str(recent[url]))
    ranks = {normalize_url(url): pos for pos, url in enumerate(recent or []) if isinstance(url, str)}
    def rotation(row):
        return (max((ranks.get(normalize_url(u), -1) for u in all_urls(row)), default=-1),
                row.get("checkedAt") or "", row.get("id") or "")
    targets = []
    by_key = {}
    quota_used = dict.fromkeys(zones, 0)
    candidates = [(zone, row) for zone in zones for row in gathered.get(zone, []) if isinstance(row, dict)]
    def needs_inspection(row):
        return row.get("_inspectedByDiscovery") is not True or row.get("outcome") != "active"
    # Prefer the verified detail when another source supplied a bare link to the same property.
    for zone, candidate in sorted(candidates, key=lambda pair: (needs_inspection(pair[1]), rotation(pair[1]))):
        if not normalize_url(candidate.get("url")):
            continue
        keys = identity_keys(candidate)
        existing = next((by_key[k] for k in keys if k in by_key), None)
        if existing is not None:
            existing["aliases"] = sorted((all_urls(existing) | all_urls(candidate)) - {existing["url"]})
            by_key.update({k: existing for k in keys})
            stats["duplicates"] += 1
            continue
        if needs_inspection(candidate):
            if quota_used[zone] >= REGION_LIMIT:
                stats["truncated"] += 1
                uninspected_urls.add(normalize_url(candidate["url"]))
                continue
            quota_used[zone] += 1
        chosen = dict(candidate)
        targets.append(chosen)
        by_key.update({k: chosen for k in keys})
    stats["discovered"] = len(targets)
    current_discovery = {id(target) for target in targets}
    index = latest_index(known)
    removed = {url: reason for report in zone_diagnostics.values() for url, reason in report.get("retiredListings", {}).items()}
    retired_urls = set(removed)
    retired_urls.update(url for report in zone_diagnostics.values() for url in report.get("retiredCatalogues", []))
    deferred = set(settings.get("_deferredUrls", ()))
    # Apply freshly observed withdrawals to saved listings even when their turn
    # in the ordinary stock rotation is later. Other aliases may still be live.
    for url in removed:
        old = lookup(index, {"url": url})
        if (old and old.get("origin") != "manual" and selected_city(old.get("city"), allowed)
                and not any(k in by_key for k in identity_keys(old))):
            targets.append(old)
            by_key.update({k: old for k in identity_keys(old)})
    saved_stock = 0
    for old in sorted(known, key=lambda row: (not needs_price_recheck(row), rotation(row))):
        if old.get("origin") == "manual":
            continue
        if saved_stock >= STOCK_LIMIT:
            break
        if not selected_city(old.get("city"), allowed) or not normalize_url(old.get("url")):
            continue
        if all_urls(old) <= deferred:
            continue
        keys = identity_keys(old)
        if any(k in by_key for k in keys):
            continue
        targets.append(old)
        by_key.update({k: old for k in keys})
        saved_stock += 1
    emit("Vérification des fiches", "running", f"{len(targets)} fiche(s) individuelles à contrôler.")
    def inspect_one(url):
        if url in removed:
            return {"outcome": "unavailable", "reason": removed[url], "url": url}
        try:
            if inspect_fn is inspect_listing:
                result = inspect_fn(url, communes=settings.get("communes", []))
            else:
                result = inspect_fn(url)
            if not isinstance(result, dict) or result.get("outcome") not in STATUS:
                raise ValueError("Format de réponse inconnu")
            return dict(result, url=result.get("url") or url)
        except Exception as exc:
            return {"outcome": "unverified", "siteError": True, "reason": f"Lecture impossible ({type(exc).__name__})."}
    def inspect(target):
        if (id(target) in current_discovery and target.get("_inspectedByDiscovery") is True
                and target.get("outcome") == "active"):
            return target, [target["url"]], []
        old = lookup(read_index, target)
        if old and old.get("origin") == "manual":
            old = None  # Les alias saisis par l’utilisateur ne sont jamais visités.
        urls = list(dict.fromkeys([target["url"], *sorted(all_urls(target) | all_urls(old or {}))]))
        attempted = []
        errors = []
        best = None
        seen_keys = set()
        for url in urls:
            key = normalize_url(url)
            if key in seen_keys or url in deferred:
                continue
            seen_keys.add(key)
            outcome = inspect_one(url)
            if outcome.get("readDeferred"):
                errors.append((url, outcome))
                continue
            attempted.append(url)
            if outcome["outcome"] == "active":
                return outcome, attempted, errors
            if outcome["outcome"] in ("blocked", "unverified"):
                errors.append((url, outcome))
                best = outcome
            else:
                errors.append((url, outcome))
                if best is None:
                    best = outcome
        return best, attempted, errors
    read_index = index.copy()
    pending = {}
    verified = set()
    retired = {live_id({}, url) for url in removed if not lookup(index, {"url": url})}
    with ThreadPoolExecutor(max_workers=3) as workers:
        # L'ordre stable garantit des identifiants reproductibles même par syndication.
        for candidate, (source, attempted, errors) in zip(targets, workers.map(inspect, targets)):
            stats["checkedUrls"].extend(attempted)
            for failed_url, failed in errors:
                if failed.get("readDeferred"):
                    uninspected_urls.add(normalize_url(failed_url))
                    continue
                if failed["outcome"] == "unavailable":
                    retired_urls.add(failed_url)
                    continue
                reason = failed.get("reason") or failed["outcome"]
                if failed["outcome"] == "blocked":
                    if failed.get("siteError", True):
                        blocked_urls.add(normalize_url(failed_url))
                else:
                    uncertain_urls.add(normalize_url(failed_url))
                if failed.get("siteError", failed["outcome"] == "blocked"):
                    coverage.detail_error(failed_url, selected_city(failed.get("city"), allowed), reason)
                warn(f"{failed_url} · {reason}")
            if source is None:
                continue  # All aliases were deferred. Preserve the last observation.
            old = lookup(index, candidate, source)
            outcome = source["outcome"]
            if outcome == "unavailable":
                retired.add(live_id(old or {}, candidate["url"]))
                if source.get("url"):
                    retired_urls.add(source["url"])
            elif outcome == "active":
                city = source.get("city") or (candidate.get("city") if id(candidate) in current_discovery else None)
                if not city:
                    uncertain_urls.add(normalize_url(candidate["url"]))
                    warn(f"{candidate['url']} · Commune non établie lors de la lecture.")
                    continue
                if not selected_city(city, allowed):
                    stats["outside"] += 1
                    continue
            if old and old.get("origin") == "manual":
                if outcome == "active":
                    verified.add(old["id"])
                    coverage.verify(selected_city(city, allowed), old["id"])
                stats["duplicates"] += 1
                continue
            updated = observation(source, candidate, old, settings, now())
            if updated is None:
                continue
            listing_id = updated["id"]
            original = old
            if outcome == "active":
                verified.add(listing_id)
                coverage.verify(selected_city(city, allowed), listing_id)
            if listing_id in pending:
                # Deux portails peuvent révéler le même mandat seulement après la
                # lecture des fiches. Garder une observation cohérente et ses deux liens.
                original, earlier = pending[listing_id]
                stats["duplicates"] += 1
                aliases = all_urls(earlier) | all_urls(updated)
                if earlier.get("verification") == "active":
                    updated = earlier
                updated["aliases"] = sorted(aliases - {updated["url"]})
            pending[listing_id] = (original, updated)
            for key in identity_keys(updated):
                index[key] = updated
    for original, row in pending.values():
        if save(row) is False:
            stats["duplicates"] += 1
        elif original is None:
            stats["new"] += 1
        elif changed(original, row, row["verification"]):
            stats["changed"] += 1
    stats["verified"] = len(verified)
    stats["unavailable"] = len(retired - verified)
    stats["retiredUrls"] = sorted(retired_urls)
    stats["coverage"] = coverage.snapshot()
    for row in stats["coverage"]:
        if row["city"] in incomplete_cities:
            row["siteErrorsPartial"] = True
    stats["siteErrors"] = coverage.site_errors()
    stats["blocked"] = len(blocked_urls)
    stats["unverified"] = len(uncertain_urls)
    catalogue_states = [info["state"] for report in zone_diagnostics.values()
                        for info in report.get("catalogues", {}).values()]
    only_empty = (bool(catalogue_states) and all(state == "empty" for state in catalogue_states)
                  and all(row["cataloguesRead"] for row in stats["coverage"]))
    discovered_urls = (url for report in zone_diagnostics.values() for url in report.get("attemptedDetails", ()))
    stats["checkedUrls"] = list(dict.fromkeys([*discovered_urls, *stats["checkedUrls"]]))
    uninspected_urls.difference_update(normalize_url(url) for url in stats["checkedUrls"])
    stats["detailsNotInspected"] = len(uninspected_urls)
    if not targets and dns_domains:
        emit("Vérification des fiches", "warning", "La collecte n’a fourni aucun lien à vérifier après les erreurs DNS.")
    else:
        emit("Vérification des fiches", "warning" if stats["blocked"] or stats["unverified"] else "completed",
             f"{stats['verified']} fiche(s) publiée(s), {stats['unavailable']} retrait(s), {stats['blocked']} accès bloqué(s), {stats['unverified']} contrôle(s) incertain(s).")
    if stats["truncated"]:
        warn(f"{stats['truncated']} lien(s) au-delà de la limite régionale de {REGION_LIMIT}.")
    if stats["verified"]:
        stats["status"] = "partial" if stats["failures"] or not stats["discovered"] else "completed"
    elif stats["unavailable"] or stats["outside"]:
        stats.update(status="partial", error="Aucune fiche publiée dans le périmètre lors du contrôle des liens.")
    elif only_empty and not stats["failures"] and not any(report.get("attemptedDetails") for report in zone_diagnostics.values()):
        stats.update(status="completed", summary="Tous les catalogues consultés indiquent explicitement zéro résultat local.")
    elif stats["failures"]:
        stats["error"] = "Aucune fiche individuelle vérifiable pendant cette recherche."
    else:
        stats.update(status="partial", error="Aucune fiche vérifiable trouvée dans le périmètre interrogé.")
    if not stats["verified"] and len(dns_domains) >= 2:
        stats["networkIssue"] = "dns"
        stats["error"] = (f"La résolution DNS a échoué pour {len(dns_domains)} domaines. "
                          "Aucune fiche n’a pu être vérifiée dans le périmètre. "
                          "Le nombre de logements disponibles reste inconnu.")
    emit("Consolidation", stats["status"], stats.get("error") or stats.get("summary")
         or f"{stats['new']} nouveauté(s), {stats['changed']} changement(s).")
    return stats
