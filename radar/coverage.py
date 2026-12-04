"""Relevé de la couverture géographique d'une exécution, indépendant du classement."""
import threading
import time
from urllib.parse import urlsplit

from . import sources


CATALOGUE_ERROR_STATES = {"blocked", "failed", "gone", "not_found", "unreadable"}


def error_report(by_site):
    return [{"site": site, "reasons": sorted(by_site[site])} for site in sorted(by_site, key=str.casefold)]


def direct_catalogue_owners(cities, *, property_type="any"):
    owners = {}
    for city in cities:
        town = sources.town_name(city)
        ambiguous = sources.town_code(city) or sources._DISTRICT.fullmatch(town) or len(sources.localities.by_name(town)) > 1
        for url in sources.town_catalogues(city, property_type=property_type):
            # Les routes par nom seul peuvent agréger plusieurs homonymes ou tous les arrondissements.
            if ambiguous and urlsplit(url).hostname != "www.lesiteimmo.com":
                continue
            owners[url] = city if owners.get(url, city) == city else None
        for url in sources.var_town_catalogues(city, property_type=property_type):
            owners[url] = city if owners.get(url, city) == city else None
    return {url: city for url, city in owners.items() if city is not None}


class TownCoverage:
    def __init__(self, cities, property_type, checkpoint=None):
        self.owners = direct_catalogue_owners(cities, property_type=property_type)
        self.catalogues = {city: {} for city in cities}
        self.routes = {}
        self.verified_ids = set()
        self.verified_counts = dict.fromkeys(cities, 0)
        self.errors = {}
        self.town_errors = {}
        self.lock = threading.Lock()
        self.checkpoint = checkpoint
        self.last_save = None

    def record(self, url, info):
        city = self.owners.get(url)
        state = info["state"]
        with self.lock:
            for issue in info.get("pageIssues") or [info]:
                if issue["state"] in CATALOGUE_ERROR_STATES and issue.get("siteError", True):
                    self._error(issue.get("errorUrl") or url, city, "Catalogue", issue.get("reason") or "Lecture impossible.")
            entry = self.routes.setdefault(url, {})
            if city:
                self.catalogues[city][url] = entry
            if state == "attempted":
                entry["attempted"] = True
            elif info.get("readDeferred") and not info.get("pagesRead") and not info.get("attemptedBeforeDeferral"):
                entry["attempted"] = bool(entry.get("confirmedAttempt"))
            elif (info.get("pagesRead") or info.get("attemptedBeforeDeferral")
                  or (entry.get("attempted") and state not in {"planned", "skipped", "deferred"})):
                entry["confirmedAttempt"] = True
            if info.get("pagesRead", 0) > 0 and state != "unreadable":
                entry["read"] = True
            if state != "planned" or not entry:
                entry["state"] = state
            if info.get("reason"):
                entry["reason"] = info["reason"]
            self._checkpoint()

    def _error(self, url, city, kind, reason):
        source = sources.publisher(url)
        site = source.name if source else urlsplit(url).hostname
        if not site:
            return
        issue = f"{kind} · {reason}"
        self.errors.setdefault(site, set()).add(issue)
        if city in self.catalogues:
            self.town_errors.setdefault(city, {}).setdefault(site, set()).add(issue)

    def detail_error(self, url, city, reason):
        with self.lock:
            self._error(url, city, "Fiche", reason)
            self._checkpoint()

    def site_errors(self):
        with self.lock:
            return error_report(self.errors)

    def attempted_catalogues(self):
        with self.lock:
            return sum(bool(entry.get("attempted")) for entry in self.routes.values())

    def verify(self, city, listing_id):
        with self.lock:
            if listing_id in self.verified_ids:
                return
            self.verified_ids.add(listing_id)
            self.verified_counts[city] += 1
            self._checkpoint()

    def _checkpoint(self):
        if self.checkpoint:
            clock = time.monotonic()
            if self.last_save is None or clock - self.last_save >= 3:
                self.checkpoint(self._rows(in_progress=True), error_report(self.errors))
                self.last_save = clock

    def snapshot(self):
        with self.lock:
            return self._rows()

    def _rows(self, in_progress=False):
        rows = []
        for city, pages in self.catalogues.items():
            attempted = sum(bool(entry.get("attempted")) for entry in pages.values())
            read = sum(bool(entry.get("read")) for entry in pages.values())
            verified = self.verified_counts[city]
            status = "unattempted"
            if attempted:
                status = "failed"
                if in_progress and any(entry.get("state") == "attempted" for entry in pages.values()):
                    status = "pending"
            if read or verified:
                status = "verified" if verified else "read"
            details = []
            for url, entry in pages.items():
                if entry.get("reason"):
                    label = f"{sources.publisher(url).name} · {entry['reason']}"
                    if label not in details:
                        details.append(label)
            rows.append(dict(city=city, status=status, cataloguesPlanned=len(pages), cataloguesAttempted=attempted,
                             cataloguesRead=read, verified=verified, detail=" ".join(details),
                             cataloguesEmpty=sum(e.get("state") == "empty" for e in pages.values()),
                             cataloguesUnknown=sum(e.get("state") == "no_links" for e in pages.values()),
                             cataloguesSkipped=sum(not e.get("attempted") and
                                                   (not in_progress or e.get("state") in {"skipped", "deferred"})
                                                   for e in pages.values()),
                             siteErrors=error_report(self.town_errors.get(city, {}))))
        return rows
