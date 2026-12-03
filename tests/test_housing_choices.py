import json
import tempfile
import unittest
from unittest.mock import patch

from radar.discover import discover
from radar.manual import add_manual
from radar.pipeline import assess_listing, fresh_facts, run
from radar.preferences import facts_from_text, validate
from radar.public_http import Reply
from radar.seed import default_settings
from radar.sources import catalogues
from radar.store import Store


class HousingChoicesTests(unittest.TestCase):
    def test_dwelling_and_main_rooms_are_separate_from_bedrooms(self):
        settings = {'budgetTarget': 700, 'budgetMax': 850, 'criteria': {
            'minBedrooms': 0, 'groundFloor': 'allow', 'longTerm': False,
            'propertyType': 'apartment', 'minRooms': 2, 'maxRooms': 3}}
        row = dict(price=680, priceBasis='CC', title='Appartement T3 dans une maison de village')
        self.assertEqual(assess_listing(row, settings)['status'], 'candidate')
        self.assertEqual(assess_listing(dict(row, title='Maison T3'), settings)['status'], 'excluded')
        self.assertEqual(assess_listing(dict(row, title='Appartement F4'), settings)['status'], 'excluded')
        for title in ('Logement avec 2 chambres', 'Studio photo', 'Appartement T2/3', 'Maison de santé',
                      'Appartement T2 transformable en T3', 'Appartement de 2 à 3 pièces'):
            with self.subTest(title=title):
                self.assertEqual(assess_listing(dict(row, title=title), settings)['status'], 'review')
        self.assertNotIn('propertyType', fresh_facts({'title': 'Logement à louer',
                                                      'text': 'Proche de la maison de santé. Jardin communal.'}))
        self.assertNotIn('bedrooms', fresh_facts(row))
        for criteria in ({'minRooms': 0}, {'maxRooms': True}, {'minRooms': 4, 'maxRooms': 2}, {'propertyType': 'castle'}):
            with self.subTest(criteria=criteria), self.assertRaises(ValueError):
                validate(criteria)

    def test_amenities_require_direct_evidence_and_never_exclude(self):
        self.assertEqual(facts_from_text('Jardin privatif. Sans local à vélos.')['amenities'],
                         {'privateGarden': True, 'bikeStorage': False})
        for text in ('Vue sur le jardin privatif du voisin.', 'Jardin collectif.', 'Proche du local à vélos de la gare.',
                     'Local à vélos en option.', 'Jardin privatif ?'):
            self.assertEqual(facts_from_text(text)['amenities'], {})
        profile = default_settings()
        profile['criteria'].update(amenities=['privateGarden', 'bikeStorage'])
        observed = dict(price=720, priceBasis='CC', longTerm=True, amenities={'bikeStorage': False})
        assessment = assess_listing(observed, profile)
        self.assertEqual(assessment['status'], 'candidate')
        self.assertEqual((assessment['match']['preferenceHits'], assessment['match']['preferenceKnown']), (0, 1))

    def test_manual_profile_and_reclassification(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder, [], default_settings())
            form = dict(url='https://logement.example/test', title='Location de particulier', city='Rennes',
                        propertyType='house', rooms=4, bedrooms=2, price=800, priceBasis='CC', lease='longTerm',
                        amenities={'privateGarden': True, 'bikeStorage': False})
            saved, created = add_manual(store, form)
            self.assertTrue(created)
            self.assertEqual((saved['rooms'], saved['bedrooms'], saved['propertyType']), (4, 2, 'house'))
            self.assertEqual(saved['amenities'], form['amenities'])
            store.update_settings({'criteria': {'maxRooms': 3}})
            self.assertEqual(store.listings()[0]['status'], 'excluded')
            store.update_settings({'criteria': {'maxRooms': 4, 'propertyType': 'house'}})
            self.assertEqual(store.listings()[0]['status'], 'candidate')
            for value in (0, 1.5, 101):
                with self.assertRaises(ValueError):
                    add_manual(store, {**form, 'rooms': value})
            with self.assertRaises(ValueError):
                add_manual(store, {**form, 'amenities': {'bikeStorage': 'unknown'}})

    def test_house_search_fetches_house_catalogues_and_persists_structured_fields(self):
        profile = default_settings()
        profile.update(communes=['Rennes'], zones={'Recherche': ['Rennes']})
        profile['criteria'].update(propertyType='house', minRooms=4)
        urls = catalogues('Recherche', ['Rennes'], property_type='house')
        orpi_catalogue = 'https://www.orpi.com/location-immobiliere-rennes/louer-maison/'
        self.assertTrue({
            orpi_catalogue, 'https://www.century21.fr/annonces/location-maison/v-rennes/',
            'https://www.lesiteimmo.com/louer/maison/rennes-35000',
        }.issubset(urls))
        self.assertTrue(all('maison' in url for url in urls))
        self.assertFalse(any('maison' in url for url in catalogues('Recherche', ['Rennes'], property_type='apartment')))
        ad = 'https://www.orpi.com/annonce-location-maison-rennes-test-fictif/'
        schema = {'@type': 'House', 'numberOfRooms': 4, 'numberOfBedrooms': 2,
                  'address': {'addressLocality': 'Rennes'}}
        page = ('<html><h1>Habitation à louer à Rennes</h1><p>Résidence principale. Loyer 680 € charges comprises.</p>'
                '<script type="application/ld+json">' + json.dumps(schema) + '</script></html>')
        def fake_read(url):
            self.assertIn(url, (*urls, ad))
            html = '<h1>Maisons à louer à Rennes</h1>'
            if url == orpi_catalogue:
                html += f'<a href="{ad}">Maison, Rennes</a>'
            if url == ad:
                html = page
            return Reply(url, 200, {'Content-Type': 'text/html'}, html)
        stored = []
        with patch('radar.discover.read_page', side_effect=fake_read):
            stats = run(profile, [], discover, None, lambda *_: None, stored.append)
        self.assertEqual(stats['verified'], 1, stats)
        self.assertEqual((stored[0]['propertyType'], stored[0]['rooms'], stored[0]['bedrooms']), ('house', 4, 2))
        self.assertEqual(stored[0]['status'], 'candidate')
