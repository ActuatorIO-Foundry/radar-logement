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
    def test_deadline_and_deferred_catalogues_leave_other_towns_an_attempt_and_a_fallback(self):
        towns = ["Évenos", "Toulon"]
        first, second = [town_route(city, "orpi.com") for city in towns]
        fallback, extra = [town_route(city, "century21.fr") for city in towns]
        starts = [first, second, fallback, extra]
        ad = offer("Toulon", 0)
        pages = {first: "<h1>Locations à Évenos</h1>",
                 second: f'<a href="{ad}">Appartement à Toulon</a>',
                 fallback: "<p>0 annonce trouvée</p>",
                 ad: "<h1>Appartement à louer à Toulon</h1><p>T3, loyer 700 € CC.</p>"}
        for deferred in ((), (first,)):
            with self.subTest(deferred=deferred):
                clock = [0]
                calls, events = [], []
                def read(url):
                    calls.append(url)
                    clock[0] += 101
                    return Reply(url, 200, {}, pages[url])
                with patch.object(discover, "catalogues", return_value=starts), \
                        patch.object(discover, "ZONE_SECONDS", 0), \
                        patch.object(discover.time, "monotonic", side_effect=lambda: clock[0]), \
                        patch.object(discover, "read_page", side_effect=read):
                    rows, _ = discover.discover("Test", towns, lambda message: None, property_type="apartment",
                                                deferred_urls=deferred,
                                                on_catalogue=lambda url, state: events.append((url, state["state"])))
                self.assertEqual([url for url, state in events if state == "planned"], starts)
                self.assertEqual(calls, ([] if deferred else [first]) + [second, fallback, ad])
                self.assertIn((extra, "skipped"), events)
                self.assertIn((fallback, "empty"), events)
                self.assertEqual([r["city"] for r in rows], ["Toulon"])

    def test_slow_initial_round_preserves_time_for_distinct_local_agencies(self):
        primary = town_route("Toulon", "orpi.com")
        repeated_general = town_route("Toulon", "century21.fr")
        first = "https://www.agencejoly.com/location/1"
        same_agency = "https://www.agencejoly.com/location/2"
        second = "https://www.dufour.immo/nos-biens-location"
        starts = [primary, repeated_general, first, same_agency, second]
        clock, calls = [0], []
        def read(url):
            calls.append(url)
            clock[0] += 101 if url == primary else 60
            return Reply(url, 200, {}, "<p>0 annonce trouvée</p>")
        with patch.object(discover, "catalogues", return_value=starts), \
                patch.object(discover.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(discover, "read_page", side_effect=read):
            discover.discover("Test", ["Toulon"], lambda message: None, property_type="apartment")
        self.assertEqual(calls, [primary, first, second])

    def test_one_opportunity_per_town_even_beyond_shared_catalogue_quota(self):
        source = "https://www.orpi.com/immobilier-la-cadiere-d-azur/"
        candidates = [("Toulon", offer("Toulon", n)) for n in range(5)] + [("Ollioules", offer("Ollioules", 5))]
        html = "".join(f'<a href="{href}">Appartement {city}</a>' for city, href in candidates)
        details = {href: f"<h1>Appartement à louer à {city}</h1><p>T3, loyer 700 € CC.</p>" for city, href in candidates}
        pages = {source: html, **details}
        with patch.object(discover, "catalogues", return_value=[source]), \
                patch.object(discover, "MAX_PER_CATALOGUE", 2), patch.object(discover, "MAX_OFFERS", 1), \
                patch.object(discover, "MIN_EXTRA_OFFERS", 0), \
                patch.object(discover, "read_page", side_effect=lambda url: Reply(url, 200, {}, pages[url])) as read:
            rows, _ = discover.discover("Test", ["Toulon", "Ollioules"], lambda message: None)
        self.assertEqual([call.args[0] for call in read.call_args_list], [source, candidates[0][1], candidates[-1][1]])
        self.assertEqual([r["city"] for r in rows], ["Toulon", "Ollioules"])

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
