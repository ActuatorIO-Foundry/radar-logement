import concurrent.futures
import tempfile
import unittest
from unittest.mock import patch

from radar.followup import update_followup, with_followups
from radar.manual import add_manual
from radar.seed import default_settings
from radar.store import Store


class ManualListingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name, [], default_settings())
        self.base = dict(url="https://immobilier.example/fiche?id=12", title="Appartement de village",
                         city="L’Haÿ-les-Roses")

    def add(self, **fields):
        return add_manual(self.store, {**self.base, **fields})

    def test_manual_portals_accept_personal_entries_without_a_network_request(self):
        examples = ("https://www.leboncoin.fr/ad/locations/999999999", "https://www.seloger.com/annonce/location/exemple")
        with patch("radar.public_http._connection") as connect:
            for url in examples:
                row, created = self.add(url=url)
                self.assertTrue(created)
                self.assertEqual(row["url"], url)
                self.assertEqual(row["verification"], "manual")
            connect.assert_not_called()

    def test_local_capture_and_profile_with_parking_extra(self):
        self.store.update_settings({"criteria": {"parking": "closed", "amenities": ["dishwasher"]}})
        with patch("socket.getaddrinfo", side_effect=AssertionError("unexpected network call")):
            row, created = self.add(price=790, priceBasis="CC", area=59.5, bedrooms=2, floor=1,
                                    garage="closed", lease="longTerm", dpe="D",
                                    text="Garage en sus de 90 €. Lave-vaisselle.")
        self.assertTrue(created)
        self.assertEqual(row["origin"], "manual")
        self.assertEqual(row["verification"], "manual")
        self.assertFalse(row.get("checkedAt"))
        self.assertEqual(row["listedPrice"], 790)
        self.assertEqual(row["price"], 880)
        self.assertEqual(row["status"], "excluded")
        self.assertEqual(row["city"], "L'Haÿ-les-Roses")
        self.assertTrue(row["amenities"]["dishwasher"])
        self.assertEqual(row["score"], sum(row["scoreBreakdown"].values()))

    def test_missing_values_stay_unknown_and_hc_stays_hc(self):
        row, _ = self.add(price=700, priceBasis="HC", text="Cuisine aménagée.")
        self.assertIsNone(row["floor"])
        self.assertIsNone(row["bedrooms"])
        self.assertIsNone(row["longTerm"])
        self.assertIsNone(row["price"])
        self.assertEqual(row["priceBasis"], "HC")
        self.assertEqual(row["listedPrice"], 700)
        self.assertEqual(row["status"], "review")
        self.assertNotIn("dishwasher", row["amenities"])
        row, _ = self.add(url=self.base["url"] + "0", price=690)
        self.assertIsNone(row["price"])
        self.assertIsNone(row["priceBasis"])

    def test_source_description_and_structured_overrides(self):
        row, _ = self.add(text="Location saisonnière. Deux chambres. DPE E. Sans ascenseur.",
                          dpe="F", elevator=True)
        self.assertTrue(row["seasonal"])
        self.assertEqual(row["bedrooms"], 2)
        self.assertEqual(row["dpe"], "F")
        self.assertTrue(row["elevator"])
        self.assertEqual(row["status"], "excluded")

    def test_partial_garage_measurements_and_valid_bounds(self):
        row, _ = self.add(garage="closed", garageLength=5.28, garageDoorWidth=None)
        self.assertEqual(self.store.listings()[0]["garageLength"], 5.28)
        self.assertIsNone(row["garageWidth"])
        self.assertIsNone(row["garageDoorWidth"])
        row, _ = self.add(url=self.base["url"] + "0", garageLength=30, garageWidth=2.835,
                          garageDoorWidth=0.1)
        self.assertEqual((row["garageLength"], row["garageWidth"], row["garageDoorWidth"]),
                         (30, 2.835, 0.1))
        for field in ("garageLength", "garageWidth", "garageDoorWidth"):
            for value in (0.099, 30.001, "2,8", False, float("nan")):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.add(**{field: value})
        self.assertEqual(len(self.store.listings()), 2)

    def test_repeated_capture_preserves_data_and_personal_followup(self):
        original, _ = self.add(floor=2)
        followup = {"stage": "visit", "note": "Mesurer la porte du box", "visitDate": "2027-01-19"}
        update_followup(self.store, original["id"], followup)
        row, created = self.add(url="http://www.immobilier.example/fiche/?utm_campaign=x&id=12#photos",
                                title="Nouveau titre", floor=0)
        self.assertFalse(created)
        self.assertEqual(row, original)
        self.assertEqual(with_followups(self.store, [row])[0]["followup"], followup)
        other, created = self.add(url="https://immobilier.example/fiche?id=13")
        self.assertTrue(created)
        self.assertNotEqual(other["id"], row["id"])

    def test_matching_live_alias_is_preserved_and_preferred_over_archive(self):
        alias = self.base["url"]
        existing = dict(id="live-real", title="Fiche vérifiée", origin="live", verification="published",
                        url="https://autre.example/annonce/1", aliases=[alias])
        self.store.save_listing(dict(id="historical", origin="baseline", url=alias))
        self.store.save_listing(existing)
        before = self.store.listings()
        saved = next(row for row in before if row["id"] == existing["id"])
        result, created = self.add()
        self.assertFalse(created)
        self.assertEqual(result, saved)
        self.assertEqual(self.store.listings(), before)

    def test_concurrent_retries_have_a_single_creator(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(lambda _: self.add(), range(10)))
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(len({r["id"] for r, _ in results}), 1)
        self.assertEqual(len(self.store.listings()), 1)

    def test_invalid_inputs_are_not_stored(self):
        urls = ("javascript:alert(1)", "file:///tmp/fiche", "https://@annonce.example/",
                "https://user:pass@annonce.example/", "https://user.example\\@autre.example/",
                "http://127.0.0.1/x", "http://[::1]/x", "https://localhost/",
                "https://site.example:wrong/", "https://bad host.example/", "")
        for url in urls:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.add(url=url)
        for fields in ({"floor": True}, {"floor": 2.5}, {"bedrooms": -1}, {"area": 0}, {"title": ""},
                       {"title": "\ud800"}, {"url": "https://annonce.example/\ud800"}, {"city": "??"},
                       {"priceBasis": "CC"}, {"price": float("inf")}, {"status": "verified"},
                       {"elevator": "false"}, {"lease": []}, {"text": "x"*5001}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.add(**fields)
        self.assertEqual(self.store.listings(), [])


if __name__ == "__main__":
    unittest.main()
