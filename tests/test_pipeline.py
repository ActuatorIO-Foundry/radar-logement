import copy
import threading
import unittest

from radar.pipeline import assess_listing, normalize_url, run


SETTINGS = {"zones": {"Ouest": ["Bandol"], "Centre": ["Toulon"], "Est": ["La Crau"]},
            "communes": ["Bandol", "Toulon", "La Crau"], "budgetTarget": 750, "budgetMax": 850}
URL = "https://agence.example/location/123"
FULL = {"outcome": "active", "url": URL, "city": "Toulon", "title": "Appartement T3",
        "price": 745, "price_basis": "CC", "garage": "closed",
        "text": "Résidence principale. Deux chambres. Appartement au 2e étage. Quartier résidentiel et résidence calme. DPE B."}


def probe(known=None, result=None, hits=None, settings=None, warnings=None):
    rows, events = [], []
    def discover(zone, city, log):
        log("Catalogue public consulté")
        return (hits if hits is not None else [{"url": URL, "city": "Toulon"}]) if zone == "Centre" else [], warnings or []
    def inspect(url):
        return (result(url) if callable(result) else result) or FULL.copy()
    stats = run(settings or SETTINGS, known or [], discover, inspect, lambda *e: events.append(e), rows.append)
    return stats, rows


class TestRentalPipeline(unittest.TestCase):
    def test_regions_really_run_in_parallel_and_respect_scope(self):
        barrier = threading.Barrier(3)
        seen = {}
        def discover(zone, cities, log):
            seen[zone] = cities
            barrier.wait(timeout=4)
            return [], []
        stats = run(SETTINGS, [], discover, lambda u: self.fail(u), lambda *e: None, lambda x: None)
        self.assertEqual(seen, SETTINGS["zones"])
        self.assertEqual(stats["status"], "partial")
        only = dict(SETTINGS, communes=["Toulon"])
        stages = []
        run(only, [], lambda z, cities, log: (stages.append((z, cities)) or [], []),
            lambda url: self.fail(url), lambda *e: None, lambda x: None)
        self.assertEqual(stages, [("Centre", ["Toulon"])])

    def test_new_requires_verified_individual_and_all_scores_explainable(self):
        stats, rows = probe()
        self.assertEqual((stats["status"], stats["verified"], stats["new"]), ("completed", 1, 1))
        row = rows[0]
        self.assertEqual((row["status"], row["floor"], row["bedrooms"]), ("candidate", 2, 2))
        self.assertEqual(row["score"], sum(d["points"] for d in row["scoreDetails"].values()))
        self.assertEqual({"budget": 30, "requirements": 70}, row["scoreWeights"])
        self.assertEqual((row["score"], row["confidence"]), (100, "high"))
        self.assertEqual(row["scoreMode"], "profile")
        self.assertEqual(row["match"]["missing"], [])

    def test_restrictions_and_incomplete_budget(self):
        for fact, expected in [({"price_basis": None}, "review"), ({"price_basis":"HC"}, "review"),
                               ({"floor": 0}, "excluded"), ({"bedrooms": 1}, "excluded"),
                               ({"text": "Bail mobilité, deux chambres au 2e étage."}, "excluded"),
                               ({"price": 900}, "excluded")]:
            with self.subTest(fact=fact):
                _, rows = probe(result=dict(FULL, **fact))
                self.assertEqual(rows[0]["status"], expected)
                if fact.get("price_basis", "CC") != "CC":
                    self.assertIsNone(rows[0]["price"])
                    self.assertEqual(rows[0]["listedPrice"], 745)
                    self.assertEqual(rows[0]["scoreDetails"]["budget"]["points"], 0)
        _, rows = probe(result=dict(FULL, garageExtra=120, parkingIncluded=False))
        self.assertEqual((rows[0]["price"], rows[0]["status"]), (745, "candidate"))
        with_parking = dict(SETTINGS, criteria={"parking":"closed"})
        evaluated = assess_listing(rows[0], with_parking)
        self.assertEqual((evaluated["price"], evaluated["status"]), (865, "excluded"))
        self.assertEqual(assess_listing({**rows[0], **evaluated}, with_parking)["price"], 865)
        unpriced = assess_listing({**rows[0], "garageExtra": None}, with_parking)
        self.assertIsNone(unpriced["price"])
        self.assertEqual(unpriced["status"], "review")

    def test_fresh_inspection_records_and_then_rechecks_garage_measurements(self):
        profile = dict(SETTINGS, criteria={"minGarageWidth":2.7})
        _, first = probe(result=dict(FULL, garageWidth=2.75, parkingIncluded=True), settings=profile)
        self.assertEqual((first[0]["status"], first[0]["garageWidth"]), ("candidate", 2.75))
        next_run, refreshed = probe(first, result=dict(FULL, parkingIncluded=True, text=FULL["text"] + " Garage de 15 m²."), settings=profile)
        self.assertEqual((next_run["changed"], refreshed[0]["status"]), (1, "review"))
        self.assertNotIn("garageWidth", refreshed[0])

    def test_baseline_is_immutable_and_sparse_refresh_discards_stale_evidence(self):
        old = {"origin":"baseline", "id":"C01", "url":"https://primary.example/lot/12",
               "aliases":[URL], "city":"Toulon", "title":"Version vérifiée", "score":72,
               "price":745, "priceBasis":"CC", "garage":"closed", "floor":"2e", "bedrooms":2,
               "status":"candidate"}
        baseline = copy.deepcopy(old)
        sparse = {"outcome":"active", "city":"Toulon","url":URL}
        stats, rows = probe([old], sparse)
        self.assertEqual(old, baseline)
        self.assertEqual((stats["new"], rows[0]["baselineId"], rows[0]["origin"], rows[0]["score"]), (0, "C01", "live", 18))
        again, next_rows = probe([old, rows[0]], sparse)
        self.assertEqual(next_rows[0]["id"], rows[0]["id"])
        self.assertEqual(again["new"], 0)
        self.assertNotEqual(next_rows[0]["id"], "C01")

    def test_price_change_never_reuses_previous_score(self):
        old = {"origin":"baseline", "id":"B1", "url":URL,"city":"Toulon",
               "price":710, "priceBasis":"CC", "score":85, "scoreBreakdown":{"other":85}}
        result = {"outcome":"active","city":"Toulon","url":URL,"price":750,"price_basis":"CC"}
        _, rows = probe([old], result)
        self.assertEqual((rows[0]["previousPrice"], rows[0]["scoreBreakdown"]["budget"]), (710, 30))
        self.assertEqual(rows[0]["score"], 48)
        self.assertEqual(rows[0]["status"], "review")

    def test_manual_entries_are_neither_reinspected_nor_overwritten(self):
        private = {"origin":"manual", "id":"M1", "url":URL, "city":"Toulon",
                   "aliases":["https://private.example/lot"], "notes":"Visite vendredi."}
        copy_of_private = copy.deepcopy(private)
        def fail(url):
            raise AssertionError(url)
        stats, rows = probe([private], hits=[], result=fail)
        self.assertEqual((stats["checkedUrls"], stats["unverified"], rows), ([], 0, []))
        stats, rows = probe([private], result={"outcome":"blocked"})
        self.assertEqual((stats["checkedUrls"], stats["duplicates"], rows), ([URL], 1, []))
        stats, rows = probe([private])
        self.assertEqual((stats["verified"], stats["new"], stats["duplicates"], rows), (1, 0, 1, []))
        self.assertEqual(private, copy_of_private)

    def test_blocked_unknown_not_published_and_existing_does_not_disappear(self):
        blocked = {"outcome":"blocked","reason":"HTTP 403"}
        for existing in [[], [{"id":"B","origin":"baseline","url":URL,"city":"Toulon","score":81}]]:
            stats, rows = probe(existing, blocked)
            self.assertEqual((stats["status"], stats["new"], stats["blocked"], rows), ("failed", 0, 1, []))
        _, live = probe()
        _, rows = probe(live, blocked)
        self.assertEqual((rows[0]["verification"], rows[0]["status"]), ("blocked", "review"))
        _, gone = probe(live, {"outcome":"unavailable","reason":"HTTP 410"})
        self.assertEqual(gone[0]["status"], "unavailable")

    def test_every_saved_listing_is_checked_even_after_the_last_run_was_inconclusive(self):
        old = [dict(id=str(n), url=URL + str(n), origin="baseline", city="Toulon") for n in range(13)]
        failure = {"outcome":"unverified", "reason":"HTTP 503"}
        stats, rows = probe(old, failure, hits=[])
        self.assertEqual((len(stats["checkedUrls"]), rows), (len(old), []))
        more, _ = probe(old, failure, hits=[], settings=dict(SETTINGS, _recentChecks=stats["checkedUrls"]))
        self.assertEqual(set(more["checkedUrls"]), {row["url"] for row in old})

    def test_duplicate_equivalent_urls_mirrors_and_false_duplicates(self):
        self.assertEqual(normalize_url(URL + "?id=3&utm_campaign=test#gallery"), URL+"?id=3")
        self.assertNotEqual(normalize_url(URL+"?id=8"), normalize_url(URL+"?id=9"))
        mirror = "https://portail.example/locations/999"
        third = "https://autre.example/locations/999"
        hits = [{"url": URL,"city":"Toulon","agency":"ABC","agencyReference":"mandat-380"},
                {"url": mirror,"city":"Toulon","agency":"ABC","agencyReference":"mandat-380"},
                {"url": third,"city":"Toulon"}]
        def inspect(url):
            if url == URL:
                return {"outcome":"unavailable"}
            return dict(FULL, url=url)
        stats, rows = probe(result=inspect, hits=hits)
        self.assertEqual((stats["duplicates"], stats["new"], len(rows)), (1, 2, 2))
        self.assertEqual(set(stats["checkedUrls"]), {URL,mirror,third})
        self.assertIn(URL,rows[0]["aliases"])
        self.assertEqual(rows[0]["url"],mirror)

    def test_published_url_variants_are_checked_against_their_own_access_rules(self):
        forbidden = URL + "?utm_source=portail"
        def inspect(url):
            if url == forbidden:
                return {"outcome": "blocked", "siteError": True, "reason": "Accès refusé par robots.txt."}
            return dict(FULL, url=url)
        for first, second in [(forbidden, URL), (URL, forbidden)]:
            with self.subTest(first=first):
                hits = [{"url": first, "city": "Toulon"}, {"url": second, "city": "Toulon"}]
                stats, rows = probe(hits=hits, result=inspect)
                self.assertEqual(stats["checkedUrls"], [first, second])
                self.assertEqual((stats["verified"], stats["blocked"], stats["detailUrlsChecked"]), (1, 1, 2))
                self.assertEqual((rows[0]["url"], rows[0]["aliases"]), (URL, [forbidden]))

    def test_every_candidate_in_a_zone_is_checked_and_baseline_status_is_refreshed(self):
        hits = [{"url": URL + str(n),"city":"Toulon"} for n in range(151)]
        unavailable = {"outcome": "blocked"}
        stats, _ = probe(result=unavailable, hits=hits)
        self.assertEqual((stats["truncated"], stats["detailsNotInspected"]), (0, 0))
        self.assertEqual(set(stats["checkedUrls"]), {h["url"] for h in hits})
        old = {"origin":"baseline","id":"C01","url":URL,"city":"Toulon","price":745,"priceBasis":"CC",
               "garage":"closed","bedrooms":2,"floor":"2e","longTerm":True,"score":66,"status":"candidate"}
        evidence = {"outcome":"active","url":URL,"city":"Toulon","price":745,"price_basis":"CC"}
        run_stats, rows = probe([old], evidence)
        self.assertEqual((run_stats["changed"], rows[0]["status"],rows[0]["score"]),(1,"review",48))

    def test_syndicated_reference_preserves_identity_without_title_matching(self):
        official = "https://citya.example/locations/GES99999999-999"
        first, rows = probe(hits=[{"city":"Toulon","url":official}], result=dict(FULL, url=official))
        self.assertEqual(first["new"], 1)
        syndicated = "https://portail.example/location/1234567890"
        source = dict(FULL, url=syndicated, text="Location par Citya. Référence annonce GES99999999-999.")
        stats, observed = probe(rows, result=lambda url: source if url == syndicated else dict(FULL, url=official),
                                hits=[{"url":syndicated,"city":"Toulon"}])
        self.assertEqual(stats["new"],0)
        self.assertTrue(all(r["id"] == rows[0]["id"] for r in observed))
        self.assertTrue(any(official in r["aliases"] for r in observed))

    def test_syndication_found_after_inspection_is_counted_and_saved_once(self):
        mirror = "https://portail.example/locations/999"
        hits = [{"city":"Toulon", "url": URL}, {"city":"Toulon", "url": mirror}]
        def inspect(url):
            return dict(FULL, url=url, text=FULL["text"] + " Citya. Référence annonce GES99999999-999.")
        stats, rows = probe(hits=hits, result=inspect)
        self.assertEqual((stats["verified"], stats["new"], stats["duplicates"], len(rows)), (1, 1, 1, 1))
        self.assertEqual(set(rows[0]["aliases"]) | {rows[0]["url"]}, {URL, mirror})

    def test_manual_entry_saved_during_network_request_is_counted_as_a_duplicate(self):
        stats = run(SETTINGS, [], lambda zone, cities, log: ([FULL] if zone == "Centre" else [], []),
                    lambda url: FULL.copy(), lambda *event: None, lambda row: False)
        self.assertEqual((stats["verified"], stats["new"], stats["duplicates"]), (1, 0, 1))

    def test_only_freshly_inspected_discoveries_can_skip_network(self):
        already_read = dict(FULL, _inspectedByDiscovery=True)
        calls = []
        def inspect(url):
            calls.append(url)
            return FULL.copy()
        stats, rows = probe(hits=[already_read], result=inspect)
        self.assertEqual((stats["verified"], stats["checkedUrls"], calls), (1, [URL], []))
        self.assertNotIn("_inspectedByDiscovery", rows[0])
        historical = dict(already_read, id="B1", origin="baseline")
        probe([historical], hits=[], result=inspect)
        self.assertEqual(calls, [URL])

    def test_multiple_dns_failures_do_not_imply_an_empty_market(self):
        def dns(host):
            return f"https://{host}/catalogue : Résolution DNS impossible pour {host} ; aucune adresse réseau obtenue pour ce site."
        alerts = [dns("www.ouest.example"), dns("ouest.example"), dns("est.example")]
        stats, rows = probe(hits=[], warnings=alerts)
        self.assertEqual((stats["verified"], stats["status"], rows), (0, "failed", []))
        self.assertIn("DNS a échoué pour 2 domaines", stats["error"])
        self.assertEqual(stats["networkIssue"], "dns")
        self.assertIn("reste inconnu", stats["error"])
        stats, _ = probe(hits=[], warnings=alerts[:2])
        self.assertNotIn("DNS", stats["error"])

        blocked = {"outcome": "blocked", "reason": "HTTP 403 ; accès refusé."}
        stats, _ = probe(result=blocked, warnings=alerts)
        self.assertGreater(stats["blocked"], 0)
        self.assertTrue(any("403" in note for note in stats["warnings"]))
        self.assertIn("2 domaines", stats["error"])
        self.assertNotIn("locale", stats["error"])

        stats, _ = probe(warnings=alerts + ["HTTP 403 sur un autre portail"])
        self.assertEqual((stats["verified"], stats["status"]), (1, "partial"))
        self.assertIsNone(stats.get("error"))

    def test_partial_sources_and_bounds(self):
        stats, _ = probe(warnings=["403 sur un catalogue."])
        self.assertEqual(stats["status"],"partial")
        stats, rows = probe(result=dict(FULL, city="Marseille"))
        self.assertEqual((stats["outside"], stats["new"],rows),(1,0,[]))
        stats, _ = probe(hits=[], warnings=["Aucun catalogue accessible."])
        self.assertEqual(stats["status"],"failed")


if __name__ == "__main__":
    unittest.main()
