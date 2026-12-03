import tempfile
import unittest
from unittest.mock import patch

from radar.discover import MAX_PER_CATALOGUE, _parking, discover, prioritize_catalogue_links
from radar.pipeline import REGION_LIMIT, assess_listing, fresh_facts, run
from radar.public_http import Reply
from radar.seed import default_settings
from radar.store import Store, encode


class DiscoverySelectionTests(unittest.TestCase):
    def test_promising_links_beyond_first_catalogue_cards_and_rotation(self):
        agency = [(f"https://agence.example/{i}", "Appartement studio") for i in range(MAX_PER_CATALOGUE)]
        t3 = ("https://agence.example/bien", "Appartement F3")
        t3_other_agency = ("https://autre.example/bien", "Appartement 3 pièces")
        no_hint = ("https://autre.example/location/2", "Voir la fiche")
        pools = [agency + [t3], [t3_other_agency, no_hint]]
        criteria = {"minBedrooms": 2, "minRooms": 1, "maxRooms": 3}
        first = prioritize_catalogue_links(pools, criteria, [])
        self.assertEqual(first[:3], [t3[0], t3_other_agency[0], no_hint[0]])
        self.assertEqual(len([url for url in first if "agence.example" in url]), MAX_PER_CATALOGUE)
        following = prioritize_catalogue_links(pools, criteria, first)
        self.assertEqual(following[0], agency[-1][0])
        self.assertIn(no_hint[0], following)

    def test_inconclusive_detail_pages_still_participate_in_next_rotation(self):
        catalogue = "https://www.orpi.com/location-immobiliere-toulon/louer-appartement/"
        detail = "https://www.orpi.com/annonce-location-appartement-toulon-exemple/"
        html = f'<h1>Locations à Toulon</h1><a href="{detail}">Appartement T3 à Toulon</a>'
        page = Reply(catalogue, 200, {"Content-Type": "text/html"}, html)
        report = {}
        with (
            patch("radar.discover.catalogues", return_value=[catalogue]),
            patch("radar.discover.read_page", return_value=page),
            patch("radar.discover.inspect_listing", return_value={"outcome": "blocked", "reason": "HTTP 403"}),
        ):
            rows, warnings = discover("Centre", ["Toulon"], lambda *_: None, diagnostics=report)
        self.assertEqual(rows, [])
        self.assertTrue(any("HTTP 403" in note for note in warnings))
        self.assertEqual(report["attemptedDetails"], [detail])

    def test_consolidation_keeps_every_read_active_detail_without_another_request(self):
        profile = {"communes": ["Toulon"], "zones": {"Centre": ["Toulon"]}, "budgetMax": 950}
        details = [{"url": f"https://agence.example/location/{index}", "city": "Toulon",
                    "_inspectedByDiscovery": True, "outcome": "active", "price": 745, "price_basis": "CC"}
                   for index in range(REGION_LIMIT + 10)]
        raw_duplicate = {"url": details[0]["url"]}
        calls, saved = [], []
        def unexpected_request(url):
            calls.append(url)
            return {"outcome": "unverified"}
        stats = run(profile, [], lambda *args: ([raw_duplicate, *details], []), unexpected_request,
                    lambda *args: None, saved.append)
        self.assertEqual(calls, [])
        self.assertEqual((stats["verified"], stats["duplicates"], stats["truncated"]), (len(details), 1, 0))
        self.assertEqual({row["url"] for row in saved}, {row["url"] for row in details})

    def test_garage_dimensions_are_conditional_when_a_parking_space_is_enough(self):
        criteria = {"parking": "space", "minGarageLength": 5.2, "minGarageWidth": 2.7,
                    "minBedrooms": 2, "groundFloor": "allow", "leasePeriod": "any"}
        profile = {"budgetMax": 950, "budgetTarget": 750, "criteria": criteria}
        row = {"price": 745, "priceBasis": "CC", "garage": "space", "bedrooms": 2}
        self.assertEqual(assess_listing(row, profile)["status"], "candidate")
        self.assertEqual(assess_listing(dict(row, garage="none"), profile)["status"], "excluded")
        self.assertEqual(assess_listing(dict(row, garage="closed"), profile)["status"], "review")
        self.assertEqual(assess_listing(dict(row, garage="closed", garageWidth=2.5), profile)["status"], "excluded")
        self.assertEqual(assess_listing(dict(row, bedrooms=None, rooms=1), profile)["status"], "excluded")
        self.assertEqual(assess_listing(dict(row, bedrooms=None, rooms=3), profile)["status"], "review")
        ambiguous = assess_listing(dict(row, bedrooms=2, rooms=2), profile)
        self.assertEqual(ambiguous["status"], "review")
        self.assertTrue(any("agencement à confirmer" in note for note in ambiguous["match"]["missing"]))

    def test_labelled_bedrooms_and_explicit_parking_negatives(self):
        text = "Une chambre avec placard et une deuxième attenante au séjour. Nombre de chambre(s) : 2."
        self.assertEqual(fresh_facts({"text": text})["bedrooms"], 2)
        self.assertEqual(fresh_facts({"text": "Une chambre avec balcon. Deux chambres au total."})["bedrooms"], 2)
        self.assertEqual(_parking("appartement propose sans place de stationnement"), "none")
        self.assertEqual(_parking("aucune place de parking privative"), "none")
        self.assertEqual(_parking("place de stationnement privative"), "space")

    def test_existing_database_is_reassessed_once_and_personal_details_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory, [], default_settings())
            profile = store.update_settings({"communes": ["Toulon"], "criteria": {
                "parking": "space", "minGarageLength": 5.2, "minGarageWidth": 2.7,
                "minBedrooms": 2, "groundFloor": "allow", "leasePeriod": "any"}})
            row = {"origin": "live", "verification": "active", "id": "test-location", "city": "Toulon",
                   "url": "https://agence.example/location/2", "listedPrice": 720, "priceBasis": "CC",
                   "garage": "space", "bedrooms": 2, "notes": "Visite vendredi", "status": "excluded"}
            run = store.create_run()
            store.recover()
            history = store.get_run(run["id"])
            with store.connection() as db:
                db.execute("DELETE FROM meta WHERE key='profileScoringVersion'")
                db.execute("INSERT INTO listings VALUES (?,?)", (row["id"], encode(row)))
            upgraded = Store(directory, [], default_settings())
            listing, = upgraded.listings()
            self.assertEqual((listing["status"], listing["notes"]), ("candidate", "Visite vendredi"))
            self.assertEqual(upgraded.settings(), profile)
            self.assertEqual(upgraded.get_run(run["id"]), history)
            with patch.object(Store, "_refresh_listings", side_effect=AssertionError("repeated migration")):
                self.assertEqual(Store(directory, [], default_settings()).listings(), [listing])
