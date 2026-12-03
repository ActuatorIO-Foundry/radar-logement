import unittest

from radar.discover import needs_price_recheck, parse_listing
from radar.pipeline import observation
from radar.seed import default_settings


URL = "https://www.century21.fr/trouver_logement/detail/0000000000/"


def published_price(text):
    return parse_listing(URL, "<h1>Appartement T3 à louer à Bandol</h1>" +
                         "<p>Deux chambres à l’étage, résidence avec ascenseur.</p>" + text)


class RentAmountTests(unittest.TestCase):
    def test_reference_and_amount_are_separate_values(self):
        examples = (
            ("Réf : 1765", "935", 935),
            ("Référence n° 52", "870,52", 870.52),
            ("Réf. : A123", "001", 1),
            ("Référence : 6-84", "1 230,50", 1230.50),
            ("N° 83250", "950", 950),
        )
        for ref, amount, value in examples:
            with self.subTest(ref=ref, amount=amount):
                row = published_price(f"<div>{ref}</div><b>{amount} €</b> par mois charges comprises.")
                self.assertEqual((row["price"], row["price_basis"]), (value, "CC"))

    def test_thousands_and_decimal_markers_do_not_change_the_charge_basis(self):
        for amount in ("1 280,50", "1\u202f280,50", "1.280,50", "1280.50"):
            with self.subTest(amount=amount):
                row = published_price(f"<p>Loyer hors charges : {amount} euros.</p>")
                self.assertEqual((row["price"], row["price_basis"]), (1280.50, "HC"))
        row = published_price("<p>Réf : 84. Loyer mensuel : 710 €.</p>")
        self.assertEqual((row["price"], row["price_basis"]), (710, None))

    def test_unit_rates_and_fees_are_not_the_monthly_total(self):
        for rent in ("Loyer : 12,40 €/m²", "Loyer 350 € CC / semaine", "Dépôt de garantie : 775 €"):
            with self.subTest(rent=rent):
                row = published_price(f"<p>{rent}</p>")
                self.assertIsNone(row["price"])
        row = published_price("<p>Loyer : 12,40 €/m². Loyer mensuel 810 € charges comprises.</p>")
        self.assertEqual((row["price"], row["price_basis"]), (810, "CC"))

    def test_explicit_absence_of_monthly_charges_establishes_total(self):
        row = published_price("<p>Loyer mensuel : 1 190 €.</p><p>Absence de charges, DG 1190 €.</p>")
        self.assertEqual((row["price"], row["price_basis"]), (1190, "CC"))
        for wording in ("Absence de charges pour le parking uniquement.", "Pas de charges comprises.",
                        "Aucune charge de copropriété.", "Absence de charges à confirmer."):
            with self.subTest(wording=wording):
                row = published_price("<p>Loyer mensuel : 1 190 €. " + wording + "</p>")
                self.assertEqual((row["price"], row["price_basis"]), (1190, None))

    def test_refresh_replaces_the_suspect_legacy_value_without_advertising_a_discount(self):
        previous = dict(id="live-example", url=URL, origin="live", source="Century 21",
                        verification="active", price=765935.0, listedPrice=765935.0)
        self.assertTrue(needs_price_recheck(previous))
        for override in ({"listedPrice": 920}, {"source": "Autre"}, {"origin": "manual"},
                         {"verification": "blocked"}):
            self.assertFalse(needs_price_recheck({**previous, **override}))
        source = published_price("Référence : 1765. 935 € par mois charges comprises.")
        row = observation(source, {"url": URL}, previous, default_settings(), "2026-03-04T10:00:00Z")
        self.assertEqual(row["listedPrice"], 935)
        self.assertNotIn("previousPrice", row)
        self.assertFalse(needs_price_recheck({**row, "listedPrice": 55000}))
        known = {**row, "price": 970, "listedPrice": 970}
        self.assertEqual(observation(source, {"url": URL}, known, default_settings(), "2026-03-04T10:05:00Z")["previousPrice"], 970)
