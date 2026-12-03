import unittest

from radar.lease import listing_facts
from radar.manual import _listing
from radar.pipeline import assess_listing, changed, fresh_facts, observation
from radar.preferences import validate

PROFILE = dict(budgetTarget=750, budgetMax=850)
FLAT = dict(title="Appartement T3", bedrooms=2, floor=1, price=700, priceBasis="CC")


class LeasePeriods(unittest.TestCase):
    def classify(self, text):
        return fresh_facts({"text": text})

    def test_explicit_terms_include_a_short_quote(self):
        for text, expected in (
            ("Bail meublé courte durée - de septembre à juin.", "temporary"),
            ("Location libre de septembre à juin, convient à un enseignant.", "limited"),
            ("Appartement disponible du 01/09/2026 au 30/06/2027", "limited"),
            ("Du 1er septembre au 30 juin", "limited"),
            ("Disponible septembre – juin uniquement", "limited"),
            ("Disponible d’octobre à mai", "limited"),
            ("Location uniquement hors saison", "seasonal"),
            ("Disponible uniquement jusqu’à fin juin.", "limited"),
            ("Bail étudiant, logement en résidence principale", "temporary"),
            ("Bail mobilité", "temporary"),
            ("Location à durée incertaine. Bail de 9 mois.", "temporary"),
            ("Bail de 12 mois non renouvelable.", "temporary"),
            ("Location saisonnière à la semaine", "seasonal"),
            ("Disponible à l’année. Meublé de tourisme.", "seasonal"),
            ("Location en camping pour une durée de 1 à 4 semaines avec possibilité de renouvellement du contrat.", "temporary"),
            ("Je mets mon appartement en location à l’année.", "annual"),
            ("Bail de location d’habitation à l’année aux Salins dans un camping.", "annual"),
            ("Bail de trois ans", "annual"),
            ("Bail meublé d’un an renouvelable", "annual"),
        ):
            with self.subTest(text=text):
                observed = self.classify(text)
                self.assertEqual(observed["leasePeriod"], expected)
                self.assertIn(observed["leaseEvidence"], text)

    def test_general_mentions_and_amenity_ranges_do_not_define_a_lease(self):
        for text in ("Pas de location saisonnière.", "Location saisonnière interdite.",
                     "Pas de location longue durée.", "Location à l'année sur demande.",
                     "DPE établi le 02/12/2026.", "Loyer de 700 € par mois. Proche des plages.",
                     "Idéal étudiant. Piscine ouverte de septembre à juin.",
                     "Visites possibles du 4 juin au 9 juin.", "Appartement avec chauffage de novembre à mars."):
            with self.subTest(text=text):
                self.assertNotIn("leasePeriod", self.classify(text))
        for text in ("Location à l’année, piscine ouverte de juin à septembre.",
                     "Les charges de septembre à juin sont incluses. Bail de trois ans."):
            self.assertEqual(self.classify(text)["leasePeriod"], "annual")
        self.assertNotIn("leasePeriod", fresh_facts({"leaseText": "", "text": "Nos locations saisonnières"}))
        self.assertNotIn("leasePeriod", fresh_facts({"leaseText": "Appartement T3.", "text": "Bail mobilité"}))

    def test_occupancy_date_must_be_specific_valid_and_identifiable(self):
        for text in ("Disponible à compter du 1er décembre 2026.", "Libre à partir du 1/12/2026.",
                     "Disponibilité : 2026-12-01.", "Disponible le 01-12-2026."):
            self.assertEqual(self.classify(text)["availableFrom"], "2026-12-01")
        for text in ("Disponible à partir de 12/2026.", "Visites le 02/12/2026.",
                     "Publié le 02/12/2026.", "Garage disponible le 01/09/2027.", "Disponible le 31/02/2027.", "Libre le 01/01.",
                     "Disponible le 01/01/2027. Disponible le 01/02/2027."):
            with self.subTest(text=text):
                self.assertNotIn("availableFrom", self.classify(text))
        immediate = {"leaseText": "Libre de suite."}
        self.assertEqual(fresh_facts(immediate, observed_on="2027-01-03")["availableFrom"], "2027-01-03")
        self.assertNotIn("availableFrom", fresh_facts(immediate))

    def test_period_and_move_in_require_documented_evidence(self):
        def status(row, **criteria):
            return assess_listing({**FLAT, **row}, {**PROFILE, "criteria": criteria})["status"]
        for period in ("annual", "temporary", "seasonal"):
            self.assertEqual(status({}, leasePeriod=period), "review")
            self.assertEqual(status({"leasePeriod": period}, leasePeriod=period), "candidate")
        self.assertEqual(status({"longTerm": False}, leasePeriod="annual"), "excluded")
        self.assertEqual(status({"seasonal": True}, leasePeriod="temporary"), "review")
        self.assertEqual(status({"seasonal": True}, leasePeriod="seasonal"), "review")
        self.assertEqual(status({"longTerm": True}, moveInBy="2027-02-01"), "review")
        self.assertEqual(status({"longTerm": True, "availableFrom": "2027-02-02"}, moveInBy="2027-02-01"), "excluded")
        self.assertEqual(status({"longTerm": True, "availableFrom": "2027-02-01"}, moveInBy="2027-02-01"), "candidate")
        self.assertEqual(status({}, leasePeriod="any"), "candidate")
        secondary = self.classify("Location à l'année en résidence secondaire uniquement.")
        self.assertTrue(secondary["secondaryOnly"])
        self.assertEqual(status(secondary, leasePeriod="annual"), "excluded")
        self.assertNotIn("secondaryOnly", self.classify("Location en résidence secondaire ou principale."))

    def test_blocked_refresh_keeps_a_documented_seasonal_property_excluded(self):
        old = dict(FLAT, origin="live", id="live-123", verification="active", leasePeriod="seasonal",
                   url="https://agence.example.fr/fiche/123")
        for outcome in ("blocked", "unverified"):
            row = observation({"outcome": outcome}, {"url": old["url"]}, old,
                              {**PROFILE, "criteria": {"leasePeriod": "annual"}}, "2026-12-03")
            self.assertEqual((row["status"],row["confidence"]), ("excluded","low"))
            flexible = assess_listing(row, {**PROFILE, "criteria": {"leasePeriod": "any"}})
            self.assertEqual(flexible["status"], "review")

    def test_validation_and_legacy_settings(self):
        for old, new in ((True, "annual"), (False, "any")):
            self.assertEqual(validate({"longTerm": old})["leasePeriod"], new)
        self.assertFalse(validate({"leasePeriod": "temporary", "longTerm": True})["longTerm"])
        for bad in ({"leasePeriod":"longTerm"}, {"leasePeriod":None}, {"moveInBy":"20270203"}, {"moveInBy":"2027-02-29"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(bad)

    def test_manual_capture_and_changes(self):
        base = dict(url="https://agence.example.fr/fiche/123", title="Appartement", city="Hyères")
        for incoming, expected in (("seasonal","seasonal"), ("temporary","temporary"),
                                   ("longTerm","annual"), ("annual","annual"), ("limited","limited")):
            manual = _listing(dict(base, lease=incoming, availableFrom="2027-02-01"))
            self.assertEqual(manual["leasePeriod"], expected)
            self.assertEqual(manual["availableFrom"], "2027-02-01")
        with self.assertRaises(ValueError):
            _listing(dict(base, availableFrom="12/2026"))
        self.assertTrue(changed({"leasePeriod":"temporary"}, {"leasePeriod":"seasonal"}, "active"))
        self.assertTrue(changed({"availableFrom":"2027-03-01"}, {"availableFrom":"2027-02-01"}, "active"))
