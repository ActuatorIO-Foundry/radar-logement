"""Exercise the actual HTTP request handler without needing an open listening port."""
from contextlib import contextmanager
import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

from radar.seed import default_settings, load_baseline
from radar.store import Store
from server import Handler, Radar, exclusive_store


class ServiceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.store = Store(self.directory, load_baseline(), default_settings())
        self.started = threading.Event()
        self.proceed = threading.Event()
        self.recent = []

        def fixture_pipeline(settings, known, discover, inspect, emit, save):
            self.recent.append(settings['_recentChecks'])
            self.assertEqual(known, [])
            emit('Découverte', 'running', 'Contrôle en cours.')
            self.started.set()
            if not self.proceed.wait(timeout=3):
                raise RuntimeError('Test de terminaison')
            emit('Découverte', 'completed', 'Source contrôlée.')
            return {'status': 'completed', 'verified': 1, 'checkedUrls': ['https://example.test/a']}

        self.app = Radar(self.store, '', True, fixture_pipeline, None, None)

    def request(self, method, path, body=b'', headers=None):
        headers = dict({'Host': '127.0.0.1:8766'}, **(headers or {}))
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        headers['Content-Length'] = str(len(body))
        raw = f'{method} {path} HTTP/1.0\r\n'.encode()
        raw += ''.join(f'{name}: {value}\r\n' for name, value in headers.items()).encode() + b'\r\n' + body
        with self._pair() as (client, server):
            client.settimeout(5)
            worker = threading.Thread(target=Handler, args=(server, ('127.0.0.1', 12345), SimpleNamespace(server_port=8766)), kwargs={'app': self.app}, daemon=True)
            worker.start()
            client.sendall(raw)
            with http.client.HTTPResponse(client) as resp:
                resp.begin()
                data = resp.read()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                if data and resp.headers.get_content_type() == 'application/json':
                    data = json.loads(data)
                return resp.status, resp.headers, data

    @staticmethod
    @contextmanager
    def _pair():
        client, server = socket.socketpair()
        with client, server:
            yield client, server

    def wait_done(self, rid):
        for _ in range(100):
            row = self.store.get_run(rid)
            if row['finishedAt']:
                return row
            time.sleep(.02)
        self.fail('La recherche ne s’est pas terminée.')

    def test_mac_recovery_download_uses_current_installation(self):
        import io
        import shlex
        import zipfile
        from unittest.mock import patch
        from server import ROOT, MAC_LAUNCHER_URL
        with patch('server.sys.platform', 'darwin'):
            self.assertEqual(self.request('GET', '/api/state')[2]['recovery']['macLauncher'], MAC_LAUNCHER_URL)
            code, headers, body = self.request('GET', MAC_LAUNCHER_URL)
            self.assertEqual((code, headers.get_content_type()), (200, 'application/zip'))
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                info, = archive.infolist()
                self.assertEqual(info.external_attr >> 16, 0o100755)
                script = archive.read(info).decode()
                self.assertIn('export RADAR_PORT=8766\n', script)
                self.assertIn('export RADAR_DATA_DIR=' + shlex.quote(str(self.directory.resolve())) + '\n', script)
                self.assertIn('exec ' + shlex.quote(str(ROOT / 'Radar.command')) + '\n', script)
            self.app.token = 'private-test-token'
            self.assertEqual(self.request('GET', MAC_LAUNCHER_URL)[0], 401)
            auth = {'Authorization': 'Bearer ' + self.app.token}
            self.assertEqual(self.request('GET', MAC_LAUNCHER_URL, headers=auth)[0], 404)
        with patch('server.sys.platform', 'linux'):
            self.app.token = ''
            self.assertEqual(self.request('GET', MAC_LAUNCHER_URL)[0], 404)

    def test_clear_search_keeps_profile_and_personal_records_and_is_repeatable(self):
        from radar.followup import update_followup, with_followups
        url = '/api/search/clear'
        settings = self.store.update_settings({'communes': ['Hyères', 'La Crau']})
        run = self.store.create_run()
        for key in ('new', 'saved', 'noted', 'dated', 'manual', 'baseline'):
            origin = key if key in ('manual', 'baseline') else 'live'
            self.store.save_listing(dict(id=key, origin=origin, verification='active', title='Appartement'))
        for key, details in (
            ('saved', {'stage': 'saved'}),
            ('noted', {'note': 'Demander la largeur du box'}),
            ('dated', {'visitDate': '2027-01-03'}),
        ):
            update_followup(self.store, key, {'stage': 'new', 'note': '', 'visitDate': None, **details})
        for bad in ({}, {'confirm': False}, {'confirm': 1}, {'confirm': 'true'}, {'confirm': True, 'all': True}):
            self.assertEqual(self.request('POST', url, bad)[0], 400)
        self.assertEqual(self.request('GET', url)[0], 404)
        self.assertEqual(self.request('POST', url, {'confirm': True},
                                      {'Origin': 'http://example.test'})[0], 403)
        self.assertEqual(self.request('POST', url, {'confirm': True})[0], 409)
        self.assertEqual(len(self.store.listings()), 6)
        self.store.update_run(run['id'], lambda r: r.update(status='completed', checkedUrls=['https://example.test/1']))
        code, _, result = self.request('POST', url, {'confirm': True})
        self.assertEqual((code, result), (200, {'clearedListings': 1, 'clearedRuns': 1, 'keptFollowed': 3}))
        reopened = Store(self.directory, [], default_settings())
        self.assertEqual(reopened.settings(), settings)
        self.assertEqual(reopened.runs(), [])
        self.assertEqual(reopened.recent_checks(), [])
        self.assertIsNone(reopened.metrics()['lastRun'])
        rows = {r['id']: r for r in with_followups(reopened, reopened.listings())}
        self.assertEqual(set(rows), {'saved', 'noted', 'dated', 'manual', 'baseline'})
        self.assertEqual(rows['noted']['followup']['note'], 'Demander la largeur du box')
        self.assertEqual(rows['dated']['followup']['visitDate'], '2027-01-03')
        with reopened.connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key='catalogueOffsets'").fetchone())
        self.assertEqual(self.request('POST', url, {'confirm': True})[2],
                         {'clearedListings': 0, 'clearedRuns': 0, 'keptFollowed': 3})
        self.assertEqual(reopened.create_run()['status'], 'queued')

    def test_ui_health_and_filters(self):
        self.assertIn(b'Radar logement', self.request('GET', '/')[2])
        self.assertEqual(self.request('GET', '/app.js')[0], 200)
        self.assertEqual(self.request('GET', '/health')[2]['service'], 'logement-radar')
        self.assertEqual(len(self.request('GET', '/api/state')[2]['listings']), 0)
        self.assertEqual(self.request('GET', '/api/metrics')[2]['totalListings'], 0)
        self.assertEqual(self.request('PUT', '/api/settings', {'communes': ['Ollioules'], 'budgetTarget': 700})[0], 200)
        self.assertEqual(self.request('PUT', '/api/settings', {'budgetMax': 650})[0], 400)
        self.assertEqual(self.request('GET', '/api/settings')[2]['budgetTarget'], 700)

    def test_listener_starts_even_without_reverse_dns(self):
        from unittest.mock import patch
        from server import RadarHTTPServer
        with patch('socket.getfqdn', side_effect=AssertionError('Reverse DNS requested')):
            with RadarHTTPServer(('127.0.0.1', 0), Handler) as http:
                self.assertEqual(http.server_name, '127.0.0.1')
                self.assertGreater(http.server_port, 0)

    def test_commune_search_and_radius_use_insee_codes(self):
        hits = self.request('GET', '/api/communes?q=83190')[2]['communes']
        self.assertIn('83090', [town['code'] for town in hits])
        center = '/api/communes/radius?code=83090&km='
        exact = self.request('GET', center + '0')
        self.assertEqual(exact[0], 200)
        self.assertEqual([x['name'] for x in exact[2]['communes']], ['Ollioules'])
        nearby = self.request('GET', center + '15')[2]
        self.assertIn('Toulon', [town['name'] for town in nearby['communes']])
        self.assertEqual(nearby['total'], len(nearby['communes']))
        self.assertEqual(self.request('GET', center + '51')[0], 400)
        self.assertEqual(self.request('GET', '/api/communes/radius?code=XXXXX&km=5')[0], 400)
        self.assertEqual(self.request('GET', '/api/communes?q=Rennes&q=Lyon')[0], 400)
        self.app.token = 'test'
        self.assertEqual(self.request('GET', '/api/communes?q=Rennes')[0], 401)

    def test_run_lock_events_metrics_and_rotation(self):
        self.store.update_settings({'communes': ['Ollioules']})
        status, headers, run = self.request('POST', '/api/runs', {})
        self.assertEqual(status, 202)
        self.assertEqual(headers['Location'], '/api/runs/' + run['id'])
        self.assertTrue(self.started.wait(1))
        self.assertEqual(self.request('POST', '/api/runs', {})[0], 409)
        self.proceed.set()
        result = self.wait_done(run['id'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['stages'][0]['status'], 'completed')
        self.assertEqual(len(result['events']), 2)
        metrics = self.request('GET', '/api/metrics')[2]
        self.assertNotIn('checkedUrls', metrics['lastRun']['stats'])
        self.assertEqual(metrics['lastRun']['stats']['verified'], 1)
        self.assertEqual(metrics['runsByStatus'], {'completed': 1})
        self.wait_done(self.request('POST', '/api/runs', {})[2]['id'])
        self.assertEqual(self.recent, [[], ['https://example.test/a']])
        fresh = Store(self.directory, load_baseline(), default_settings())
        self.assertEqual(fresh.metrics()['totalRuns'], 2)

    def test_full_search_from_catalogue_to_monitoring(self):
        from unittest.mock import patch
        from radar.discover import discover, inspect_listing
        from radar.pipeline import run
        from radar.public_http import Reply

        catalogue = "https://www.agencejoly.com/location/1"
        url = "https://www.agencejoly.com/location/ollioules/appartement/999999-test-fictif"
        agency_page = f'<html><h1>Locations</h1><a href="{url}">Ollioules T3</a></html>'
        offer = ("<html><title>Location appartement à Ollioules</title>"
                 "<h1>Location appartement T3 à Ollioules</h1><main>"
                 "Résidence principale, 2 chambres, 2e étage. Appartement rénové de 59 m². "
                 "Quartier calme. Garage individuel fermé inclus. Loyer 735 € charges comprises. "
                 "DPE C.</main></html>")

        def fixture_http(address):
            self.assertIn(address, (catalogue, url))
            return Reply(address, 200, {'Content-Type': 'text/html'}, agency_page if address == catalogue else offer)

        # No baseline for this case: the first pass must create a new live result, the next a price change.
        with tempfile.TemporaryDirectory() as work:
            self.store = Store(work, [], default_settings())
            self.store.update_settings({'communes': ['Ollioules']})
            self.app = Radar(self.store, '', True, run, discover, inspect_listing)
            with patch('radar.discover.catalogues', return_value=(catalogue,)), patch('radar.discover.read_page', side_effect=fixture_http):
                for price, change in [(735, 0), (715, 1)]:
                    if change:
                        offer = offer.replace('735 €', '715 €')
                    response = self.request('POST', '/api/runs', {})
                    self.assertEqual(response[0], 202)
                    receipt = self.wait_done(response[2]['id'])
                    self.assertEqual(receipt['status'], 'completed', receipt['stats'])
                    metrics = self.request('GET', '/api/metrics')[2]
                    self.assertEqual(metrics['lastRun']['stats']['changed'], change)
                    self.assertEqual(metrics['lastRun']['stats']['new'], 1 - change)
                    self.assertEqual(metrics['liveCandidates'], 1)
                    listing, = self.request('GET', '/api/state')[2]['listings']
                    self.assertEqual(listing['price'], price)
                    self.assertEqual(listing['verification'], 'active')

    def test_local_origin_and_private_access(self):
        self.assertEqual(self.request('GET', '/api/metrics', headers={'Host': 'untrusted.test'})[0], 403)
        self.assertEqual(self.request('POST', '/api/runs', {}, {'Origin': 'http://example.test'})[0], 403)
        self.app.token = 'a' * 33
        self.assertIn(b'href="/radar.svg"', self.request('GET', '/')[2])
        for path in ('/radar.svg', '/favicon.ico'):
            status, headers, content = self.request('GET', path)
            self.assertEqual(status, 200)
            self.assertTrue(headers.get_content_type().startswith('image/'))
            self.assertTrue(content)
        self.assertEqual(self.request('GET', '/health')[0], 200)
        self.assertEqual(self.request('GET', '/api/metrics')[0], 401)
        self.assertEqual(self.request('GET', '/api/metrics', headers={'Authorization': 'Bearer ' + self.app.token})[0], 200)
        form = urlencode({'token': self.app.token}).encode()
        status, headers, _ = self.request('POST', '/session', form, {'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(status, 303)
        cookie = headers['Set-Cookie'].split(';')[0]
        self.assertEqual(self.request('GET', '/api/settings', headers={'Cookie': cookie})[0], 200)
        self.assertEqual(self.request('GET', '/api/settings', headers={'Cookie': cookie + 'abc'})[0], 401)

    def test_manual_shortlist_updates_with_profile_and_keeps_visit_private(self):
        state = self.request('GET', '/api/state')[2]
        self.assertEqual(state['settings']['communes'], [])
        self.assertEqual(self.request('PUT', '/api/settings', {
            'communes': ['Rennes'], 'criteria': {'minBedrooms': 2}
        })[0], 200)
        observation = {
            'url': 'https://example.test/locations/principal', 'title': 'Fiche de test',
            'city': 'Rennes', 'price': 720, 'priceBasis': 'CC', 'bedrooms': 2, 'floor': 1,
            'lease': 'longTerm'
        }
        code, _, listing = self.request('POST', '/api/listings/manual', observation)
        self.assertEqual(code, 201)
        self.assertEqual(listing['status'], 'candidate')
        self.assertEqual(self.request('POST', '/api/listings/manual', observation)[0], 200)
        path = '/api/listings/' + listing['id'] + '/followup'
        visit = {'stage': 'visit', 'visitDate': '2027-01-05', 'note': 'Note personnelle de test'}
        self.assertEqual(self.request('PUT', path, visit)[2], visit)
        self.assertEqual(self.request('PUT', '/api/settings', {'criteria': {'minBedrooms': 3}})[0], 200)
        (updated,) = self.request('GET', '/api/state')[2]['listings']
        self.assertEqual(updated['status'], 'excluded')
        self.assertEqual(updated['verification'], 'manual')
        self.assertEqual(updated['followup'], visit)
        metrics = self.request('GET', '/api/metrics')[2]
        self.assertEqual(metrics['liveListings'], 0)
        self.assertNotIn(visit['note'], json.dumps(metrics, ensure_ascii=False))

    def test_api_rejects_ambiguous_json_before_writing_settings(self):
        body = b'{"budgetTarget":650,"budgetTarget":660}'
        headers = {'Content-Type': 'application/json'}
        before = self.request('GET', '/api/settings')[2]
        self.assertEqual(self.request('PUT', '/api/settings', body, headers)[0], 400)
        self.assertEqual(self.request('GET', '/api/settings')[2], before)

    def test_manual_import_accepts_a_document_larger_than_32_kib(self):
        listing = {'title': 'Appartement de démonstration', 'city': 'Rennes',
                   'url': 'https://example.test/location/demo'}
        # Legal JSON whitespace stands in for a photo without depending on an image decoder.
        padding = b' ' * 40000
        headers = {'Content-Type': 'application/json'}
        body = padding + json.dumps(listing).encode()
        self.assertEqual(self.request('POST', '/api/listings/manual', body, headers)[0], 201)

    def test_origin_matches_the_protocol_reported_by_the_service(self):
        path = '/api/settings'
        self.assertEqual(self.request('PUT', path, {}, {'Origin': 'http://127.0.0.1:8766'})[0], 200)
        proxy = {'Origin': 'https://127.0.0.1:8766', 'X-Forwarded-Proto': 'https'}
        self.assertEqual(self.request('PUT', path, {}, proxy)[0], 200)
        self.assertEqual(self.request('PUT', path, {}, {'Origin': 'https://127.0.0.1:8766'})[0], 403)

    def test_recovery_and_exclusive_access(self):
        with exclusive_store(self.directory):
            with self.assertRaises(RuntimeError), exclusive_store(self.directory):
                self.fail('Le second service ne doit pas obtenir le verrou.')
        self.assertEqual(self.request('POST', '/api/runs', {})[0], 400)
        self.store.update_settings({'communes': ['Rennes']})
        queued = self.store.create_run()
        self.store.update_settings({'communes': ['Lyon']})
        self.assertEqual(self.app.resume()['id'], queued['id'])
        self.assertTrue(self.started.wait(1))
        self.assertEqual(self.request('POST', '/api/runs', {})[0], 409)
        self.proceed.set()
        result = self.wait_done(queued['id'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['settings']['communes'], ['Rennes'])
        self.assertEqual(len(self.store.runs()), 1)
        self.assertIsNone(self.app.resume())

    def test_resources_require_authorization_and_match_only_saved_listings(self):
        import base64
        from pathlib import Path
        from radar.manual import add_manual
        image = (Path(__file__).parent / 'fixtures' / 'manual-photo.jpg').read_bytes()
        uri = "data:image/jpeg;base64," + base64.b64encode(image).decode()
        listing, _ = add_manual(self.store, {
            "url": "https://example.test/annonce/1", "title": "Appartement témoin", "city": "Lille",
            "photoData": uri, "photoAuthorized": True})
        self.app.token = "local-test"
        auth = {"Authorization": "Bearer " + self.app.token}
        path = "/api/listings/" + listing["id"]
        for resource in ("visit-guide", "photo", "history"):
            self.assertEqual(self.request("GET", path + "/" + resource)[0], 401)
            self.assertEqual(self.request("GET", "/api/listings/absent/" + resource, headers=auth)[0], 404)
        self.assertIn("checks", self.request("GET", path + "/visit-guide", headers=auth)[2])
        self.assertEqual(self.request("GET", path + "/history", headers=auth)[2]["events"][0]["kind"], "manual")
        status, headers, photo = self.request("GET", path + "/photo", headers=auth)
        self.assertEqual((status, headers.get_content_type(), photo[:2]), (200, "image/jpeg", bytes.fromhex("ffd8")))
        self.assertEqual(self.request("POST", path + "/visit-guide", {"unexpected": True}, auth)[0], 400)
