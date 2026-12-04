"""Partner portfolios may also contain sales and links to the agency's own site."""
import unittest

from radar.coverage import direct_catalogue_owners
from radar.discover import Page, catalogue_links, parse_listing
from radar.pipeline import catalogue_plan, identity_keys, observation
from radar.public_http import SourceRestricted, network_url
from radar.seed import default_settings


ORIGIN = "https://www.fnaim-var.com"
PORTFOLIO = ORIGIN + "/agence-immobiliere-3018-citya-estublier-toulon/"
DETAIL = ORIGIN + "/id-location-appartement-35000-toulon-2-pieces-88888/"
AGENCY_BLOCK = "<h3>Ce bien est proposé par</h3><span>{}</span><a>Voir les biens de l’agence</a>"


class FnaimPartnerTests(unittest.TestCase):
    def test_shared_portfolios_are_planned_once_only_in_their_catchment(self):
        zones = {"Centre": ["Toulon", "La Seyne-sur-Mer"], "Ouest": ["Le Beausset"], "Est": ["Cuers"]}
        owners = direct_catalogue_owners(sum(zones.values(), []), property_type="apartment")
        planned = catalogue_plan(zones, "apartment", owners)
        urls = [url for zone in planned.values() for url in zone if "agence-immobiliere-" in url]
        self.assertEqual(len(urls), 4)
        self.assertEqual(len(set(urls)), 4)
        self.assertEqual(urls.count(PORTFOLIO + "1/"), 1)
        self.assertNotIn(PORTFOLIO + "1/", owners)
        elsewhere = catalogue_plan({"Autres": ["Nancy"]}, "any", {})
        self.assertFalse(any("fnaim-var" in url for url in elsewhere["Autres"]))
        for town, agency_id in (("Carnoules", "3436"), ("Le Luc", "3018")):
            plan = catalogue_plan({"Autres": [town]}, "any", {})
            self.assertTrue(any("agence-immobiliere-" + agency_id in url for url in plan["Autres"]))

    def test_mixed_portfolio_stays_with_its_own_rentals_and_pagination(self):
        sibling = PORTFOLIO.replace("3018-citya-estublier-toulon", "3436-jcg-immobilier-cuers")
        direct = "https://www.citya.com/annonces/location/appartement/toulon-83137/GES00000001-1"
        page = Page(f'<a href="{DETAIL}">Voir le bien</a>'
                    f'<a href="{DETAIL.replace("id-location-", "id-vente-")}">Vente</a>'
                    f'<a href="{DETAIL.replace("appartement", "parking")}">Parking</a>'
                    f'<a href="{direct}">Voir chez l’agence</a>'
                    f'<a rel="next" href="{PORTFOLIO}2/">Suivant</a>'
                    f'<a rel="next" href="{sibling}2/">Suivant</a>'
                    f'<a rel="next nofollow" href="{PORTFOLIO}3/">Suivant</a>')
        self.assertEqual(catalogue_links(PORTFOLIO + "1/", page), ([(DETAIL, "Voir le bien")], [PORTFOLIO + "2/"]))
        with self.assertRaises(SourceRestricted):
            network_url(direct)

    def test_attribution_survives_publication_without_creating_a_second_source_or_mandate(self):
        content = "<h1>Appartement T2 à Toulon</h1><p>Loyer 650 € charges comprises. Une chambre.</p>"
        row = parse_listing(DETAIL, content + AGENCY_BLOCK.format("AGENCE EXEMPLE"), communes=["Toulon"])
        published = observation(row, row, None, default_settings(), "2026-12-04T10:00:00Z")
        self.assertEqual((published["agency"], published["source"], published["url"]),
                         ("AGENCE EXEMPLE", "FNAIM Var", DETAIL))
        self.assertFalse(any(key[0] == "mandat" for key in identity_keys(published)))
        for text in ("", AGENCY_BLOCK.format("info@example.org"),
                     AGENCY_BLOCK.format("Agence A") + AGENCY_BLOCK.format("Agence B")):
            self.assertNotIn("agency", parse_listing(DETAIL, content + text, communes=["Toulon"]))
