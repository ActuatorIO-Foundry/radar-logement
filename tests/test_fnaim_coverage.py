"""Public rental routes are taken from the publisher's municipal navigation, not INSEE IDs."""
import unittest

from radar.coverage import direct_catalogue_owners
from radar.discover import Page, catalogue_links, parse_listing
from radar.pipeline import catalogue_plan, observation
from radar.seed import default_settings
from radar.sources import catalogues, selected_city, var_town_catalogues


ORIGIN = "https://www.fnaim-var.com"


class FnaimCoverageTests(unittest.TestCase):
    def test_published_town_links_are_planned_for_every_selected_commune(self):
        routes = {
            "Le Beausset": "17514-le-beausset", "Le Castellet": "17629-le-castellet",
            "La Cadière-d'Azur": "15387-la-cadiere-d-azur", "Évenos": "11106-evenos",
            "Saint-Mandrier-sur-Mer": "32111-st-mandrier-sur-mer", "Le Revest-les-Eaux": "18204-le-revest-les-eaux",
            "La Garde (INSEE 83062)": "15868-la-garde", "Solliès-Toucas": "29482-sollies-toucas",
            "Solliès-Ville": "29483-sollies-ville", "Le Pradet": "18169-le-pradet",
            "Carqueiranne": "5856-carqueiranne", "Cuers": "9313-cuers",
            "Pierrefeu-du-Var": "25410-pierrefeu-du-var", "La Londe-les-Maures": "16006-la-londe-les-maures",
            "Saint-Cyr-sur-Mer": "30587-st-cyr-sur-mer", "Belgentier": "2933-belgentier",
            "Méounes-lès-Montrieux": "21350-meounes-les-montrieux", "Néoules": "23600-neoules",
            "Signes": "29335-signes", "Rocbaron": "27498-rocbaron", "Puget-Ville": "26560-puget-ville",
        }
        for kind in ("apartment", "house"):
            zones = {"Périmètre": list(routes)}
            owners = direct_catalogue_owners(list(routes), property_type=kind)
            plan = catalogue_plan(zones, kind, owners)
            for town, slug in routes.items():
                with self.subTest(town=town, property_type=kind):
                    path = f"{ORIGIN}/{slug}/locations/1"
                    self.assertEqual(plan["Périmètre"].count(path), 1)
                    self.assertEqual(owners[path], town)
        self.assertEqual(var_town_catalogues("La Garde (INSEE 38177)"), ())

    def test_toulon_includes_both_publisher_sectors_and_only_counts_each_once(self):
        for kind in ("apartment", "house", "any"):
            plan = catalogues("Profil", ["Toulon", "Toulon"], property_type=kind)
            for slug in ("35000-toulon", "38195-toulon-est", "38196-toulon-ouest"):
                self.assertEqual(plan.count(f"{ORIGIN}/{slug}/locations/1"), 1)
        for label, sector, postcode in (("Toulon Est", "38195-toulon-est", "83100"),
                                        ("Toulon Ouest", "38196-toulon-ouest", "83200")):
            url = f"{ORIGIN}/id-location-appartement-{sector}-2-pieces-99999/"
            catalogue = f"{ORIGIN}/{sector}/locations/1"
            self.assertEqual(catalogue_links(catalogue, Page(f'<a href="{url}">Consulter</a>'))[0],
                             [(url, "Consulter")])
            html = ('<h1>Appartement T2</h1><p>Logement à louer à l’année. Loyer 730 € charges comprises.</p>'
                    '<script type="application/ld+json">{"@type":"Apartment","address":'
                    '{"addressLocality":"' + label + '","postalCode":"' + postcode + '"}}</script>')
            row = parse_listing(url, html, communes=["Toulon"])
            published = observation(row, row, None, default_settings(), "2026-12-04T10:00:00Z")
            self.assertEqual(published["city"], "Toulon")
            self.assertEqual(selected_city(row["city"], {"toulon": "Toulon"}), "Toulon")
            self.assertEqual((row["price"], row["price_basis"]), (730, "CC"))
            self.assertIsNone(selected_city(row["city"], {"toulon sur arroux": "Toulon-sur-Arroux"}))
