from collections import Counter
import unittest
from unittest.mock import patch

from radar import discover, pipeline, public_http
from radar.adapters import crous
from radar.seed import default_settings


HOST = "https://" + crous.DOMAIN
SEARCH = HOST + "/tools/77/search"
FLAT = HOST + "/tools/77/accommodations/13"
OUTSIDE = HOST + "/tools/77/accommodations/14"
FLAT_HTML = """<main><h1>Logement individuel - Résidence Exemple</h1>
<p>5 rue fictive 59300 VALENCIENNES</p><h2>Caractéristiques du logement</h2>
<ul><li>Superficie : 19,5 m²</li><li>Type de cohabitation : Individuel</li>
<li>Loyer : <ul><li>Individuel : 328,40 €</li></ul></li>
<li>Avance déductible du premier mois de loyer : 75 €</li><li>Équipements : Réfrigérateur</li><li>Lits : 1 lit simple</li></ul>
<a href="/login">Connectez-vous pour vérifier les disponibilités</a></main>"""


class CrousTests(unittest.TestCase):
    def test_exact_facts_ranges_and_general_pages(self):
        result = discover.parse_listing(FLAT, FLAT_HTML)
        self.assertEqual((result["city"], result["price"], result["area"]), ("Valenciennes", 328.4, 19.5))
        self.assertIsNone(result["price_basis"])
        self.assertTrue(result["amenities"]["fridge"])
        self.assertEqual(discover.parse_listing(FLAT, FLAT_HTML.replace("328,40", "1 208,90"))["price"], 1208.9)
        multiple = FLAT_HTML.replace("19,5", "de 19 à 21").replace("328,40", "de 328 à 355")
        ranged = discover.parse_listing(FLAT, multiple)
        self.assertEqual((ranged["outcome"], ranged["price"], ranged["area"]), ("active", None, None))
        self.assertEqual(discover.parse_listing(FLAT, "<h1>Les résidences</h1>")["outcome"], "unverified")
        self.assertEqual(discover.parse_listing(SEARCH, FLAT_HTML)["outcome"], "unverified")

    def test_does_not_follow_nofollow_or_leave_campaign(self):
        page = discover.Page(f'<a href="{SEARCH}" rel="nofollow">Campagne</a>'
                             f'<a href="{SEARCH}">Réessayer</a><a href="/login">Mon dossier</a>')
        self.assertEqual(discover.catalogue_links(crous.CATALOGUE_URL, page), ([], []))
        page = discover.Page('<title>Page 1 sur 3</title><a rel="nofollow" href="?page=2">Suivant</a>')
        self.assertEqual(discover.catalogue_links(SEARCH, page), ([], []))

    def test_normal_pipeline_once_for_multiple_zones_and_opt_out(self):
        profile = default_settings()
        profile.update(communes=["Valenciennes", "Angers"], zones={"A": ["Valenciennes"], "B": ["Angers"]})
        report, calls, saved = None, Counter(), []
        pages = {
            HOST + "/robots.txt": "User-agent: *\nDisallow: /login",
            crous.CATALOGUE_URL: f'<a href="{SEARCH}">Pour cette année</a><a href="/login">Dossier</a>',
            SEARCH: f'<title>Page 1 sur 2</title><h1>Campagne</h1><a href="{OUTSIDE}">Résidence du Sud</a>'
                    '<p>3 rue Exemple 06000 Nice</p>',
            SEARCH + "?page=2": f'<title>Page 2 sur 2</title><a href="{FLAT}">Résidence Exemple</a>'
                                 '<p>5 rue fictive 59300 Valenciennes</p>',
            FLAT: FLAT_HTML,
        }

        def transport(url, *args):
            calls[url] += 1
            if url not in pages:
                raise AssertionError(f"Unexpected transport request: {url}")
            return public_http.Reply(url, 200, {"Content-Type": "text/plain" if url.endswith("/robots.txt") else "text/html"}, pages[url])

        with patch.object(discover, 'catalogues', return_value=()), patch.object(public_http, '_request', side_effect=transport), \
                patch.dict(public_http._CACHE, clear=True):
            for enabled in (False, True):
                profile["criteria"]["studentHousing"] = enabled
                report = pipeline.run(profile, [], discover.discover, discover.inspect_listing, lambda *_: None, saved.append)
                if not enabled:
                    self.assertFalse(calls)
        self.assertEqual(set(calls), set(pages))
        self.assertTrue(all(count == 1 for count in calls.values()))
        self.assertEqual(report["verified"], 1)
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0]["checkedAt"])
        self.assertIn("Crous", saved[0]["source"])
