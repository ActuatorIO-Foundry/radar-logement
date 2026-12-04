"""Catalogue coverage and real listing removals carry independent evidence."""
import unittest
from unittest.mock import patch

from radar import discover, public_http
from radar.source_access import AccessPolicy
from radar.pipeline import run
from radar.public_http import AccessError, Reply
from radar.sources import fold

CAT = "https://www.orpi.com/location-immobiliere-evenos/louer-maison/"
DETAIL = "https://www.orpi.com/annonce-location-maison-t3-toulon-exemple/"
C21 = "https://www.century21.fr/annonces/location-appartement/v-la-crau/"


def scan(html="", *, start=CAT, final=None, cities=("Évenos",), seen=(), deferred=(), error=None):
    observed = []
    reply = Reply(final or start, 200, {"Content-Type": "text/html"}, html)
    with patch.object(discover, "read_page", return_value=reply, side_effect=error) as read:
        result = discover.scan_catalogue(start, cities, {fold(c): c for c in cities}, set(seen),
                                          set(deferred),
                                          lambda u, state: observed.append((u, state["state"])))
    return *result, read.call_count, observed


class CatalogueDiagnosticsTests(unittest.TestCase):
    def test_empty_never_inferred_from_unreadable_or_unparsed_catalogue(self):
        for html, expected, warning in [
            ("<main><h1>0 annonce trouvée</h1></main>", "empty", False),
            ("<h1>Locations à Évenos</h1><p>Une sélection de notre agence.</p>", "no_links", True),
            ("<script>hydrate()</script>", "unreadable", True),
            ('<meta name="robots" content="nofollow"><h1>Locations</h1>', "blocked", True),
        ]:
            with self.subTest(expected=expected):
                _, info, warnings, count, _ = scan(html)
                self.assertEqual((info["state"], bool(warnings), count), (expected, warning, 1))

    def test_duplicates_and_other_towns_are_counted_without_an_access_error(self):
        html = f'<a href="{DETAIL}">Maison à Toulon</a>'
        for cities, seen, outcome in [(("Évenos",), (), "outside"),
                                      (("Évenos", "Toulon"), (DETAIL,), "duplicates"),
                                      (("Évenos", "Toulon"), (), "links")]:
            with self.subTest(outcome=outcome):
                found, info, warnings, _, _ = scan(html, cities=cities, seen=seen)
                self.assertEqual(info["state"], outcome)
                self.assertEqual(info["rawLinks"], 1)
                self.assertEqual(warnings, [])
                self.assertEqual(bool(found), outcome == "links")

    def test_orpi_local_zero_is_compatible_with_suggestions_for_other_towns(self):
        html = ('<h1>Location de maisons et logements à louer à Évenos</h1><b>0</b>'
                '<h2>Découvrez toutes nos maisons à louer à Évenos</h2>'
                '<h2>Maisons à louer dans les communes à proximité de Évenos</h2>'
                f'<a href="{DETAIL}">Toulon</a>')
        found, info, warnings, _, _ = scan(html, cities=("Évenos", "Toulon"))
        self.assertEqual(info["state"], "empty")
        self.assertTrue(info["localEmpty"])
        self.assertEqual(len(found), 1)
        self.assertEqual(warnings, [])

    def test_gone_catalogue_and_deferred_retry_are_distinct_from_unavailable_ad(self):
        gone = AccessError("HTTP 410.", "unavailable", status=410, url=C21)
        _, info, warnings, count, _ = scan(start=C21, error=gone)
        self.assertEqual((info["state"], info["goneUrl"], count), ("gone", C21, 1))
        self.assertIn("inventaire inconnu", warnings[0])
        _, info, _, count, _ = scan(start=C21, deferred=(C21,))
        self.assertEqual((info["state"], count), ("deferred", 0))
        _, info, _, _, _ = scan("<h1>Locations</h1>", final="https://www.orpi.com/louer/")
        self.assertEqual(info["state"], "failed")
        redirected = AccessError("HTTP 410.", "unavailable", status=410, url="https://www.orpi.com/louer/")
        _, info, _, _, _ = scan(error=redirected)
        self.assertEqual(info["state"], "failed")
        self.assertNotIn("goneUrl", info)

    def test_http_detail_status_is_attributed_to_the_final_identity(self):
        for redirects, status, expected in [(False, 410, "unavailable"), (False, 404, "unavailable"),
                                            (True, 410, "unverified"), (True, 404, "unverified")]:
            with self.subTest(redirects=redirects, status=status):
                replies = [Reply(DETAIL, 301, {"Location": CAT}, "")] if redirects else []
                replies.append(Reply(CAT if redirects else DETAIL, status, {}, ""))
                with patch.object(public_http, "access_for", return_value=AccessPolicy("public_facts", None, "Fixture locale")), \
                        patch.object(public_http, "_rules", return_value=public_http.Rules("")), \
                     patch.object(public_http, "_request", side_effect=replies):
                    self.assertEqual(discover.inspect_listing(DETAIL)["outcome"], expected)

    def test_manual_search_rechecks_previous_withdrawals_and_their_syndication_alias(self):
        known = dict(id="old", city="Toulon", origin="live", status="unavailable", url=DETAIL, verification="unavailable")
        settings = dict(communes=["Toulon"], zones={"Centre": ["Toulon"]})
        alias = "https://www.orpi.com/annonce-location-maison-t3-toulon-autre/"
        for aliases in ([], [alias]):
            visited, saved = [], []
            def inspect(url):
                visited.append(url)
                if url == DETAIL:
                    return dict(outcome="unavailable", url=url, reason="HTTP 410.")
                return dict(outcome="active", url=url, city="Toulon", title="Maison")
            stats = run(settings, [dict(known, aliases=aliases)], lambda *args: ([], []), inspect,
                        lambda *args: None, saved.append)
            self.assertEqual(visited, [DETAIL, *aliases])
            self.assertEqual(stats["unavailable"], 0 if aliases else 1)
            self.assertEqual(len(saved), 1)
