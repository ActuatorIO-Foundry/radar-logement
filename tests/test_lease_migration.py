import json
import tempfile
import unittest

from radar.seed import default_settings
from radar.store import Store, encode


class LeaseMigrationTests(unittest.TestCase):
    def test_existing_profile_and_listings_migrate_together_and_legacy_updates_work(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory, [], default_settings())
            settings = store.update_settings({'geoAreas': [{'code': '83069', 'radiusKm': 5}]})
            run = store.create_run()
            store.update_run(run["id"], lambda row: row.update(status="completed"))
            history = store.get_run(run['id'])
            for key in ('leasePeriod', 'moveInBy'):
                settings['criteria'].pop(key, None)
            settings['criteria']['longTerm'] = True
            row = dict(id='old', origin='live', verification='active', title='Appartement loué à la semaine',
                       listedPrice=710, priceBasis='CC', city='Hyères', status='candidate', notesMode='automated')
            with store.connection() as db:
                db.execute("UPDATE meta SET payload=? WHERE key='settings'", (encode(settings),))
                db.execute('INSERT INTO listings VALUES (?,?)', (row['id'], json.dumps(row)))

            updated = Store(directory, [], default_settings())
            self.assertEqual(updated.settings()['criteria']['leasePeriod'], 'annual')
            self.assertEqual(updated.settings()['geoAreas'], settings['geoAreas'])
            listing, = updated.listings()
            self.assertEqual((listing['leasePeriod'], listing['status']), ('seasonal', 'excluded'))
            self.assertEqual(updated.get_run(run['id']), history)
            self.assertEqual(updated.update_settings({'criteria': {'longTerm': False}})['criteria']['leasePeriod'], 'any')
            self.assertEqual(updated.listings()[0]['status'], 'candidate')
            explicit = updated.update_settings({'criteria': {'leasePeriod': 'temporary', 'longTerm': True}})
            self.assertEqual(explicit['criteria']['leasePeriod'], 'temporary')
            self.assertEqual(updated.listings()[0]['status'], 'excluded')
