"""Synthetic listings using the public URL and HTML formats of Var rental publishers."""
import unittest
from urllib.parse import urljoin

from radar.discover import Page, catalogue_links, parse_listing
from radar.lease import listing_facts
from radar.sources import catalogues, is_detail, publisher, var_town_catalogues


class VarSourceTests(unittest.TestCase):
    def test_scoped_agencies_discover_individual_homes(self):
        examples = (
            ("Bandol", "https://www.lesagencesboyer.fr/location/1",
             "/location/83-var/1-bandol/2-appartement/t3/90000-logement-fictif/"),
            ("Signes", "https://www.agenceduvieuxportstcyr.com/a-louer/1",
             "/90000-duplex-fictif.html"),
            ("Signes", "https://www.agence-aid.fr/fr/location-immobilier-cuges.htm",
             "/location/appartement-signes-83870/EXEMPLE.htm"),
            ("La Seyne-sur-Mer", "https://www.acorimmo.fr/fr/location-appartement-la-seyne-sur-mer.htm",
             "/location/appartement-la-seyne-sur-mer-83500/ALAPEXEMPLE.htm"),
            ("Toulon", "https://www.immobiliereducapbrun.fr/fr/louer-biens-immobiliers.htm",
             "/location/appartement-toulon-83000/EXEMPLE.htm"),
            ("La Garde", "https://www.fides-immobilier.com/location-la-seyne-sur-mer/",
             "/annonce/location-appartement-3-pieces-54-m2-la-garde-ref-90000/"),
            ("Solliès-Pont", "https://www.logiservice.immo/a-louer/1", "/90000-sollies-pont-t3-fictif.html"),
            ("Hyères", "https://www.immo-center.fr/locations/1",
             "/location/1-hyeres/appartement/90000-t3-fictif"),
            ("La Farlède", "https://www.fnaim-var.com/15763-la-farlede/locations/1",
             "/id-location-appartement-15763-la-farlede-3-pieces-90000/"),
            ("La Crau", "https://www.ladresse.com/recherche/location/appartement/la-crau-83260",
             "/annonce/location/appartement/la-crau-83260/90000"),
        )
        for town, catalogue, path in examples:
            with self.subTest(town=town, catalogue=catalogue):
                urls = catalogues("Profil libre", [town], property_type="apartment")
                self.assertEqual(urls.count(catalogue), 1)
                self.assertFalse(is_detail(catalogue))
                url = urljoin(catalogue, path)
                page = Page(f'<a href="{path}">Voir le bien</a><a href="{path}?utm_source=test">Consulter</a>'
                            '<a href="/contact">Contact</a>')
                self.assertEqual(catalogue_links(catalogue, page)[0],
                                 [(url, "Voir le bien"), (url + "?utm_source=test", "Consulter")])
                title = f"Location appartement T3 à {town}"
                advert = (f"<title>{title}</title><main><h1>Appartement T3 à {town}</h1>"
                          "<p>Deux chambres, au premier étage. Loyer 700 € charges comprises.</p></main>")
                row = parse_listing(url, advert, communes=[town])
                self.assertEqual((row["outcome"], row["price"], row["bedrooms"]), ("active", 700, 2))
                self.assertEqual(publisher(url).manual_only, publisher(catalogue).manual_only)

    def test_type_scope_and_homonyms(self):
        towns = ["La Farlède", "La Crau", "Six-Fours-les-Plages"]
        houses = catalogues("Est", towns, property_type="house")
        flats = catalogues("Est", towns, property_type="apartment")
        self.assertIn("https://www.ladresse.com/recherche/location/maison/la-farlede-83210", houses)
        self.assertFalse(any("/recherche/location/maison/" in url for url in flats))
        self.assertFalse(any("location-appartement" in url for url in houses if "acorimmo" in url))
        self.assertFalse(any("location-maison" in url for url in flats if "acorimmo" in url))
        foreign = catalogues("Est", ["La Garde (INSEE 38177)"])
        self.assertFalse(any("fides-immobilier" in url for url in foreign))
        local = var_town_catalogues("La Crau", property_type="apartment")
        self.assertEqual({publisher(url).name for url in local}, {"FNAIM Var", "l’Adresse"})
        self.assertTrue(set(local) <= set(flats))
        self.assertEqual(var_town_catalogues("La Garde (INSEE 38177)"), ())
        self.assertFalse(is_detail("https://www.fnaim-var.com/id-location-garage-35000-toulon-90000/"))
        self.assertFalse(is_detail("https://www.agence-aid.fr/location/terrain-signes-83870/EXEMPLE.htm"))

    def test_generic_property_urls_distinguish_sales_garages_and_holidays(self):
        url = "https://www.logiservice.immo/90000-exemple.html"
        def property_page(category, headline):
            return (f"<title>{category} {headline}</title><main><h1>{headline}</h1>"
                    "<p>Investissement à Toulon, loyer potentiel 700 € par mois.</p></main>"
                    "<footer>Nos locations de vacances. Appartements à louer.</footer>")

        for category, headline in (("Vente", "Appartement T3 à Toulon"),
                                   ("Location", "Garage fermé"), ("", "T3 occupé")):
            row = parse_listing(url, property_page(category, headline))
            self.assertEqual(row["outcome"], "unverified")
        holiday = parse_listing(url, property_page("Offres locations vacances", "Appartement T3 à Toulon"))
        self.assertEqual(holiday["outcome"], "active")
        self.assertEqual(listing_facts(holiday)["leaseEvidence"], "locations vacances")
        standard = parse_listing(url, property_page("Location", "Appartement T3 à Toulon"))
        self.assertNotIn("leasePeriod", listing_facts(standard))

    def test_explicit_multiyear_unfurnished_lease(self):
        url = "https://www.fides-immobilier.com/annonce/location-appartement-3-pieces-exemple-ref-90000/"
        html = ("<main><h1>T3 à louer à La Seyne-sur-Mer</h1><p>Appartement de deux chambres. "
                "Bail location nue de 36 mois. Loyer 700 € CC.</p></main>")
        facts = listing_facts(parse_listing(url, html))
        self.assertEqual((facts["leasePeriod"], facts["leaseEvidence"]), ("annual", "location nue de 36 mois"))


if __name__ == "__main__":
    unittest.main()
