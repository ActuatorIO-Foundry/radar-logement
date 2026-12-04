import unittest
from unittest.mock import patch

from radar import discover, public_http
from radar.public_http import AccessError, ReadDeferred, Reply


class DetailDiagnosticsTests(unittest.TestCase):
    def test_only_read_failures_are_site_errors_and_a_catalogue_hint_is_not_an_address(self):
        catalogue = "https://www.orpi.com/location-immobiliere-toulon/louer-appartement/"
        urls = [f"https://www.orpi.com/annonce-location-appartement-exemple-{n}/" for n in range(8)]
        cards = "".join(f'<a href="{url}">Appartement à Toulon</a>' for url in urls)
        details = {
            urls[0]: AccessError("HTTP 403.", "blocked"),
            urls[1]: AccessError("HTTP 503."),
            urls[2]: "<h1>Appartement à Toulon</h1>",
            urls[3]: AccessError("HTTP 410.", "unavailable", status=410, url=urls[3]),
            urls[4]: "<h1>Appartement en location</h1><p>Loyer 730 € CC. Deux chambres individuelles.</p>",
            urls[5]: "<h1>Vente appartement à Toulon</h1><p>Bien disponible à la vente.</p>",
            urls[6]: Reply(catalogue, 200, {}, cards),
        }

        def read(url):
            page = cards if url == catalogue else details[url]
            if isinstance(page, AccessError):
                raise page
            return page if isinstance(page, Reply) else Reply(url, 200, {}, page)

        diagnostics = {}
        with patch.object(discover, "catalogues", return_value=[catalogue]), \
                patch.object(discover, "read_page", side_effect=read), \
                patch.object(discover, "MIN_EXTRA_OFFERS", 0), patch.object(discover, "MAX_OFFERS", 7):
            discover.discover("Centre", ["Toulon"], lambda *_: None, diagnostics=diagnostics)

        self.assertEqual(diagnostics["attemptedDetails"], urls[:7])
        self.assertEqual(diagnostics["uninspectedDetails"], [urls[7]])
        self.assertEqual(diagnostics["detailUncertain"], [urls[i] for i in (1, 2, 4, 5, 6)])
        self.assertEqual(set(diagnostics["retiredListings"]), {urls[3]})
        errors = diagnostics["detailErrors"]
        self.assertEqual(set(errors), {urls[i] for i in (0, 1, 6)})
        self.assertEqual(errors[urls[0]], {"outcome": "blocked", "reason": "HTTP 403.", "city": None})
        self.assertTrue(all(error["city"] is None for error in errors.values()))

    def test_pagination_error_identifies_the_exact_requested_page(self):
        url = "https://www.orpi.com/location-immobiliere-toulon/louer-appartement/"
        following = url + "?page=2"
        responses = [Reply(url, 200, {}, f'<h1>Locations à Toulon</h1><a rel="next" href="{following}">Suite</a>'),
                     AccessError("HTTP 503.")]
        with patch.object(discover, "read_page", side_effect=responses):
            _, info, _ = discover.scan_catalogue(url, ["Toulon"], {"toulon": "Toulon"}, set(), set(), set(),
                                                float("inf"), lambda *_: None)
        self.assertEqual((info["pagesRead"], info["errorUrl"], info["state"]), (1, following, "failed"))

    def test_empty_detail_and_manual_only_portal_are_distinguished(self):
        url = "https://www.orpi.com/annonce-location-appartement-toulon-exemple/"
        with patch.object(discover, "read_page", return_value=Reply(url, 200, {}, "<script>hydrate()</script>")):
            empty = discover.inspect_listing(url)
        self.assertEqual((empty["outcome"], empty["siteError"]), ("unverified", True))
        with patch.object(discover, "read_page") as read:
            manual = discover.inspect_listing("https://www.leboncoin.fr/ad/locations/999")
        read.assert_not_called()
        self.assertEqual((manual["outcome"], manual["siteError"]), ("blocked", False))

    def test_preexisting_host_delay_does_not_send_a_request_or_cache_a_robots_error(self):
        url = "https://www.orpi.com/annonce-location-appartement-toulon-exemple/"
        host = "www.orpi.com"
        with patch.dict(public_http._CACHE, clear=True), patch.dict(public_http._NEXT, {host: 100}), \
                patch.object(public_http.time, "monotonic", return_value=0), patch.object(public_http, "_connection") as connect:
            row = discover.inspect_listing(url)
            self.assertTrue(row["readDeferred"])
            self.assertFalse(row["siteError"])
            self.assertNotIn(host, public_http._CACHE)
            connect.assert_not_called()

    def test_deferred_detail_remains_uninspected_while_http_429_is_reported(self):
        catalogue = "https://www.orpi.com/location-immobiliere-toulon/louer-appartement/"
        limited = "https://www.orpi.com/annonce-location-appartement-toulon-limite/"
        waiting = "https://www.orpi.com/annonce-location-appartement-toulon-attente/"
        cards = "".join(f'<a href="{url}">Toulon</a>' for url in (limited, waiting))
        diagnostics = {}
        responses = [Reply(catalogue, 200, {}, cards), AccessError("HTTP 429.", "blocked"), ReadDeferred()]
        with patch.object(discover, "catalogues", return_value=[catalogue]), \
                patch.object(discover, "read_page", side_effect=responses):
            _, warnings = discover.discover("Centre", ["Toulon"], lambda *_: None, diagnostics=diagnostics)
        self.assertEqual(set(diagnostics["detailErrors"]), {limited})
        self.assertEqual(diagnostics["uninspectedDetails"], [waiting])
        self.assertEqual(diagnostics["attemptedDetails"], [limited])
        self.assertEqual(diagnostics["detailUncertain"], [])
        self.assertTrue(any("Lecture différée" in w for w in warnings))

    def test_catalogue_delay_before_first_request_and_after_redirect_or_pagination(self):
        url = "https://www.orpi.com/location-immobiliere-toulon/louer-appartement/"
        second = url + "?page=2"
        first_page = Reply(url, 200, {"Content-Type": "text/html"},
                           f'<h1>Locations à Toulon</h1><a rel="next" href="{second}">Suite</a>')
        with patch.object(public_http, "_rules", return_value=public_http.Rules("")):
            for pages, started, read in [
                ([ReadDeferred()], False, 0),
                ([Reply(url, 301, {"Location": second}, ""), ReadDeferred()], True, 0),
                ([first_page, ReadDeferred()], True, 1),
            ]:
                with self.subTest(started=started, read=read), patch.object(public_http, "_request", side_effect=pages):
                    _, info, warnings = discover.scan_catalogue(url, ["Toulon"], {"toulon": "Toulon"}, set(), set(), set(),
                                                              float("inf"), lambda *_: None)
                    self.assertTrue(info["readDeferred"])
                    self.assertEqual((info["state"], info["attemptedBeforeDeferral"], info["pagesRead"]),
                                     ("deferred", started, read))
                    self.assertEqual(warnings, [])
