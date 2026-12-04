"""One real search over synthetic publisher pages, with no external network."""
from collections import Counter
from contextlib import closing
from functools import partial
import http.client
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from radar import localities, public_http
from radar.discover import discover, inspect_listing
from radar.pipeline import run
from radar.seed import default_settings
from radar.source_access import AccessPolicy
from radar.sources import catalogues
from radar.store import Store
from server import Handler, Radar, RadarHTTPServer


def request_json(port, method, path, body=None):
    with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=10)) as client:
        client.request(method, path, body, {'Content-Type': 'application/json'})
        response = client.getresponse()
        return response.status, json.load(response)


class FullSearchTest(unittest.TestCase):
    def test_reads_all_discovered_pages_and_allowed_flats(self):
        with tempfile.TemporaryDirectory() as work:
            store = Store(work, [], default_settings())
            selected = ['83137', '83090', '83047']  # Toulon, Ollioules and La Crau (two different batches).
            selected.extend(p['code'] for p in localities.search('83', limit=75) if p['department'] == '83')
            codes = list(dict.fromkeys(selected))[:36]
            profile = store.update_settings({'geoAreas': [{'code': code} for code in codes],
                                             'criteria': {'propertyType': 'apartment'}})
            towns = profile['communes']
            self.assertEqual(len(towns), 36)
            planned = {url for zone, cities in profile['zones'].items()
                       for url in catalogues(zone, cities, property_type='apartment')}
            root = 'https://www.orpi.com'
            toulon = root + '/location-immobiliere-toulon/louer-appartement/'
            ollioules = root + '/location-immobiliere-ollioules/louer-appartement/'
            la_crau = root + '/location-immobiliere-la-crau/louer-appartement/'
            self.assertTrue({toulon, ollioules, la_crau} <= planned)

            # A dense catalogue (former limit 27), a cycle, overlapping pages,
            # a forbidden individual URL and a second catalogue whose next page fails.
            flats = [root + f'/annonce-location-appartement-toulon-test-{i}/' for i in range(840)]
            local_flat = root + '/annonce-location-appartement-ollioules-test/'
            forbidden = root + '/annonce-location-appartement-toulon-test-interdit/'
            locations = dict.fromkeys(flats, 'Toulon')
            locations[local_flat] = 'Ollioules'
            toulon_pages = [toulon] + [toulon + f'?page={i}' for i in (2, 3, 4)]
            bodies = {}
            for page_index, url in enumerate(toulon_pages):
                start = page_index * 210
                listings = [*flats[start:start + 210], flats[0], forbidden]
                cards = ''.join(f'<a href="{listing}">T3 à Toulon</a>' for listing in listings)
                following = toulon_pages[(page_index + 1) % len(toulon_pages)]
                bodies[url] = f'<h1>Locations à Toulon</h1>{cards}<a rel="next" href="{following}">Suivant</a>'
            broken = ollioules + '?page=2'
            bodies[ollioules] = (f'<h1>Locations à Ollioules</h1><a href="{local_flat}">T3 à Ollioules</a>'
                                 f'<a rel="next" href="{broken}">Suivant</a>')
            bodies[la_crau] = f'<h1>Locations à La Crau</h1><a href="{flats[0]}">Également à Toulon</a>'
            calls, lock = Counter(), threading.Lock()

            def transport(url, limit, delay=0.35):
                with lock:
                    calls[url] += 1
                status, content_type = 200, 'text/html'
                if urlsplit(url).path == '/robots.txt':
                    content_type = 'text/plain'
                    body = 'User-agent: *\nDisallow: ' + urlsplit(forbidden).path + '\n'
                elif url == broken:
                    status, body = 503, ''
                elif url in bodies:
                    body = bodies[url]
                elif url in locations:
                    body = (f'<h1>Appartement T3 à {locations[url]}</h1>'
                            '<main>Location à l’année. Deux chambres. 2e étage. Loyer 735 € charges comprises.</main>')
                elif url in planned:
                    body = '<h1>Locations</h1><main>Aucun résultat pour cette recherche</main>'
                else:
                    self.fail(f'Unexpected HTTP request to {url}')
                return public_http.Reply(url, status, {'Content-Type': content_type}, body)

            app = Radar(store, '', True, run, discover, inspect_listing)
            with RadarHTTPServer(('127.0.0.1', 0), partial(Handler, app=app)) as server:
                thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
                thread.start()
                try:
                    # These local pages are owned by the test. Exercise pagination and robots
                    # independently of the current production terms for the imitated domains.
                    fixture_policy = AccessPolicy("public_facts", None, "Fixture locale")
                    with patch.dict(public_http._CACHE, clear=True), patch.object(public_http, '_request', new=transport), \
                            patch.object(public_http, 'access_for', return_value=fixture_policy):
                        status, receipt = request_json(server.server_port, 'POST', '/api/runs', '{}')
                        self.assertEqual(status, 202)
                        # The durable queue writes every outcome to disk. Detect a stalled
                        # search without imposing the same disk speed on every runner.
                        previous_requests = 0
                        last_progress = time.monotonic()
                        while not store.get_run(receipt['id'])['finishedAt']:
                            with lock:
                                distinct_requests = len(calls)
                            if distinct_requests > previous_requests:
                                previous_requests = distinct_requests
                                last_progress = time.monotonic()
                            self.assertLess(time.monotonic() - last_progress, 90,
                                            f'Search stalled after {distinct_requests} distinct requests')
                            time.sleep(.1)
                        status, result = request_json(server.server_port, 'GET', '/api/runs/' + receipt['id'])
                        self.assertEqual(status, 200)
                finally:
                    server.shutdown()
                    thread.join()

            self.assertEqual(result['status'], 'partial')  # The failed page and the refused detail are visible.
            stats = result['stats']
            self.assertFalse(planned.difference(calls), 'Some planned catalogues were never requested')
            self.assertEqual([calls[url] for url in toulon_pages], [1, 1, 1, 1])
            self.assertEqual((calls[broken], calls[forbidden]), (1, 0))
            self.assertTrue(all(calls[url] == 1 for url in locations))
            self.assertEqual(stats['verified'], len(locations))
            self.assertEqual({row['url'] for row in store.listings()}, set(locations))
            self.assertEqual(stats['blocked'], 1)
            self.assertEqual([entry['url'] for entry in stats['detailLeads']], [forbidden])
            self.assertIn('robots.txt', stats['detailLeads'][0]['reason'])
            self.assertEqual(stats['detailsNotInspected'], 0)
            self.assertEqual(len(stats['coverage']), len(towns))
            self.assertTrue(all(row['cataloguesAttempted'] == row['cataloguesPlanned'] for row in stats['coverage']))
