"""Location selectors must change the actual search scope, including on an existing installation."""
import json
import tempfile
import unittest

from radar import discover, localities
from radar.pipeline import run
from radar.seed import default_settings
from radar.sources import CUSTOM_ZONE, catalogues, city_match, fold
from radar.store import Store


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
        self.assertEqual(set(first['settings']['zones'][CUSTOM_ZONE]), set(configured['communes']))
        self.store.update_run(first["id"], lambda row: row.update(status="completed"))
        reopened = Store(self.store.directory, [], default_settings())
        # An older dashboard can echo the effective list without flattening the radius.
        reopened.update_settings({'communes': configured['communes'], 'budgetMax': 900})
        second = reopened.create_run()
        self.assertEqual(set(second['settings']['zones'][CUSTOM_ZONE]), set(configured['communes']))
        self.assertNotEqual(first['settings']['zones'][CUSTOM_ZONE][0], second['settings']['zones'][CUSTOM_ZONE][0])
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

    def test_radius_exclusions_refilter_stock_and_survive_old_clients(self):
        centers = [{'code': '83090', 'radiusKm': 10}, {'code': '83016', 'radiusKm': 15}]
        configured = self.store.update_settings({'geoAreas': centers})
        self.assertIn('Sanary-sur-Mer', configured['communes'])
        self.store.save_listing(dict(id='sanary', origin='live', verification='active', city='Sanary-sur-Mer',
                                     floor=2, longTerm=True, priceBasis='CC', listedPrice=610))
        revised = self.store.update_settings({'excludedCommuneCodes': ['83123', '83123', '83090', '75056']})
        self.assertEqual(revised['excludedCommuneCodes'], ['83123'])
        self.assertNotIn('Sanary-sur-Mer', revised['communes'])
        self.assertIn('Ollioules', revised['communes'])
        self.assertEqual(self.store.listings()[0]['status'], 'excluded')
        reopened = Store(self.store.directory, [], default_settings())
        self.assertEqual(reopened.update_settings({'geoAreas': centers}), revised)
        planned = reopened.create_run()['settings']
        self.assertNotIn('Sanary-sur-Mer', {city for towns in planned['zones'].values() for city in towns})
        reopened.update_settings({'geoAreas': centers + [{'code': '83123'}]})
        self.assertEqual(reopened.settings()['excludedCommuneCodes'], [])
        self.assertEqual(reopened.listings()[0]['status'], 'candidate')
        for bad in ('83123', [123], ['bogus']):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reopened.update_settings({'excludedCommuneCodes': bad, 'budgetMax': 999})
            self.assertEqual(reopened.settings()['budgetMax'], revised['budgetMax'])

    def test_sector_members_are_identified_and_bulk_add_preserves_existing_radius(self):
        from server import commune_results
        packs = commune_results('/api/communes/sectors', '')['sectors']
        for pack in packs:
            codes = [p['code'] for p in pack['communes']]
            self.assertEqual(len(set(codes)), len(codes))
            self.assertTrue(all(p['department'] == '83' for p in pack['communes']))
        hyeres = next(pack for pack in packs if pack['name'] == 'Hyères et son littoral')
        rows = [{'code': '83090', 'radiusKm': 5}, {'code': '83069', 'radiusKm': 15}]
        saved = self.store.update_settings({'geoAreas': rows + [{'code': p['code']} for p in hyeres['communes']]})
        self.assertEqual(len(saved['geoAreas']), 1 + len(hyeres['communes']))
        self.assertEqual(next(p['radiusKm'] for p in saved['geoAreas'] if p['code'] == '83069'), 15)
        with self.assertRaises(ValueError):
            commune_results('/api/communes/sectors', 'invalid=1')
