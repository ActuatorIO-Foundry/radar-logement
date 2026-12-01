import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from radar.followup import DATABASE, NOTE_LIMIT, update_followup, with_followups
from radar.seed import default_settings
from radar.store import Store


class FollowupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.rows = [
            {"id": "fiche-a", "title": "Appartement A", "origin": "live"},
            {"id": "fiche-b", "title": "Appartement B", "origin": "manual"},
        ]
        self.empty = {"stage": "new", "note": "", "visitDate": None}
        self.saved = {"stage": "visit", "note": "Vérifier le box.\n<note personnelle>", "visitDate": "2028-02-29"}
        self.store = Store(self.directory, self.rows, default_settings())
        self.private_db = self.directory / DATABASE

    def read(self, store=None):
        store = store or self.store
        return {row["id"]: row["followup"] for row in with_followups(store, store.listings())}

    def test_initial_read_preserves_source_data_without_creating_private_database(self):
        result = with_followups(self.store, self.rows)
        self.assertFalse(self.private_db.exists())
        self.assertEqual([row["followup"] for row in result], [self.empty, self.empty])
        result[0]["followup"]["note"] = "Brouillon"
        self.assertEqual(result[1]["followup"], self.empty)
        self.assertNotIn("followup", self.rows[0])

    def test_visit_survives_restart_and_source_refresh_but_stays_out_of_public_metrics(self):
        self.assertEqual(update_followup(self.store, "fiche-a", self.saved), self.saved)
        self.store.save_listing({**self.rows[0], "title": "Titre actualisé"})
        reopened = Store(self.directory, [], default_settings())
        self.assertEqual(self.read(reopened), {"fiche-a": self.saved, "fiche-b": self.empty})
        self.assertTrue(all("followup" not in row for row in reopened.listings()))
        self.assertNotIn("<note personnelle>", json.dumps(reopened.metrics(), ensure_ascii=False))
        with reopened.connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='followups'").fetchone())
        if os.name == "posix":
            self.assertEqual(self.private_db.stat().st_mode & 0o077, 0)

    def test_replace_and_clear_remove_the_saved_record(self):
        update_followup(self.store, "fiche-a", self.saved)
        next_stage = {"stage": "applied", "note": "", "visitDate": None}
        update_followup(self.store, "fiche-a", next_stage)
        self.assertEqual(self.read()["fiche-a"], next_stage)
        update_followup(self.store, "fiche-a", self.empty)
        self.assertEqual(self.read()["fiche-a"], self.empty)
        with closing(sqlite3.connect(self.private_db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM followups").fetchone()[0], 0)

    def test_unknown_listing_and_invalid_edits_preserve_existing_followup(self):
        update_followup(self.store, "fiche-a", self.saved)
        with self.assertRaises(KeyError):
            update_followup(self.store, "missing", self.saved)
        invalid = [
            None, {"stage": "saved"}, {**self.saved, "private": True},
            {**self.saved, "stage": "unknown"}, {**self.saved, "note": 1},
            {**self.saved, "note": "a" * (NOTE_LIMIT + 1)}, {**self.saved, "note": "\x00"},
            {**self.saved, "note": "\ud800"}, {**self.saved, "visitDate": "2027-02-29"},
            {**self.saved, "visitDate": "20280101"}, {**self.saved, "visitDate": "2028-01-01T10:00"},
            {**self.saved, "visitDate": 20280101},
        ]
        for item in invalid:
            with self.subTest(payload=repr(item)[:200]), self.assertRaises(ValueError):
                update_followup(self.store, "fiche-a", item)
        self.assertEqual(self.read(), {"fiche-a": self.saved, "fiche-b": self.empty})

    def test_simultaneous_first_saves_keep_both_records_and_unicode_limit(self):
        other = {"stage": "saved", "note": "🏠" * NOTE_LIMIT, "visitDate": None}
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(update_followup, self.store, "fiche-a", self.saved)
            second = workers.submit(update_followup, self.store, "fiche-b", other)
            self.assertEqual(first.result(), self.saved)
            self.assertEqual(second.result(), other)
        self.assertEqual(self.read(), {"fiche-a": self.saved, "fiche-b": other})
