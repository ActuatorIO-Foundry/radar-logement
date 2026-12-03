"""Fresh installations and upgrades keep the user's own search area."""
import tempfile
import unittest
from unittest.mock import patch

from radar import __version__, preferences
from radar.seed import default_settings, load_baseline
from radar.sources import CATALOGUES, CUSTOM_ZONE, catalogues, city_name
from radar.store import Store, encode


class SettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.store = Store(self.directory, load_baseline(), default_settings())

    def test_new_installation_is_empty(self):
        settings = self.store.settings()
        self.assertEqual((settings["communes"], settings["zones"]), ([], {}))
        self.assertEqual(self.store.listings(), [])
        self.assertIsNone(self.store.baseline_date())
        self.assertIsNone(self.store.metrics()["baselineDate"])
        self.assertEqual(self.store.metrics()["version"], __version__)
        settings["criteria"]["amenities"].append("oven")
        self.assertEqual(default_settings()["criteria"]["amenities"], [])

    def test_legacy_settings_inventory_and_group_names_survive_reopening(self):
        old = dict(communes=["Rennes"], zones={"Chez moi": ["Rennes"]}, budgetTarget=600, budgetMax=700)
        with self.store.connection() as db:
            db.execute("UPDATE meta SET payload=? WHERE key='settings'", (encode(old),))
        listing = dict(id="sample", origin="baseline", firstSeenAt="2024-01-02", seenAt="2024-01-05")
        self.store.save_listing(listing)
        migrated = Store(self.directory, [], default_settings())
        converted = migrated.settings()
        (anchor,) = converted.pop('geoAreas')
        self.assertEqual((anchor['code'], anchor['radiusKm']), ('35238', 0))
        self.assertEqual(converted, {**old, "criteria": preferences.defaults(), "excludedCommuneCodes": []})
        self.assertEqual(migrated.listings(), [listing])
        self.assertEqual(migrated.baseline_date(), "2024-01-02")

    def test_custom_communes_and_partial_settings_round_trip(self):
        settings = self.store.update_settings({"communes": ["Rennes", "rennes", "Ollioules", "Lyon 3e"]})
        self.assertEqual(settings["communes"], ["Rennes", "Ollioules", "Lyon 3"])
        self.assertEqual(settings["zones"], {CUSTOM_ZONE: ["Rennes", "Lyon 3"], "Centre": ["Ollioules"]})
        self.store.update_settings({"criteria": {"minArea": 32, "amenities": ["oven"]}})
        self.store.update_settings({"criteria": {"minBedrooms": 0}})
        with self.assertRaises(ValueError):
            self.store.update_settings({"communes": ["Lille", "Rennes/../../exemple"]})
        reopened = Store(self.directory, [], default_settings()).settings()
        self.assertEqual(reopened["communes"], settings["communes"])
        self.assertEqual(reopened["zones"], settings["zones"])
        self.assertEqual(reopened["criteria"]["minArea"], 32)
        self.assertEqual(reopened["criteria"]["minBedrooms"], 0)
        self.assertEqual(reopened["criteria"]["amenities"], ["oven"])

    def test_start_requires_a_saved_commune(self):
        with self.assertRaisesRegex(ValueError, "commune"):
            self.store.create_run()
        self.assertEqual(self.store.runs(), [])
        self.store.update_settings({"communes": ["Nantes"]})
        self.assertEqual(self.store.create_run()["settings"]["communes"], ["Nantes"])

    def test_refresh_updates_all_matches_and_preserves_verification_and_user_notes(self):
        self.store.update_settings({"communes": ["Rennes"]})
        facts = dict(city="Rennes", area=55, bedrooms=2, floor=1, longTerm=True,
                     priceBasis="CC", listedPrice=710)
        active = dict(facts, id="a", origin="live", verification="active", notesMode="automated")
        manual = dict(facts, id="b", origin="manual", verification="manual", notes="À visiter")
        archived = dict(id="c", origin="baseline", status="candidate", score=82)
        for row in (active, manual, archived, dict(active, id="d", verification="unavailable"),
                    dict(active, id="e", verification="blocked")):
            self.store.save_listing(row)
        self.assertEqual(self.store.metrics()["liveCandidates"], 1)
        self.store.update_settings({"criteria": {"minArea": 60}})
        results = {r["id"]: r for r in self.store.listings()}
        self.assertEqual(results["c"], archived)
        self.assertEqual(results["b"]["notes"], "À visiter")
        self.assertEqual(results["a"]["status"], "excluded")
        self.assertEqual(results["b"]["status"], "excluded")
        self.assertEqual(results["e"]["status"], "review")
        self.assertEqual(results["d"]["status"], "unavailable")
        self.assertIn("60", results["a"]["notes"])
        self.assertEqual(self.store.metrics()["liveCandidates"], 0)

        # A previous search can finish after the profile was edited.
        running_copy = {**active, "status": "candidate"}
        self.store.save_listing(running_copy)
        self.assertEqual(self.store.metrics()["liveCandidates"], 0)
        self.store.update_settings({"criteria": {"minArea": 40}})
        self.assertEqual(self.store.metrics()["liveCandidates"], 1)

    def test_changing_city_reclassifies_without_collecting_again(self):
        self.store.update_settings({"communes": ["Lyon"]})
        self.store.save_listing(dict(id="a", city="Lyon 3", origin="live", verification="active",
                                     bedrooms=2, floor=1, longTerm=True, listedPrice=700, priceBasis="CC"))
        self.store.update_settings({"communes": ["Lyon 3"]})
        self.assertEqual(self.store.metrics()["liveCandidates"], 1)
        self.store.update_settings({"communes": ["Lyon 4"]})
        self.assertEqual(self.store.metrics()["liveCandidates"], 0)
        self.assertIn("Commune", " ".join(self.store.listings()[0]["match"]["conflicts"]))

    def test_manual_capture_during_a_search_wins_in_the_save_transaction(self):
        manual = dict(id="manual-a", city="Lille", origin="manual", notes="ma visite",
                      url="https://exemple.invalid/a?utm_source=alert")
        self.store.save_listing(manual)
        saved = self.store.save_listing(dict(id="live-a", origin="live", verification="active",
                                             url="https://autre.invalid/a",
                                             aliases=["http://www.exemple.invalid/a"]))
        self.assertIs(saved, False)
        self.assertEqual([(r["id"], r["notes"]) for r in self.store.listings()], [("manual-a", "ma visite")])

    def test_refresh_error_rolls_back_settings_and_scores_together(self):
        self.store.save_listing(dict(id="a", origin="manual", city="Lille", area=41))
        previous_settings = self.store.settings()
        previous_rows = self.store.listings()
        with patch("radar.pipeline.assess_listing", side_effect=ValueError("test")), self.assertRaises(ValueError):
            self.store.update_settings({"criteria": {"minArea": 35}})
        self.assertEqual(self.store.settings(), previous_settings)
        self.assertEqual(self.store.listings(), previous_rows)

    def test_catalogue_hosts_are_fixed_and_selected_by_towns(self):
        urls = catalogues("Est", ["Rennes", "Lyon 3", "L’Haÿ-les-Roses"])
        self.assertIn("https://www.orpi.com/location-immobiliere-rennes/louer-appartement/", urls)
        self.assertIn("https://www.century21.fr/annonces/location-appartement/v-lyon/", urls)
        self.assertIn("https://www.orpi.com/location-immobiliere-l-hay-les-roses/louer-maison/", urls)
        self.assertTrue(set(urls).isdisjoint(CATALOGUES["est"]))
        self.assertIn(CATALOGUES["est"][0], catalogues("Ma recherche", ["La Crau"]))
        self.assertEqual(catalogues("Centre", ["https://example.invalid"]), ())
        for invalid in ("", "Paris 21", "Rennes?ville=Lille", "Lyon 0", "127.0.0.1"):
            with self.subTest(city=invalid), self.assertRaises(ValueError):
                city_name(invalid)


if __name__ == "__main__":
    unittest.main()
