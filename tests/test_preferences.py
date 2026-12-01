import unittest

from radar.pipeline import assess_listing, fresh_facts, normalize_url
from radar.preferences import defaults, facts_from_text, validate


class PreferencesTests(unittest.TestCase):
    def setUp(self):
        self.home = dict(price=900, priceBasis="CC", area=48, bedrooms=2, floor=2,
                         longTerm=True, garage="garage", furnishing="unfurnished",
                         amenities={"balcony": True, "fiber": False}, dpe="C")
        self.profile = dict(budgetTarget=950, budgetMax=1000)

    def evaluate(self, row=None, **criteria):
        return assess_listing(self.home if row is None else row, dict(self.profile, criteria=criteria))

    def test_requirements_change_the_status_and_score(self):
        self.assertEqual(self.evaluate()["status"], "candidate")
        self.assertEqual(self.evaluate(minArea=50, maxDpe="B")["status"], "excluded")
        self.assertEqual(self.evaluate(parking="closed")["status"], "review")
        self.assertEqual(self.evaluate(parking="garage")["status"], "candidate")
        self.assertLess(self.evaluate(minBedrooms=3)["score"], self.evaluate(minBedrooms=2)["score"])
        studio = dict(self.home, bedrooms=0, floor=0, seasonal=True)
        self.assertEqual(self.evaluate(studio, minBedrooms=0, groundFloor="allow", longTerm=False)["status"], "candidate")
        self.assertEqual(self.evaluate(furnishing="furnished")["status"], "excluded")

    def test_selected_communes_include_district_and_missing_is_unknown(self):
        profile = dict(self.profile, communes=["Lyon"])
        for city, status in [("Lyon 3", "candidate"), ("Rennes", "excluded"), (None, "review")]:
            result = assess_listing(dict(self.home, city=city), profile)
            self.assertEqual(result["status"], status)

    def test_legacy_recorded_total_is_not_charged_twice(self):
        legacy = dict(self.home, origin="live", scoreMode="observed", parkingIncluded=False, garageExtra=80, price=980)
        self.assertEqual(self.evaluate(legacy, parking="garage")["price"], 980)
        self.assertEqual(self.evaluate(legacy, parking="any")["price"], 900)

    def test_optional_conditions_never_exclude(self):
        evaluation = self.evaluate(groundFloor="preferAbove", amenities=["balcony", "fiber", "oven"])
        match = evaluation["match"]
        self.assertEqual((match["preferenceHits"], match["preferenceKnown"]), (2, 3))
        self.assertEqual(evaluation["status"], "candidate")
        self.assertLess(evaluation["score"], 100)
        self.assertEqual(evaluation["confidence"], "medium")
        self.assertEqual(sum(evaluation["scoreWeights"].values()), 100)
        self.assertEqual(sum(evaluation["scoreBreakdown"].values()), evaluation["score"])

    def test_conditional_elevator_and_unknowns(self):
        self.assertEqual(self.evaluate(elevatorFromFloor=3)["status"], "candidate")
        self.assertEqual(self.evaluate(elevatorFromFloor=2)["status"], "review")
        self.assertEqual(self.evaluate(dict(self.home, elevator=False), elevatorFromFloor=1)["status"], "excluded")
        self.assertEqual(self.evaluate(dict(self.home, floor=None, elevator=False), groundFloor="allow", elevatorFromFloor=1)["status"], "review")
        self.assertEqual(self.evaluate(dict(self.home, floor=None, elevator=True), groundFloor="allow", elevatorFromFloor=1)["status"], "candidate")

    def test_unknowns_have_zero_evidence_and_unavailable_stays_unavailable(self):
        profile = dict(minBedrooms=0, groundFloor="allow", longTerm=False)
        self.assertEqual(self.evaluate({}, **profile)["score"], 0)
        self.assertEqual(self.evaluate({}, **profile)["confidence"], "low")
        self.assertEqual(self.evaluate(self.home, **profile)["scoreWeights"], {"budget": 100})
        self.assertEqual(self.evaluate(dict(self.home, verification="unavailable"))["status"], "unavailable")
        self.assertEqual(self.evaluate(dict(self.home, origin="live", verification="blocked"))["confidence"], "low")
        self.assertEqual(self.evaluate(dict(self.home, bedrooms=True))["status"], "review")

    def test_cc_and_optional_parking_recompute_without_double_counting(self):
        listed = dict(self.home, parkingIncluded=False, garageExtra=80, listedPrice=900)
        with_garage = self.evaluate(listed, parking="garage")
        self.assertEqual(with_garage["price"], 980)
        self.assertEqual(self.evaluate({**listed, **with_garage}, parking="any")["price"], 900)
        no_quote = self.evaluate(dict(listed, garageExtra=None), parking="garage")
        self.assertIsNone(no_quote["price"])
        self.assertEqual(no_quote["scoreDetails"]["budget"]["points"], 0)
        self.assertTrue(any("supplément" in note for note in no_quote["match"]["missing"]))
        over = self.evaluate(dict(self.home, listedPrice=1100, priceBasis="HC"))
        self.assertEqual(over["status"], "excluded")
        self.assertIsNone(over["price"])

    def test_only_selected_and_evidenced_amenities_affect_rank(self):
        observed = facts_from_text("T3 non meublé. Cuisine équipée. Sans balcon ni terrasse. "
                                   "Ascenseur en panne. Emplacement pour un lave-vaisselle. "
                                   "Fibre en option. Four à micro-ondes. Plaques à induction.")
        self.assertEqual(observed, {"furnishing":"unfurnished", "elevator":False,
                                   "amenities":{"balcony":False, "terrace":False, "hob":True}})
        self.assertEqual(facts_from_text("Balcon. Sans balcon. Meublé ou non meublé.")["amenities"], {})
        self.assertNotIn("furnishing", facts_from_text("Meublé ou non meublé."))
        self.assertEqual(facts_from_text("Éligible à la fibre. À proximité de la terrasse du café.")["amenities"], {})
        self.assertEqual(fresh_facts({"text":"Pas de location saisonnière. Bail mobilité."})["seasonal"], True)
        self.assertNotIn("longTerm", fresh_facts({"text":"Pas de location longue durée."}))

    def test_validation_and_independent_defaults(self):
        one = defaults()
        one["amenities"].append("oven")
        self.assertEqual(defaults()["amenities"], [])
        self.assertEqual(validate({"amenities":["oven","oven"], "maxDpe":"d"})["maxDpe"], "D")
        self.assertEqual(validate({"amenities":["oven","oven"]})["amenities"], ["oven"])
        for bad in [{"elevatorFromFloor":True}, {"maxDpe":""}, {"minArea":0}, {"furnishing":"on"},
                    {"longTerm":1}, {"amenities":["unknown"]}, {"minBedrooms":None}, {"unexpected": True}]:
            with self.subTest(criteria=bad), self.assertRaises(ValueError):
                validate(bad)

    def test_urls_with_distinct_routed_fragments(self):
        base = "https://agence.example"
        self.assertNotEqual(normalize_url(base + "/#/lot/1"), normalize_url(base + "/#/lot/2"))
        self.assertNotEqual(normalize_url(base + "/#!/lot/1"), normalize_url(base + "/#!/lot/2"))
        self.assertEqual(normalize_url(base + "/#gallery"), normalize_url(base))
