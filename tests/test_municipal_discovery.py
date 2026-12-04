import unittest
from unittest.mock import patch

from radar import discover
from radar.public_http import Reply
from radar.sources import fold, town_catalogues


def town_route(city, host):
    return next(url for url in town_catalogues(city, property_type="apartment") if host in url)


def offer(city, n):
    slug = fold(city).replace(" ", "-")
    return f"https://www.orpi.com/annonce-location-appartement-{slug}-exemple{n}/"


class MunicipalDiscoveryTests(unittest.TestCase):
    def test_every_planned_catalogue_is_visited_even_after_local_timeouts(self):
        towns = ["Évenos", "Toulon"]
        first, second = [town_route(city, "orpi.com") for city in towns]
        fallback, extra = [town_route(city, "century21.fr") for city in towns]
        starts = [first, second, fallback, extra]
        ad = offer("Toulon", 0)
        pages = {second: f'<a href="{ad}">Appartement à Toulon</a>',
                 fallback: "<p>0 annonce trouvée</p>", extra: "<p>Aucune annonce disponible</p>",
                 ad: "<h1>Appartement à louer à Toulon</h1><p>T3, loyer 700 € CC.</p>"}
        calls, events = [], []
        def read(url):
            calls.append(url)
            if url == first:
                raise discover.AccessError("Accès réseau impossible (TimeoutError).")
            return Reply(url, 200, {}, pages[url])
        with patch.object(discover, "catalogues", return_value=starts), patch.object(discover, "read_page", side_effect=read):
            rows, _ = discover.discover("Test", towns, lambda message: None, property_type="apartment",
                                        on_catalogue=lambda url, state: events.append((url, state["state"])))
        self.assertEqual([url for url, state in events if state == "planned"], starts)
        self.assertEqual(calls, starts + [ad])
        self.assertIn((first, "failed"), events)
        self.assertIn((extra, "empty"), events)
        self.assertEqual([r["city"] for r in rows], ["Toulon"])

    def test_all_catalogues_including_same_publisher_and_duplicates_are_scheduled_once(self):
        starts = [town_route("Toulon", "orpi.com"), town_route("Toulon", "century21.fr"),
                  "https://www.agencejoly.com/location/1", "https://www.agencejoly.com/location/2",
                  "https://www.dufour.immo/nos-biens-location"]
        def read(url):
            return Reply(url, 200, {}, "<p>0 annonce trouvée</p>")
        with patch.object(discover, "catalogues", return_value=starts + starts), patch.object(discover, "read_page", side_effect=read) as access:
            discover.discover("Test", ["Toulon"], lambda message: None, property_type="apartment")
        self.assertEqual([call.args[0] for call in access.call_args_list], starts)

    def test_every_opportunity_in_shared_catalogue_including_late_smaller_town(self):
        source = "https://www.orpi.com/immobilier-la-cadiere-d-azur/"
        candidates = [("Toulon", offer("Toulon", n)) for n in range(120)] + [("Ollioules", offer("Ollioules", 0))]
        html = "".join(f'<a href="{href}">Appartement {city}</a>' for city, href in candidates)
        details = {href: f"<h1>Appartement à louer à {city}</h1><p>T3, loyer 700 € CC.</p>" for city, href in candidates}
        pages = {source: html, **details}
        with patch.object(discover, "catalogues", return_value=[source]), \
                patch.object(discover, "read_page", side_effect=lambda url: Reply(url, 200, {}, pages[url])) as read:
            rows, _ = discover.discover("Test", ["Toulon", "Ollioules"], lambda message: None)
        self.assertCountEqual([call.args[0] for call in read.call_args_list], list(pages))
        self.assertEqual({r["url"] for r in rows}, set(details))
        self.assertEqual([r["city"] for r in rows[:2]], ["Toulon", "Ollioules"])

    def test_pagination_visits_every_numbered_page_and_next_after_an_unreadable_sibling(self):
        catalogue = town_route("Toulon", "orpi.com")
        pages = [catalogue] + [catalogue + f"?page={i}" for i in range(2, 6)]
        ads = [offer("Toulon", n) for n in range(4)]
        def card(href):
            return f'<a href="{href}">Appartement T3 Toulon</a>'
        html = {
            pages[0]: card(ads[0]) + '<nav aria-label="Pagination"><a href="?page=2"><span>2</span></a>'
                      '<a href="?page=3">3</a><a href="?page=8" rel="nofollow">8</a></nav>',
            # Page 3 repeats the first card, but has a new continuation.
            pages[2]: card(ads[0]) + '<link rel="next" href="?page=4" />',
            pages[3]: card(ads[1]) + '<a aria-label="Page suivante" href="?page=5"><svg></svg></a>',
            pages[4]: card(ads[2]) + card(ads[3]) + '<a rel="next" href="?page=3">Suivant</a>',
        }
        def read(url):
            if url == pages[1]:
                raise discover.AccessError("HTTP 503.")
            return Reply(url, 200, {}, html[url])
        report, inspected = {}, []
        def check(url):
            inspected.append(url)
            return {"outcome": "active", "city": "Toulon", "url": url}
        with patch.object(discover, "read_page", side_effect=read) as access:
            rows, warnings = discover.discover("Test", ["Toulon"], lambda *_: None, catalogue_urls=[catalogue],
                                              detail_reader=check, diagnostics=report)
        self.assertCountEqual([c.args[0] for c in access.call_args_list], pages)
        self.assertCountEqual(inspected, ads)
        self.assertCountEqual([r["url"] for r in rows], ads)
        self.assertTrue(any("HTTP 503" in w for w in warnings))
        self.assertEqual(report["catalogues"][catalogue]["pagesRead"], 4)
        self.assertEqual(report["uninspectedDetails"], [])

    def test_pagination_stops_repeated_document_with_recursively_nested_next_link(self):
        source = town_route("Toulon", "orpi.com")
        ad = offer("Toulon", 0)
        body = f'<a href="{ad}">Maison à Toulon</a><a href="suite/" rel="next">Suivant</a>'
        pages = {source: body, source + 'suite/': body}
        with patch.object(discover, "read_page", side_effect=lambda url: Reply(url, 200, {}, pages[url])) as read:
            found, _, _ = discover.scan_catalogue(source, ["Toulon"], {"toulon": "Toulon"}, set(), set(), lambda *_: None)
        self.assertEqual([call.args[0] for call in read.call_args_list], list(pages))
        self.assertEqual([url for url, _ in found], [ad])

    def test_same_catalogue_template_under_distinct_branches_can_lead_to_different_details(self):
        source = town_route("Toulon", "orpi.com")
        body = '<a href="suite/" rel="next">Suivant</a>'
        root = '<a href="a/" rel="next">A</a><a href="b/" rel="next">B</a>'
        ads = [offer("Toulon", 0), offer("Toulon", 1)]
        pages = {source: root, source + 'a/': body, source + 'b/': body,
                 source + 'a/suite/': f'<a href="{ads[0]}">Maison</a>',
                 source + 'b/suite/': f'<a href="{ads[1]}">Maison</a>'}
        with patch.object(discover, "read_page", side_effect=lambda url: Reply(url, 200, {}, pages[url])) as read:
            found, _, _ = discover.scan_catalogue(source, ["Toulon"], {"toulon": "Toulon"}, set(), set(), lambda *_: None)
        self.assertCountEqual([call.args[0] for call in read.call_args_list], list(pages))
        self.assertCountEqual([url for url, _ in found], ads)

    def test_shared_agency_keeps_listings_selected_in_another_batch(self):
        source = "https://www.orpi.com/immobilier-la-cadiere-d-azur/"
        allowed, outside = offer("Ollioules", 0), offer("Toulon", 1)
        pages = {source: f'<a href="{allowed}">Ollioules</a><a href="{outside}">Toulon</a>',
                 allowed: "<h1>Appartement à louer à Ollioules</h1><p>T3, loyer 700 € CC.</p>"}
        with patch.object(discover, "catalogues", return_value=[source]), \
                patch.object(discover, "read_page", side_effect=lambda url: Reply(url, 200, {}, pages[url])) as read:
            rows, _ = discover.discover("Test", ["Évenos"], lambda message: None, allowed_cities=["Évenos", "Ollioules"])
        self.assertEqual([r["city"] for r in rows], ["Ollioules"])
        self.assertEqual([call.args[0] for call in read.call_args_list], [source, allowed])

    def test_redirect_heading_must_name_the_town_searched(self):
        original = town_route("Toulon", "orpi.com")
        final = town_route("Ollioules", "orpi.com")
        page = discover.Page("<h1>Locations à Ollioules, proche de Toulon</h1>")
        self.assertFalse(discover._catalogue_redirect_matches(original, final, page, ["Toulon", "Ollioules"], "Toulon"))


if __name__ == "__main__":
    unittest.main()
