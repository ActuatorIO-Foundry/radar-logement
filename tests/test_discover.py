"""Small, network-independent fixtures for discovery and source-access regressions."""
import json
import socket
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from radar import discover as crawler
from radar import public_http
from radar.public_http import AccessError, Reply, Rules
from radar.sources import CATALOGUES, EAST_AGENCIES, is_detail, publisher, regional_group
from radar.seed import default_settings
from radar.store import Store


CAT = CATALOGUES["est"][0]
DETAIL = "https://www.dufour.immo/immobilier/exemple-invente-la-valette-du-var-location-fr_LA00000000.htm"
UNKNOWN = "https://www.dufour.immo/immobilier/exemple-invente-toulon-location-fr_LA00000001.htm"
AD = """
<html><head><title>T3 à louer</title></head><body>
<h1>Appartement T3, La Valette-du-Var</h1>
<p>Location au 3 ème étage, deux chambres et un garage fermé.</p>
<dl><dt>Surface habitable</dt><dd>53,30 m²</dd></dl>
<p>Dépôt de garantie 560 €. Loyer mensuel 735 € CC. Honoraires 400 €.</p>
<footer>Cave au rez-de-chaussée, 800 € ailleurs.</footer></body></html>"""


def reply(url, html):
    return Reply(url, 200, {"Content-Type": "text/html"}, html)


class DiscoveryTests(unittest.TestCase):
    def test_explicit_fields_only(self):
        row = crawler.parse_listing(DETAIL, AD)
        self.assertEqual((row["outcome"], row["city"], row["bedrooms"], row["floor"], row["garage"]),
                         ("active", "La Valette-du-Var", 2, 3, "closed"))
        self.assertEqual((row["area"], row["price"], row["price_basis"]), (53.3, 735, "CC"))
        unknown = crawler.parse_listing(UNKNOWN, "<h1>T3 à louer à Toulon</h1><p>Appartement à proximité du port ; un cellier au rez-de-chaussée. Loyer de base 720 €/mois.</p>")
        self.assertEqual((unknown["bedrooms"], unknown["floor"], unknown["garage"], unknown["price_basis"]), (None, None, "unknown", "HC"))

    def test_structured_data_and_removed_pages(self):
        offer = {"@context": "https://schema.org", "@type": "Apartment", "floorSize": {"value": 54.2},
                 "numberOfBedrooms": 2, "floorLevel": "0", "address": {"addressLocality": "Toulon"},
                 "offers": {"@type": "Offer", "price": "735.50", "priceCurrency": "EUR"}}
        html = '<script type="application/ld+json">' + json.dumps(offer) + '</script><h1>Appartement à louer</h1><p>Appartement comprenant un séjour et une place dans un garage collectif de la résidence.</p>'
        row = crawler.parse_listing(UNKNOWN, html)
        self.assertEqual((row["floor"], row["price"], row["price_basis"], row["garage"]), (0, 735.50, None, "space"))
        self.assertEqual(crawler.parse_listing(UNKNOWN, "<h1>Cette annonce n'est plus disponible</h1>")["outcome"], "unavailable")
        self.assertEqual(crawler.parse_listing(UNKNOWN, "<title>Just a moment...</title>")["outcome"], "blocked")

    def test_catalogue_links_and_fetch_from_source_for_current_city(self):
        item_list = {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": DETAIL}]}
        catalogue = '<script type="application/ld+json">' + json.dumps(item_list) + '</script><a href="' + DETAIL + '?utm_source=test">Consulter</a><a href="' + UNKNOWN + '">Toulon</a>'
        with patch.object(crawler, "catalogues", return_value=(CAT,)), patch.object(crawler, "read_page", side_effect=lambda url: reply(url, catalogue if url == CAT else AD)) as read:
            found, warnings = crawler.discover("Est", ["La Valette-du-Var"], lambda _: None)
        self.assertEqual(warnings, [])
        self.assertCountEqual([r["url"] for r in found], [DETAIL + "?utm_source=test", DETAIL])
        self.assertIs(found[0]["_inspectedByDiscovery"], True)
        self.assertEqual([call.args[0] for call in read.call_args_list], [CAT, DETAIL + "?utm_source=test", DETAIL])

    def test_only_published_urls_are_checked_against_query_specific_robots(self):
        tagged = DETAIL + "?utm_source=test"
        distinct = DETAIL + "?lot=2"
        html = f'<a href="{tagged}">Consulter</a><a href="{distinct}">Autre annonce</a>'
        rules = Rules("User-agent: *\nDisallow: /*?utm_source=test$")
        diagnostics = {}
        def request(url, *_):
            return reply(url, html if url == CAT else AD)
        with patch.object(public_http, "_rules", return_value=rules), patch.object(public_http, "_request", side_effect=request) as read:
            found, _ = crawler.discover("Est", ["La Valette-du-Var"], lambda _: None, catalogue_urls=[CAT], diagnostics=diagnostics)
        self.assertEqual([call.args[0] for call in read.call_args_list], [CAT, distinct])
        self.assertEqual(diagnostics["detailErrors"][tagged]["outcome"], "blocked")
        self.assertIn("robots.txt", diagnostics["detailErrors"][tagged]["reason"])
        self.assertEqual([r["url"] for r in found], [distinct])
        # A separate, explicitly published clean anchor is independently eligible.
        html += f'<a href="{DETAIL}">Consulter</a>'
        with patch.object(public_http, "_rules", return_value=rules), patch.object(public_http, "_request", side_effect=request) as read:
            found, _ = crawler.discover("Est", ["La Valette-du-Var"], lambda _: None, catalogue_urls=[CAT])
        self.assertCountEqual([call.args[0] for call in read.call_args_list], [CAT, distinct, DETAIL])
        self.assertCountEqual([r["url"] for r in found], [distinct, DETAIL])

    def test_explicit_nofollow_is_retained_for_structured_and_tracking_variants(self):
        structured = json.dumps({"@type": "ListItem", "item": DETAIL})
        html = (f'<script type="application/ld+json">{structured}</script><a href="{DETAIL}">fiche</a>'
                f'<a href="{DETAIL}?utm_source=test" rel="external nofollow">fiche</a>'
                f'<a href="{DETAIL}?lot=2">autre</a>')
        self.assertEqual(crawler.catalogue_links(CAT, crawler.Page(html))[0], [(DETAIL + "?lot=2", "autre")])

    def test_redirect_to_another_functional_id_does_not_verify_or_retire_original(self):
        original, other = DETAIL + "?lot=1", DETAIL + "?lot=2"
        with patch.object(crawler, "read_page", return_value=reply(other, AD)):
            self.assertEqual(crawler.inspect_listing(original)["outcome"], "unverified")
        with patch.object(crawler, "read_page", side_effect=AccessError("HTTP 410.", "unavailable", status=410, url=other)):
            self.assertEqual(crawler.inspect_listing(original)["outcome"], "unverified")
        with patch.object(crawler, "read_page", return_value=reply(original + "&utm_campaign=test", AD)):
            self.assertEqual(crawler.inspect_listing(original)["outcome"], "active")

    def test_discovery_for_new_commune_visits_catalogue_and_checks_each_address(self):
        starts = crawler.catalogues("Autres communes", ["Rennes"])
        orpi = "https://www.orpi.com/location-immobiliere-rennes/louer-appartement/"
        century = "https://www.century21.fr/annonces/location-appartement/v-rennes/"
        self.assertIn(orpi, starts)
        self.assertIn(century, starts)
        studio = "https://www.orpi.com/annonce-location-appartement-studio-rennes-exemple-fictif/"
        neighbour = "https://www.century21.fr/trouver_logement/detail/0000000000/"
        detail = "<h1>Studio à louer à Rennes</h1><p>Studio de 29 m², loyer 510 € par mois charges comprises.</p>"
        address = {"@type": "Apartment", "address": {"addressLocality": "Nantes"}}
        pages = {
            **dict.fromkeys(starts, "<p>Aucune annonce de location disponible.</p>"),
            orpi: f'<a href="{studio}">Studio T1 Rennes</a>',
            century: f'<a href="{neighbour}">Studio</a>',
            studio: detail,
            neighbour: detail + '<script type="application/ld+json">' + json.dumps(address) + "</script>",
        }
        with patch.object(crawler, "read_page", side_effect=lambda url: reply(url, pages[url])) as read:
            found, _ = crawler.discover("Autres communes", ["Rennes"], lambda _: None)
        self.assertEqual({call.args[0] for call in read.call_args_list}, set(pages))
        self.assertEqual([(r["city"], r["url"], r["price_basis"]) for r in found], [("Rennes", studio, "CC")])

    def test_eastern_agencies_and_town_catalogues_follow_profile(self):
        towns = ["Hyères", "La Crau", "La Farlède", "Pierrefeu-du-Var", "La Londe-les-Maures"]
        urls = crawler.catalogues("Ancien groupe", towns, property_type="apartment")
        for url in EAST_AGENCIES:
            self.assertEqual(urls.count(url), 1)
        for town, slug in zip(towns, ["hyeres-83400", "la-crau-83260", "la-farlede-83210",
                                       "pierrefeu-du-var-83390", "la-londe-les-maures-83250"]):
            self.assertEqual(regional_group(town), "Est")
            self.assertIn(f"https://www.lesiteimmo.com/louer/appartement/{slug}", urls)
        self.assertNotIn("https://www.lesiteimmo.com/louer/maison/hyeres-83400", urls)
        houses = crawler.catalogues("Est", ["Hyères"], property_type="house")
        self.assertIn("https://www.lesiteimmo.com/louer/maison/hyeres-83400", houses)
        outside = crawler.catalogues("Est", ["La Garde (INSEE 38177)"])
        self.assertTrue(set(EAST_AGENCIES).isdisjoint(outside))
        self.assertFalse(any("83130" in url for url in outside))

    def test_small_zones_take_turns_after_restart_without_partial_scope_warning(self):
        towns = ["Hyères", "La Crau", "La Farlède"]
        with TemporaryDirectory() as directory:
            store = Store(directory, [], default_settings())
            store.update_settings({"communes": towns})
            first_towns = []
            for _ in towns:
                store = Store(directory, [], default_settings())
                run = store.create_run()
                planned = run["settings"]["zones"]["Est"]
                self.assertEqual(set(planned), set(towns))
                self.assertFalse(any(event["name"] == "Périmètre" for event in run["events"]))
                first_towns.append(planned[0])
                store.update_run(run["id"], lambda row: row.update(status="completed"))
            self.assertEqual(set(first_towns), set(towns))
        early = crawler.catalogues("Est", towns, property_type="apartment")[:6]
        self.assertIn("https://www.lesiteimmo.com/louer/appartement/hyeres-83400", early)
        self.assertTrue(any("orpi.com" in url and "la-crau" in url for url in early))
        self.assertTrue(any("century21.fr" in url and "la%2Bfarlede" in url for url in early))

    def test_eastern_catalogues_admit_only_residential_detail_paths(self):
        paths = {
            "https://www.victoria-immobilier.com/location/1": (
                "/location/3-la-crau/appartement/123-t2-exemple",
                "/location/3-la-crau/garage/111-exemple"),
            "https://www.sudprodimmo.com/location/1": (
                "/location/21-hyeres/studio/456-studio-exemple",
                "/vente/21-hyeres/studio/999-exemple"),
            "https://www.agencedesilesdhyeres.fr/location/1": (
                "/location/83-var/1-hyeres/1-maison/t5/123-villa/",
                "/location-saisonniere/83-var/1-hyeres/1-maison/t5/123-villa/"),
        }
        for catalogue, (path, other) in paths.items():
            with self.subTest(catalogue=catalogue):
                url = crawler.urljoin(catalogue, path)
                page = crawler.Page(f'<a href="{path}">Voir le bien</a><a href="{other}">Autre</a>')
                self.assertEqual(crawler.catalogue_links(catalogue, page)[0], [(url, "Voir le bien")])
                self.assertFalse(is_detail(catalogue))
                html = "<h1>Appartement à louer</h1><p>Appartement de 50 m² situé au premier étage.</p><p>Loyer CC* / mois 790 €</p>"
                row = crawler.parse_listing(url, html, communes=("Hyères", "La Crau"))
                self.assertEqual((row['outcome'], row['price'], row['price_basis']), ('active', 790, 'CC'))
                self.assertIn(row['city'], ("Hyères", "La Crau"))
                gone = html.replace("Appartement à louer", "Hyères (83400) DÉJÀ LOUÉ")
                self.assertEqual(crawler.parse_listing(url, gone)['outcome'], 'unavailable')
                paused = html.replace("Appartement de 50", "Annonce actuellement en pause. Appartement de 50")
                self.assertEqual(crawler.parse_listing(url, paused)['outcome'], 'unavailable')

    def test_arrondissements_nearby_towns_and_uncertain_locations(self):
        self.assertIsNone(crawler.find_city("Appartement à Lillebonne", ["Lille"]))
        self.assertIsNone(crawler.find_city("Entre Rennes et Nantes", ["Rennes", "Nantes"]))
        self.assertEqual(crawler.find_city("Au cœur de Lyon 3ème", ["Lyon"]), "Lyon 3")
        self.assertEqual(crawler.find_city("Appartement à Lyon (69003)", ["Lyon 3"]), "Lyon 3")
        self.assertIsNone(crawler.find_city("Proche de Rennes", ["Rennes"]))
        self.assertEqual(crawler.find_city("Lyon 3 pièces", ["Lyon 3", "Lyon"]), "Lyon")
        self.assertEqual(crawler._locality({"addressLocality": "Lyon", "postalCode": "69004"}), "Lyon 4")
        self.assertIsNone(crawler.selected_city("Lyon 4", {"lyon 3": "Lyon 3"}))
        self.assertEqual(crawler.selected_city("Lyon 4", {"lyon": "Lyon"}), "Lyon")

    def test_failures_do_not_claim_vacancy_or_empty_inventory(self):
        with patch.object(crawler, "catalogues", return_value=(CAT,)), patch.object(crawler, "read_page", side_effect=AccessError("HTTP 429", "blocked")):
            rows, warnings = crawler.discover("Est", ["Solliès-Pont"], lambda _: None)
            self.assertEqual(rows, [])
            self.assertTrue(any("429" in w for w in warnings))
            self.assertEqual(crawler.inspect_listing(DETAIL)["outcome"], "blocked")
        with patch.object(crawler, "read_page", return_value=reply(CAT, AD)):
            self.assertEqual(crawler.inspect_listing(DETAIL)["outcome"], "unverified")
        with patch.object(crawler, "read_page", side_effect=AccessError("HTTP 410", "unavailable")):
            self.assertEqual(crawler.inspect_listing(DETAIL)["outcome"], "unavailable")

    def test_manual_portals_block_direct_automatic_reads_including_robots(self):
        examples = {"leboncoin.fr": "/ad/locations/999999999", "seloger.com": "/annonce/location/exemple"}
        for domain, path in examples.items():
            for prefix in ("", "www."):
                host = prefix + domain
                url = "https://" + host + path
                with self.subTest(host=host), patch.object(public_http, "_request") as fetch, patch.object(public_http, "_connection") as connect:
                    self.assertTrue(is_detail(url))
                    self.assertTrue(publisher(url).manual_only)
                    for target in (url, "https://" + host + "/robots.txt"):
                        with self.assertRaises(AccessError) as denial:
                            public_http.read_page(target)
                        self.assertEqual(denial.exception.outcome, "blocked")
                    self.assertEqual(crawler.inspect_listing(url)["outcome"], "blocked")
                    with self.assertRaises(AccessError):
                        public_http.check_source_connection(host)
                    fetch.assert_not_called()
                    connect.assert_not_called()

    def test_redirect_to_manual_portal_stops_before_request_or_robot_rules(self):
        for portal in ("www.leboncoin.fr", "seloger.com"):
            redirected = Reply(DETAIL, 302, {"Location": "https://" + portal + "/annonce"}, "")
            with self.subTest(host=portal), patch.object(public_http, "_rules", return_value=Rules("")) as rules, \
                    patch.object(public_http, "_request", return_value=redirected) as fetch:
                with self.assertRaises(AccessError) as denial:
                    public_http.read_page(DETAIL)
                self.assertEqual(denial.exception.outcome, "blocked")
                rules.assert_called_once_with("www.dufour.immo")
                fetch.assert_called_once_with(DETAIL, public_http.BODY_LIMIT, rules.return_value.delay)

    def test_dns_failure_survives_robots_cache_and_preserves_backoff(self):
        host = "www.dufour.immo"
        with patch.object(public_http, "_CACHE", {}), patch.object(public_http, "_NEXT", {}), \
                patch.object(public_http, "getproxies", return_value={}), \
                patch.object(public_http.socket, "getaddrinfo", side_effect=socket.gaierror(-2, "Name lookup failed")) as resolve:
            for _ in range(2):
                result = crawler.inspect_listing(DETAIL)
                self.assertEqual(result["outcome"], "unverified")
                self.assertIn("Résolution DNS impossible pour " + host, result["reason"])
                self.assertNotIn("gaierror", result["reason"])
            self.assertEqual(resolve.call_count, 1)
            self.assertIn(host, public_http._NEXT)

    def test_robots_www_paths_and_public_dns(self):
        r = Rules("User-agent: *\nDisallow: /\nUser-agent: LogementRadar\nDisallow: /immobilier/*\nAllow: /immobilier/detail$\nCrawl-delay: 2")
        self.assertFalse(r.permits("/immobilier/detail?q=1"))
        self.assertTrue(r.permits("/immobilier/detail"))
        self.assertTrue(r.permits("/catalogue"))
        self.assertEqual(r.delay, 2)
        for url in ("http://www.dufour.immo/", "https://user@www.dufour.immo/a", "https://www.dufour.immo:81/a", "https://127.0.0.1/a", "https://www.dufour.immo.evil.invalid/a", "https://www.dufour.immo/%2e%2e/private"):
            with self.assertRaises(AccessError):
                public_http.safe_url(url)
        address = (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))
        with patch.object(public_http.socket, "getaddrinfo", return_value=[address]):
            with self.assertRaises(AccessError):
                public_http._addresses("www.dufour.immo")
        forbidden_redirect = Reply(DETAIL, 302, {"Location": "https://127.0.0.1/private"}, "")
        with patch.object(public_http, "_rules", return_value=Rules("")), patch.object(public_http, "_request", return_value=forbidden_redirect) as request:
            with self.assertRaises(AccessError):
                public_http.read_page(DETAIL)
            self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
