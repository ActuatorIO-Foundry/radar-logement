"""Reprise de la pagination, des fiches et des erreurs avec le vrai pipeline."""
import json
import sqlite3
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from radar import discover, pipeline, public_http
from radar.task_queue import CollectionQueue


class Interrupted(BaseException):
    pass


class PersistentCollectionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "radar.sqlite3"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, status TEXT)")
            db.executemany("INSERT INTO runs(id) VALUES (?)", [("r1",), ("r2",)])
        self.root = "https://www.orpi.com/location-immobiliere-rennes/louer-appartement/"
        self.next = self.root + "?page=2"
        self.detail = "https://www.orpi.com/annonce-location-appartement-rennes-1/"
        self.calls = Counter()

    def collect(self, rid, stop=None):
        queue = CollectionQueue(self.path, rid)
        saved = []
        def read(url):
            self.calls[url] += 1
            if url == stop:
                raise Interrupted()
            body = {self.root: f'<a href="{self.detail}">T2 Rennes</a><a href="{self.next}" rel="next">Suite</a>',
                    self.next: '<main>Aucun résultat pour cette recherche</main>',
                    self.detail: '<h1>Appartement T2 à Rennes</h1><main>Location à l’année. Deux chambres. Loyer 690 € charges comprises.</main>'}
            return public_http.Reply(url, 200, {}, body[url])
        settings = {"communes": ["Rennes"], "zones": {"Nord": ["Rennes"]}, "_taskQueue": queue}
        with patch.object(discover, "catalogues", return_value=(self.root,)), patch.object(discover, "read_page", side_effect=read):
            stats = pipeline.run(settings, [], discover.discover, discover.inspect_listing, lambda *_: None, saved.append)
        return stats, saved

    def test_interrupted_pagination_restarts_from_pending_page(self):
        with self.assertRaises(Interrupted):
            self.collect("r1", stop=self.next)
        progress = CollectionQueue(self.path, "r1").progress()
        self.assertEqual(sum(row["remaining"] for row in progress), 2)
        stats, saved = self.collect("r1")
        self.assertEqual(self.calls, {self.root: 1, self.next: 2, self.detail: 1})
        self.assertEqual([row["url"] for row in saved], [self.detail])
        self.assertEqual(sum(row["planned"] for row in stats["taskProgress"]), 3)
        self.assertTrue(all(row["remaining"] == 0 for row in stats["taskProgress"]))
        self.collect("r2")
        self.assertEqual(self.calls[self.root], 2)

    def test_interrupted_detail_reuses_both_catalogue_pages(self):
        with self.assertRaises(Interrupted):
            self.collect("r1", stop=self.detail)
        self.collect("r1")
        self.assertEqual(self.calls, {self.root: 1, self.next: 1, self.detail: 2})

    def test_explicit_empty_on_one_page_does_not_hide_unrecognised_sibling(self):
        queue = CollectionQueue(self.path, "r1")
        queue.plan("catalogue", [(self.root, "Rennes")])
        pages = {self.root: f'<main>Aucune annonce disponible</main><a rel="next" href="{self.next}">Suite</a>',
                 self.next: '<main>Chargement des offres</main>'}
        with patch.object(discover, "read_page", side_effect=lambda url: public_http.Reply(url, 200, {}, pages[url])):
            _, report, _ = discover.scan_catalogue(self.root, ["Rennes"], {"rennes": "Rennes"}, set(), set(),
                                                  lambda *_: None, owner="Rennes", task_queue=queue)
        self.assertEqual(report["state"], "no_links")
        row, = queue.progress()
        self.assertEqual((row["empty"], row["unknown"], row["read"]), (1, 1, 2))

    def test_refused_catalogue_is_consultable_and_never_reported_empty(self):
        queue = CollectionQueue(self.path, "r1")
        settings = {"communes": ["Rennes"], "zones": {}, "_taskQueue": queue}
        with patch.object(discover, "catalogues", return_value=(self.root,)), \
                patch.object(discover, "read_page", side_effect=public_http.AccessError("Accès manuel", "blocked")):
            stats = pipeline.run(settings, [], discover.discover, discover.inspect_listing, lambda *_: None, self.fail)
        self.assertNotEqual(stats["status"], "completed")
        row, = stats["taskProgress"]
        self.assertEqual((row["attempted"], row["read"], row["empty"], row["restricted"]), (1, 0, 0, 1))
        self.assertEqual(stats["catalogueLeads"], [{"site": "Orpi", "url": self.root, "reason": "Accès manuel"}])

    def test_repeated_policy_refusals_include_details_and_keep_a_compact_journal(self):
        queue = CollectionQueue(self.path, "r1")
        settings = {"communes": ["Rennes"], "zones": {}, "_taskQueue": queue}
        known = [dict(id=str(n), origin="baseline", city="Rennes",
                      url=f"https://www.orpi.com/annonce-location-appartement-rennes-{n}/") for n in range(50)]
        with patch.object(discover, "catalogues", return_value=(self.root,)), \
                patch.object(public_http, "_request", side_effect=AssertionError("Un site manuel a été contacté.")):
            stats = pipeline.run(settings, known, discover.discover, discover.inspect_listing, lambda *_: None, self.fail)
        self.assertEqual((stats["blockedCatalogues"], stats["blockedDetails"], stats["blocked"]), (1, 50, 51))
        self.assertEqual(len(stats["warnings"]), 1)
        self.assertEqual(stats["siteErrors"], [])
        self.assertEqual(len(stats["detailLeads"]), 50)
        self.assertEqual(sum(row["restricted"] for row in stats["taskProgress"]), stats["blocked"])

    def test_cache_retains_evidence_fields_without_description(self):
        _, [listing] = self.collect("r1")
        with closing(sqlite3.connect(self.path)) as db:
            cache = json.loads(db.execute("SELECT result FROM collection_tasks WHERE kind='detail'").fetchone()[0])
        self.assertNotIn("text", cache)
        self.assertNotIn("leaseText", cache)
        self.assertEqual(cache["_parsedFacts"]["listedPrice"], 690)
        self.assertEqual(listing["checkedAt"], cache["_readAt"])

    def test_publisher_pause_survives_run_and_process_restart(self):
        from email.message import Message
        from unittest.mock import Mock
        host = "beausset-immo.com"
        client = Mock()
        headers = Message()
        headers['Retry-After'] = "25"
        client.getresponse.side_effect = [Mock(status=429, headers=headers), Mock(status=404, headers=Message())]
        for rid, clock, pause in [("r1", 100, []), ("r2", 105, [20])]:
            queue = CollectionQueue(self.path, rid)
            with public_http.persist_pacing(queue), patch.dict(public_http._NEXT, clear=True), \
                    patch.object(public_http.time, "time", return_value=clock), \
                    patch.object(public_http.time, "sleep") as sleep, patch.object(public_http, "_connection", return_value=client):
                public_http._request("https://" + host + "/location/", 100)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], pause)

    def test_terminal_commit_purges_normalized_page_cache(self):
        stats, _ = self.collect("r1")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE runs SET status='completed' WHERE id='r1'")
        self.assertEqual(CollectionQueue(self.path, "r1").progress(), [])
        self.assertEqual(sum(row["planned"] for row in stats["taskProgress"]), 3)

    def test_reset_deletes_cached_public_data_with_run(self):
        self.collect("r1")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM runs WHERE id='r1'")
        self.assertEqual(CollectionQueue(self.path,"r1").progress(), [])
