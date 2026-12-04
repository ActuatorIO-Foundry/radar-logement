import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from radar.seed import default_settings
from radar.store import Store, encode


class ManualIndexTests(unittest.TestCase):
    def test_existing_rows_are_indexed_and_a_live_save_skips_decoding_the_stock(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "radar.sqlite3")) as legacy, legacy:
                legacy.execute("CREATE TABLE listings(id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
                bulk = [(str(i), encode({"id": str(i), "origin": "live"})) for i in range(900)]
                manual = {"id": "legacy", "origin": "manual", "aliases": ["https://example.fr/logement-a"]}
                incidental = {"id": "note", "origin": "live", "notes": "manual", "url": "https://example.fr/logement-b"}
                legacy.executemany("INSERT INTO listings VALUES (?,?)", [
                    *bulk, ("legacy", json.dumps(manual, indent=2)), ("note", encode(incidental)),
                ])
            store = Store(directory, [], default_settings())
            incoming = {"id": "live-b", "origin": "live", "url": incidental["url"]}
            with patch("radar.store.json.loads", wraps=json.loads) as decoded:
                self.assertTrue(store.save_listing(incoming))
            self.assertLessEqual(decoded.call_count, 4)
            self.assertFalse(store.save_listing({**incoming, "url": "https://www.example.fr/logement-a/?utm_medium=feed"}))

    def test_concurrent_manual_commit_is_visible_to_a_live_save(self):
        with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor() as workers:
            store = Store(directory, [], default_settings())
            url = "https://example.fr/annonces/test"
            started = threading.Event()

            def save():
                started.set()
                return store.save_listing({"id": "live", "origin": "live", "url": url})

            with store.connection() as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("INSERT INTO listings VALUES (?,?)", ("mine", encode({
                    "id": "mine", "origin": "manual", "aliases": [url], "notes": "Visite réservée",
                })))
                future = workers.submit(save)
                self.assertTrue(started.wait(2))
            self.assertFalse(future.result(timeout=3))
            self.assertEqual([(r["id"], r["notes"]) for r in store.listings()], [("mine", "Visite réservée")])
