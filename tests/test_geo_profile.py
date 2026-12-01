"""Location selectors must change the actual search scope, including on an existing installation."""
import json
import tempfile
import unittest

from radar import discover, localities
from radar.pipeline import run
from radar.seed import default_settings
from radar.sources import CUSTOM_ZONE, catalogues, city_match, fold
from radar.store import CATALOGUE_TOWNS_PER_ZONE, Store


class GeographicProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Store(temporary.name, [], default_settings())

    def test_radius_overlap_and_refilter_without_new_collection(self):
        first = self.store.update_settings({'geoAreas': [{'code': '83090', 'radiusKm': 0}]})
        self.assertEqual(first['communes'], ['Ollioules'])
        self.store.save_listing(dict(id='live-a', city='Toulon', origin='live', verification='active',
                                     bedrooms=2, floor=1, longTerm=True, listedPrice=700, priceBasis='CC'))
        self.assertEqual(self.store.listings()[0]['status'], 'excluded')
        selected = [{'code': '83090', 'radiusKm': 10}, {'code': '83123', 'radiusKm': 5},
                    {'code': '83090', 'radiusKm': 0}]
        saved = self.store.update_settings({'geoAreas': selected})
        self.assertEqual(len(saved['geoAreas']), 2)
        self.assertEqual(len(saved['communes']), len(set(saved['communes'])))
        self.assertEqual(self.store.listings()[0]['status'], 'candidate')
        reopened = Store(self.store.directory, [], default_settings())
        self.assertEqual(reopened.settings()['geoAreas'], saved['geoAreas'])
        visited = []
        def collect(_zone, cities, _notify):
            visited.extend(cities)
            return [], []
        snapshot = reopened.create_run()['settings']
        run(snapshot, [], collect, lambda _: None, lambda *_: None, lambda _: None)
        self.assertIn('Sanary-sur-Mer', visited)
        self.assertIn('Toulon', visited)
        self.assertNotIn('Lille', visited)

    def test_large_radius_keeps_whole_scope_and_rotates_catalogues_after_restart(self):
        configured = self.store.update_settings({'geoAreas': [{'code': '75056', 'radiusKm': 50}]})
        self.assertEqual(len(configured['communes']), len(localities.within('75056', 50)))
        self.assertGreater(len(configured['communes']), 250)
        first = self.store.create_run()
        self.assertIn('Catalogues programmés', first['events'][0]['detail'])
        self.assertEqual(len(first['settings']['zones'][CUSTOM_ZONE]), CATALOGUE_TOWNS_PER_ZONE)
        self.store.recover()
        reopened = Store(self.store.directory, [], default_settings())
        # An older dashboard can echo the effective list without flattening the radius.
        reopened.update_settings({'communes': configured['communes'], 'budgetMax': 900})
        second = reopened.create_run()
        self.assertFalse(set(first['settings']['zones'][CUSTOM_ZONE]) & set(second['settings']['zones'][CUSTOM_ZONE]))
        self.assertEqual(reopened.settings()['geoAreas'][0]['radiusKm'], 50)
        self.assertEqual(reopened.settings()['communes'], configured['communes'])

    def test_legacy_unresolved_names_and_districts_survive_then_can_be_disambiguated(self):
        settings = self.store.update_settings({'communes': ['La Garde', 'Lyon 3e', 'Lieu Test']})
        self.assertEqual(settings['communes'], ['La Garde', 'Lyon 3', 'Lieu Test'])
        self.assertEqual(settings['geoAreas'][0], {'name': 'La Garde', 'radiusKm': 0})
        self.assertEqual(settings['geoAreas'][1]['code'], '69383')
        self.assertNotIn('code', settings['geoAreas'][2])
        settings = self.store.update_settings({'geoAreas': [*settings['geoAreas'], {'code': '83062', 'radiusKm': 0}]})
        self.assertNotIn('La Garde', settings['communes'])
        self.assertIn('La Garde (INSEE 83062)', settings['communes'])
        self.assertEqual(len(settings['geoAreas']), 3)
        settings = self.store.update_settings({'communes': ['La Garde (INSEE 83062)']})
        self.assertEqual(settings['geoAreas'][0]['code'], '83062')
        self.assertEqual(self.store.update_settings({'geoAreas': []})['communes'], [])
        with self.assertRaises(ValueError):
            self.store.create_run()

    def test_same_name_in_another_department_needs_unambiguous_ad_evidence(self):
        chosen = ['La Garde (INSEE 83062)']
        names = {fold(city): city for city in chosen}
        self.assertIsNone(city_match('La Garde', names))
        self.assertFalse(city_match('La Garde (INSEE 38177)', names))
        self.assertTrue(city_match(chosen[0], names))
        for postcode, expect in [('83130', chosen[0]), ('38520', 'La Garde (INSEE 38177)'), ('', 'La Garde')]:
            with self.subTest(postcode=postcode):
                detail = 'https://www.agencejoly.com/location/la-garde/appartement/123-location'
                ad = {'@type': 'Apartment', 'address': {'addressLocality': 'La Garde', 'postalCode': postcode}}
                html = '<h1>Location appartement La Garde</h1><p>Loyer 650 € charges comprises.</p>'
                html += '<script type="application/ld+json">' + json.dumps(ad) + '</script>'
                self.assertEqual(discover.parse_listing(detail, html, communes=chosen)['city'], expect)
        self.assertEqual(discover.find_city('Appartement La Garde (83130)', chosen), chosen[0])
        self.assertTrue(any('dufour.immo' in url for url in catalogues('', chosen)))
        self.assertFalse(any('dufour.immo' in url for url in catalogues('', ['La Garde (INSEE 38177)'])))
        self.assertTrue(catalogues('', ['Château-Chinon (Ville)']))

    def test_invalid_area_is_atomic(self):
        saved = self.store.update_settings({'geoAreas': [{'code': '83090', 'radiusKm': 10}]})
        for bad in ({'code': '99999', 'radiusKm': 5}, {'code': '83090', 'radiusKm': True},
                    {'code': '83090', 'radiusKm': -1}, {'code': '83090', 'radiusKm': 51},
                    {'name': 'La Garde', 'radiusKm': 2}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.store.update_settings({'geoAreas': [bad], 'budgetMax': 1000})
            self.assertEqual(self.store.settings(), saved)
