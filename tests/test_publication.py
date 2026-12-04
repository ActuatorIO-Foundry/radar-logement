import unittest


class PublicationTest(unittest.TestCase):
    def test_failed_publication_rolls_back_results_history_and_status(self):
        from radar.seed import default_settings
        from radar.store import Store
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            store = Store(directory, [], default_settings())
            store.update_settings({"communes": ["Lille"]})
            run = store.create_run()
            good = {"id": "test-flat", "origin": "live", "verification": "active", "city": "Lille"}
            # Inject a failure after the first real row has been materialized.
            with self.assertRaises(KeyError):
                store.finish_run(run['id'], {"new": 2, "duplicates": 0}, "completed", [(good, "new"), ({}, "new")])
            self.assertEqual(store.listings(), [])
            with store.connection() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM listing_history").fetchone()[0], 0)
            self.assertEqual(store.resumable_run()['id'], run['id'])
            store.finish_run(run['id'], {"new": 1, "duplicates": 0}, "completed", [(good, "new")])
            self.assertEqual(store.listing("test-flat")["city"], "Lille")
            self.assertIsNone(store.resumable_run())
