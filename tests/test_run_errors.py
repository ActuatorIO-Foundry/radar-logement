import unittest
from unittest.mock import patch

from radar import pipeline
from radar.coverage import TownCoverage
from radar.discover import discover
from radar.public_http import AccessError, ReadDeferred, Reply


class RunErrorsTest(unittest.TestCase):
    def test_errors_from_discovery_and_stock_count_each_site_and_blocked_url_once(self):
        towns = ["Toulon", "Bandol"]
        settings = {"communes": towns, "zones": {t: [t] for t in towns}, "criteria": {"propertyType": "apartment"}}
        catalogue = "https://www.agencejoly.com/location/1"
        blocked = "https://www.agencejoly.com/location/1-toulon/appartement/1-bloque/"
        reread = "https://www.agencejoly.com/location/1-toulon/appartement/2-relu/"
        pending = "https://www.agencejoly.com/location/1-toulon/appartement/3-en-attente/"
        links = "".join(f'<a href="{url}">Appartement</a>' for url in (blocked, reread, pending))
        def pages(url):
            if url == catalogue:
                return Reply(url, 200, {}, links)
            if url == blocked:
                raise AccessError("Accès refusé par robots.txt.", "blocked")
            if url in (reread, pending):
                raise ReadDeferred()
            self.fail(f"Lecture inattendue pendant la découverte : {url}")
        old = [{"id": u, "origin": "live", "city": "Toulon", "url": u} for u in (blocked, reread)]
        def inspect(url):
            if url == blocked:
                return {"outcome": "blocked", "siteError": True, "reason": "Accès refusé par robots.txt."}
            return {"outcome": "unverified", "reason": "Données insuffisantes."}
        with patch("radar.discover.catalogues", return_value=[catalogue]), \
             patch("radar.discover.read_page", side_effect=pages):
            stats = pipeline.run(settings, old, discover, inspect, lambda *args: None, lambda row: None)
        self.assertEqual(stats["blocked"], 1)
        self.assertEqual(stats["unverified"], 1)
        self.assertEqual(stats["detailsNotInspected"], 1)
        self.assertEqual(stats["siteErrors"], [{"site": "Agence Joly", "reasons": ["Fiche · Accès refusé par robots.txt."]}])
        self.assertTrue(all(not row["siteErrors"] for row in stats["coverage"]))

    def test_postponed_refresh_preserves_previous_observation(self):
        url = "https://www.orpi.com/annonce-location-appartement-toulon-test/"
        old = {"origin": "live", "id": "test", "url": url, "city": "Toulon", "checkedAt": "2026-10-01"}
        profile = {"communes": ["Toulon"], "zones": {"Centre": ["Toulon"]}}
        result = {"outcome": "blocked", "readDeferred": True, "siteError": False, "reason": "Temporisation."}
        stats = pipeline.run(profile, [old], lambda *args: ([], []), lambda _: result,
                             lambda *args: None, lambda row: self.fail("Observation différée écrasée"))
        self.assertEqual((stats["blocked"], stats["unverified"], stats["siteErrors"]), (0, 0, []))
        self.assertEqual((stats["checkedUrls"], stats["detailsNotInspected"]), ([], 1))

    def test_partial_catalogue_counts_both_the_read_page_and_the_source_error(self):
        coverage = TownCoverage(["Toulon"], "apartment")
        url = "https://www.orpi.com/location-immobiliere-toulon/louer-appartement/"
        coverage.record(url, {"state": "attempted"})
        issues = [{"state": "failed", "errorUrl": url+"?page=2", "reason": "HTTP 503."},
                  {"state": "blocked", "errorUrl": url+"?page=3", "reason": "HTTP 403."}]
        coverage.record(url, {**issues[0], "pagesRead": 1, "pageIssues": issues})
        row, = coverage.snapshot()
        self.assertEqual((row["cataloguesRead"], row["cataloguesSkipped"]), (1, 0))
        self.assertEqual(row["siteErrors"], [{"site": "Orpi", "reasons": ["Catalogue · HTTP 403.", "Catalogue · HTTP 503."]}])
