"""Verify an entire municipal selection through the service with local, deterministic pages."""
from contextlib import closing
from functools import partial
import http.client
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from radar import localities
from radar.coverage import TownCoverage
from radar.discover import discover, inspect_listing
from radar.pipeline import run
from radar.public_http import AccessError, Reply
from radar.seed import default_settings
from radar.sources import town_catalogues, var_town_catalogues
from radar.store import Store
from server import Handler, Radar, RadarHTTPServer


class TownCoverageTest(unittest.TestCase):
    def test_explicit_zeros_across_all_sources_complete_the_check(self):
        profile = {'communes': ['Rennes'], 'zones': {'Autres': ['Rennes']}, 'criteria': {'propertyType': 'apartment'}}
        def empty(url):
            return Reply(url, 200, {}, '<main>Aucun résultat pour cette recherche</main>')
        with patch('radar.discover.read_page', side_effect=empty):
            stats = run(profile, [], discover, inspect_listing, lambda *args: None, lambda row: None)
        self.assertEqual((stats['status'], stats['verified']), ('completed', 0))
        self.assertIn('zéro résultat local', stats['summary'])
        self.assertEqual(stats['coverage'][0]['status'], 'read')

    def test_only_the_postcode_specific_catalogue_counts_for_homonymous_towns(self):
        var = 'La Garde (INSEE 83062)'
        alpes = 'La Garde (INSEE 04092)'
        coverage = TownCoverage([var, alpes], 'apartment')
        ambiguous = 'https://www.orpi.com/location-immobiliere-la-garde/louer-appartement/'
        regional = 'https://www.dufour.immo/nos-biens-location'
        postal = 'https://www.lesiteimmo.com/louer/appartement/la-garde-83130'
        for url in (ambiguous, regional, postal):
            coverage.record(url, {'state': 'planned'})
            coverage.record(url, {'state': 'attempted'})
            coverage.record(url, {'state': 'empty', 'pagesRead': 1})
        rows = {r['city']: r for r in coverage.snapshot()}
        self.assertEqual((rows[var]['status'], rows[var]['cataloguesRead']), ('read', 1))
        self.assertEqual((rows[alpes]['status'], rows[alpes]['cataloguesAttempted']), ('unattempted', 0))

    def test_all_65_towns_are_attempted_and_individual_evidence_survives_restart(self):
        agency = 'https://www.agencejoly.com/location/1'
        listing = 'https://www.agencejoly.com/location/ollioules/appartement/999999-test-fictif'
        offer = ('<html><title>Location appartement à Ollioules</title><h1>Appartement T3 à Ollioules</h1>'
                 '<main>Location à l’année. Deux chambres, 2e étage. Loyer 735 € charges comprises.</main></html>')
        with tempfile.TemporaryDirectory() as work:
            store = Store(work, [], default_settings())
            priority = ['83090', '83047', '83069', '83053']  # Ollioules, La Crau, Hyères, Évenos.
            others = [p['code'] for p in localities.search('83', limit=75) if p['department'] == '83']
            codes = list(dict.fromkeys(priority + others))[:65]
            profile = store.update_settings({'geoAreas': [{'code': code} for code in codes],
                                             'criteria': {'propertyType': 'apartment'}})
            towns = profile['communes']
            self.assertEqual(len(towns), 65)
            routes = {
                city: set(town_catalogues(city, property_type='apartment')) |
                      set(var_town_catalogues(city, property_type='apartment'))
                for city in towns
            }
            retired = routes['La Crau'] | routes['Ollioules']
            requested = set()
            request_lock = threading.Lock()

            def read_fixture(url):
                with request_lock:
                    requested.add(url)
                if url in retired:
                    raise AccessError('HTTP 410.', 'unavailable', status=410, url=url)
                if url == agency:
                    body = f'<h1>Locations de notre agence</h1><a href="{listing}">T3 à Ollioules</a>'
                elif url == listing:
                    body = offer
                else:
                    body = '<h1>Locations</h1><main>Aucun bien disponible actuellement.</main>'
                return Reply(url, 200, {'Content-Type': 'text/html'}, body)

            app = Radar(store, '', True, run, discover, inspect_listing)
            with RadarHTTPServer(('127.0.0.1', 0), partial(Handler, app=app)) as server:
                thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
                thread.start()

                def request(method, path, body=None):
                    with closing(http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as client:
                        client.request(method, path, body=body, headers={'Content-Type': 'application/json'})
                        response = client.getresponse()
                        return response.status, json.load(response)

                try:
                    with patch('radar.discover.read_page', side_effect=read_fixture):
                        status, receipt = request('POST', '/api/runs', '{}')
                        self.assertEqual(status, 202)
                        deadline = time.monotonic() + 30
                        while True:
                            status, completed = request('GET', '/api/runs/' + receipt['id'])
                            self.assertEqual(status, 200)
                            if completed['finishedAt']:
                                break
                            self.assertLess(time.monotonic(), deadline, completed['stages'])
                            time.sleep(.025)
                        status, snapshot = request('GET', '/api/state')
                        self.assertEqual(status, 200)
                finally:
                    server.shutdown()
                    thread.join()

            self.assertIn(completed['status'], ('completed', 'partial'), completed.get('error'))
            for town in towns:
                self.assertTrue(requested & routes[town], f'Aucun catalogue propre à {town} consulté')
            stats = completed['stats']
            coverage = {item['city']: item for item in stats['coverage']}
            self.assertEqual(len(stats['coverage']), 65)
            self.assertEqual(set(coverage), set(towns))
            for town, entry in coverage.items():
                self.assertGreater(entry['cataloguesAttempted'], 0, town)
                self.assertLessEqual(entry['cataloguesAttempted'], entry['cataloguesPlanned'], town)
                if town in ('Ollioules', 'La Crau'):
                    # The multi-city catalogue was read. Neither town's own pages were.
                    self.assertEqual(entry['cataloguesRead'], 0, town)
                else:
                    self.assertEqual(entry['status'], 'read', town)
                    self.assertGreater(entry['cataloguesRead'], 0, town)
            self.assertEqual(coverage['La Crau']['status'], 'failed')
            self.assertEqual(coverage['Ollioules']['status'], 'verified')
            self.assertEqual(coverage['Ollioules']['verified'], 1)
            self.assertEqual(sum(r['verified'] for r in coverage.values()), stats['verified'])
            self.assertEqual([r['city'] for r in snapshot['listings']], ['Ollioules'])
            reopened = Store(work, [], default_settings())
            self.assertEqual(reopened.get_run(receipt['id'])['stats']['coverage'], stats['coverage'])
