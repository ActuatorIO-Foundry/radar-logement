"""Public profile, listing and history behavior for deterministic housing analysis."""
import base64
import tempfile
import unittest
from pathlib import Path

from radar.manual import add_manual
from radar.pipeline import assess_listing, fresh_facts, observation
from radar.seed import default_settings
from radar.store import Store, encode


class HousingIntelligenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name, [], default_settings())
        self.base = dict(title="Appartement", city="Lille", url="https://exemple.fr/locations/1")

    def test_bill_converts_hc_accounts_for_parking_and_distinguishes_zero_from_unknown(self):
        self.store.update_settings({"criteria": {"parking": "closed", "monthlyAid": 150, "monthlyTravel": 55}})
        listing, _ = add_manual(self.store, {**self.base, "price": 600, "priceBasis": "HC", "charges": 40,
                                             "parkingIncluded": False, "garageExtra": 45, "garage": "closed"})
        self.assertEqual(listing["monthlyCost"], {"rent": 600, "charges": 40, "housing": 640, "parking": 45,
                         "aid": 150, "travel": 55, "total": 590, "missing": []})
        self.assertEqual(listing["price"], 685)
        self.assertTrue(listing["match"]["budget"]["result"])
        self.store.update_settings({"criteria": {"monthlyAid": None, "monthlyTravel": 0}})
        bill = self.store.listings()[0]["monthlyCost"]
        self.assertIsNone(bill["total"])
        self.assertEqual(bill["missing"], ["aides estimées"])

    def test_selected_weights_and_mandatory_amenities_keep_unknowns_visible(self):
        profile = self.store.update_settings({"criteria": {"rankingWeights": {"budget": 10, "requirements": 70, "preferences": 20},
                       "requiredAmenities": ["fiber"], "amenities": ["oven", "fiber"], "maxCommuteMinutes": 25,
                       "condition": "good", "leasePeriod": "any"}})
        listing, _ = add_manual(self.store, {**self.base, "price": 600, "priceBasis": "CC", "condition": "renovated",
                                             "commuteMinutes": 15, "amenities": {"fiber": True, "oven": False}})
        self.assertEqual(listing["scoreWeights"], {"budget": 10, "requirements": 70, "preferences": 20})
        self.assertEqual((listing["score"], listing["status"]), (80, "candidate"))
        self.assertEqual(assess_listing({**listing, "amenities": {"fiber": False}}, profile)["status"], "excluded")
        incomplete = assess_listing({**listing, "condition": None, "commuteMinutes": None}, profile)
        self.assertEqual((len(incomplete["match"]["missing"]), incomplete["status"]), (2, "review"))
        for bad in ({"budget": 0, "requirements": 100, "preferences": 0},
                    {"budget": False, "requirements": 80, "preferences": 20},
                    {"budget": 20, "requirements": 20, "preferences": 20}):
            with self.assertRaises(ValueError):
                self.store.update_settings({"criteria": {"rankingWeights": bad}})
        self.assertEqual(self.store.settings(), profile)

    def test_history_distinguishes_unavailable_price_changes_and_failed_refreshes(self):
        row = dict(id="L", origin="live", verification="active", checkedAt="2026-03-01T10:00:00Z",
                   **self.base, listedPrice=700, priceBasis="CC")
        for day, verification, price, extra in [
            (1, "active", 700, {}), (2, "blocked", 700, {}),
            (3, "active", 640, {"aliases": ["https://seconde.fr/location/1"]}),
            (4, "unavailable", 640, {}), (5, "unverified", 640, {}), (6, "active", 640, {}),
        ]:
            row.update(extra, checkedAt=f"2026-03-{day:02d}T10:00:00Z", verification=verification, listedPrice=price)
            self.store.save_listing(row)
        self.store.save_listing(row)
        events = self.store.listing_history("L")
        self.assertEqual(list(reversed([e["kind"] for e in events])),
                         ["firstSeen", "observed", "sourceAdded", "priceDrop", "unavailable", "observed", "available"])
        drop, = [e for e in events if e["kind"] == "priceDrop"]
        self.assertEqual((drop["previousPrice"], drop["price"]), (700, 640))
        restricted, = [e for e in events if e["verification"] == "blocked"]
        self.assertIsNone(restricted["price"])
        reopened = Store(self.store.directory, [], default_settings())
        self.assertEqual(reopened.listing_history("L"), events)
        self.assertEqual(reopened.listings()[0]["lastChange"]["kind"], "available")
        with self.assertRaises(KeyError):
            reopened.listing_history("missing")
        reopened.clear_search()
        with self.assertRaises(KeyError):
            reopened.listing_history("L")

    def test_only_authorized_local_jpeg_is_stored_and_private_metadata_is_removed(self):
        jpeg = (Path(__file__).parent / "fixtures" / "manual-photo.jpg").read_bytes()
        uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        for photo, consent in ((uri, False), ("https://photo.example/external", True),
                               ("data:image/jpeg;base64," + base64.b64encode(b"not an image").decode(), True)):
            with self.assertRaises(ValueError):
                add_manual(self.store, {**self.base, "photoData": photo, "photoAuthorized": consent})
        self.assertEqual(self.store.listings(), [])
        listing, _ = add_manual(self.store, {**self.base, "photoData": uri, "photoAuthorized": True})
        self.assertEqual(listing["photoUrl"], f"/api/listings/{listing['id']}/photo")
        self.assertNotIn("photoData", self.store.listings()[0])
        stored = self.store.listing_photo(listing["id"])
        self.assertTrue(stored.startswith(b"\xff\xd8") and stored.endswith(b"\xff\xd9"))
        self.assertNotIn(b"Exif", stored)

    def test_collection_reads_explicit_monthly_charges_and_condition_only(self):
        self.assertTrue(fresh_facts({"text": "Garage fermé inclus dans le loyer."})["parkingIncluded"])
        for text in ("Garage non inclus dans le loyer.", "Garage inclus dans le loyer ?",
                     "Garage inclus dans le loyer. Garage en supplément."):
            self.assertIsNone(fresh_facts({"text": text}).get("parkingIncluded"))
        evidence = {**self.base, "outcome": "active", "price": 600, "price_basis": "HC",
                    "text": "Charges mensuelles : 65 €. État du logement : bon état."}
        listing = observation(evidence, self.base, {}, default_settings(), "2026-03-01T10:00:00Z")
        self.assertEqual(listing["monthlyCost"]["housing"], 665)
        self.assertEqual(listing["condition"], "good")
        for text in ("Charges annuelles : 65 €.", "Quartier en bon état.", "Charges mensuelles estimées à 65 €.",
                     "Charges mensuelles : 50 €. Charges mensuelles : 90 €."):
            self.assertNotIn("charges", fresh_facts({"text": text}))
            self.assertNotIn("condition", fresh_facts({"text": text}))

    def test_existing_profile_and_known_quote_migrate_without_fabricated_earlier_events(self):
        profile = self.store.update_settings({"geoAreas": [{"code": "59350", "radiusKm": 0}]})
        area = profile["geoAreas"][0]
        area.pop("lat")
        area.pop("lon")
        for key in ("monthlyAid", "monthlyTravel", "rankingWeights", "requiredAmenities", "condition"):
            profile["criteria"].pop(key)
        facts = dict(id="old", verification="active", origin="live", city="Lille", url=self.base["url"],
                     listedPrice=850, priceBasis="CC", checkedAt="2026-03-01T10:00:00Z", notes="Visite privée")
        with self.store.connection() as db:
            db.execute("UPDATE meta SET payload=? WHERE key='settings'", (encode(profile),))
            db.execute("DELETE FROM meta WHERE key IN ('profileScoringVersion','listingHistoryVersion')")
            db.execute("INSERT INTO listings VALUES(?,?)", ("old", encode(facts)))
        updated = Store(self.store.directory, [], default_settings())
        events = updated.listing_history("old")
        self.assertEqual([(e["kind"], e["price"], e["at"]) for e in events], [("observed", 850, facts["checkedAt"])])
        self.assertIn("lat", updated.settings()["geoAreas"][0])
        self.assertEqual(updated.listings()[0]["notes"], facts["notes"])
        updated.update_settings({"criteria": {"monthlyAid": 150}})
        self.assertEqual(updated.listing_history("old"), events)
        updated.save_listing({**facts, "listedPrice": 720, "checkedAt": "2026-03-02T10:00:00Z"})
        self.assertEqual(updated.listing_history("old")[0]["kind"], "priceDrop")

    def test_unknown_parking_inclusion_preserves_the_quote_and_does_not_confirm_the_budget(self):
        profile = self.store.update_settings({"criteria": {"parking": "closed", "leasePeriod": "any"}})
        observed = {**self.base, "listedPrice": 730, "priceBasis": "CC", "garage": "closed"}
        unknown = assess_listing(observed, profile)
        self.assertEqual((unknown["monthlyCost"]["housing"], unknown["listedPrice"]), (730, 730))
        self.assertIsNone(unknown["monthlyCost"]["parking"])
        self.assertIsNone(unknown["match"]["budget"]["result"])
        self.assertEqual((unknown["scoreBreakdown"]["budget"], unknown["status"]), (0, "review"))
        included = assess_listing({**observed, "parkingIncluded": True}, profile)
        self.assertEqual((included["price"], included["status"]), (730, "candidate"))
        above = assess_listing({**observed, "listedPrice": 820, "priceBasis": "HC", "charges": 60}, profile)
        self.assertEqual(above["status"], "excluded")

    def test_differently_quoted_prices_do_not_create_a_price_drop(self):
        row = dict(id="L", origin="live", verification="active", checkedAt="2026-03-01T10:00:00Z",
                   **self.base, listedPrice=700, priceBasis="CC")
        self.store.save_listing(row)
        self.store.save_listing({**row, "checkedAt": "2026-03-02T10:00:00Z", "listedPrice": 640, "priceBasis": "HC"})
        self.assertEqual([e["kind"] for e in self.store.listing_history("L")], ["observed", "firstSeen"])

    def test_listing_specific_travel_cost_uses_zero_and_profile_fallback(self):
        self.store.update_settings({"criteria": {"monthlyAid": 0, "monthlyTravel": 55}})
        first, _ = add_manual(self.store, {**self.base, "price": 640, "priceBasis": "CC", "monthlyTravel": 0})
        second, _ = add_manual(self.store, {**self.base, "url": self.base["url"] + "b", "price": 625, "priceBasis": "CC"})
        self.assertEqual((first["monthlyCost"]["total"], second["monthlyCost"]["total"]), (640, 680))
