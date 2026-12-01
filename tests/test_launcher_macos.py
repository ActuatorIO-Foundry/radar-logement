import selectors
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from radar.seed import default_settings
from radar.store import Store
from scripts import macos_launcher as launcher

HEALTH = {'application': launcher.APP}


# This process represents an installed preview. It owns a real macOS file lock and
# loopback socket. Using TCPServer keeps reverse DNS out of a strictly local test.
PREVIEW = r"""
import faulthandler
faulthandler.dump_traceback_later(10)

import fcntl
import json
import signal
import socketserver
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path

signal.signal(signal.SIGINT, signal.default_int_handler)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/health':
            payload = {'application': 'radar-logement-community'}
        elif self.path == '/api/metrics':
            with closing(sqlite3.connect('.local/data/radar.sqlite3')) as db:
                active = db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running') LIMIT 1").fetchone()
            payload = {'active': bool(active)}
        else:
            self.send_error(404)
            return
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass

with Path('.local/data/.instance.lock').open('a+b') as handle:
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with socketserver.TCPServer(('127.0.0.1', 0), Handler) as service:
        print(service.server_address[1], flush=True)
        try:
            service.serve_forever()
        except KeyboardInterrupt:
            pass
"""


class MacLauncherTest(unittest.TestCase):
    def test_silent_port_is_classified_by_its_listener(self):
        with patch.object(launcher, 'read_local', side_effect=TimeoutError), \
             patch.object(launcher, 'lsof', side_effect=[[], ['99']]), \
             patch.object(launcher.os, 'kill') as stop:
            launcher.prepare(9876, Path('/unused'))
            with self.assertRaisesRegex(RuntimeError, 'ne répond pas'):
                launcher.prepare(9876, Path('/unused'))
            stop.assert_not_called()

    def test_idle_ordinary_instance_reopens(self):
        with patch.object(launcher, 'read_local', side_effect=[HEALTH, {'active': False}]), \
             patch.object(launcher, 'preview_owner', return_value=None), \
             patch.object(launcher.os, 'kill') as stop:
            launcher.prepare(9876, Path('/unused'))
            stop.assert_not_called()

    def test_unmarked_failing_instance_gets_instructions(self):
        metrics = {'active': False, 'lastRun': {'error': 'La résolution DNS a échoué.'}}
        with patch.object(launcher, 'read_local', side_effect=[HEALTH, metrics]), \
             patch.object(launcher, 'preview_owner', return_value=None), \
             patch.object(launcher, 'terminal_site', return_value='www.orpi.com'), \
             patch.object(launcher.os, 'kill') as stop:
            with self.assertRaisesRegex(RuntimeError, 'Ctrl.C'):
                launcher.prepare(9876, Path('/unused'))
            stop.assert_not_called()

    def test_preparing_snapshot_fails_before_preview_is_stopped(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            source = path / 'source'
            Store(source, [], default_settings())
            preview = (99, path / '.local/session-preview.pid', source)
            with patch.object(launcher, 'read_local', side_effect=[HEALTH, {'active': False}]), \
                 patch.object(launcher, 'preview_owner', return_value=preview), \
                 patch.object(launcher, 'terminal_site', return_value='www.orpi.com'), \
                 patch.object(launcher.tempfile, 'mkdtemp', side_effect=PermissionError('destination')), \
                 patch.object(launcher.os, 'kill') as stop:
                with self.assertRaises(PermissionError):
                    launcher.prepare(9876, path / 'target')
                stop.assert_not_called()

    def test_no_handoff_if_terminal_offline_or_run_active(self):
        for active in (True, False):
            with self.subTest(active=active), \
                 patch.object(launcher, 'read_local', side_effect=[HEALTH, {'active': active}]), \
                 patch.object(launcher, 'preview_owner', return_value=(99, Path('pid'), Path('data'))), \
                 patch.object(launcher, 'check_source_connection', side_effect=launcher.AccessError('DNS')), \
                 patch.object(launcher.os, 'kill') as stop:
                with self.assertRaisesRegex(RuntimeError, 'recherche|DNS'):
                    launcher.prepare(9876, Path('/unused'))
                stop.assert_not_called()

    def test_existing_destination_profile_is_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            marker = path / '.local/session-preview.pid'
            store = Store(path / 'target', [], default_settings())
            store.update_settings({'communes': ['Nantes']})
            with patch.object(launcher, 'read_local', side_effect=[HEALTH, {'active': False}]), \
                 patch.object(launcher, 'preview_owner', return_value=(99, marker, path/'source')), \
                 patch.object(launcher, 'terminal_site', return_value='www.orpi.com'), \
                 patch.object(launcher.os, 'kill') as stop:
                with self.assertRaisesRegex(RuntimeError, 'autre profil'):
                    launcher.prepare(9876, store.directory)
                self.assertEqual(store.settings()['communes'], ['Nantes'])
                stop.assert_not_called()

    @unittest.skipUnless(sys.platform == 'darwin', 'Identification du processus et du verrou par lsof macOS.')
    def test_real_listener_transfers_profile_and_history_to_new_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            data = root / '.local/data'
            store = Store(data, [], default_settings())
            store.update_settings({'communes': ['Rennes']})
            run = store.create_run()
            store.update_run(run['id'], lambda item: item.update(status='failed', error='Diagnostic fictif'))
            with (root / 'preview.log').open('w') as log:
                proc = subprocess.Popen([sys.executable, '-I', '-S', '-u', '-c', PREVIEW],
                                        cwd=root, stdout=subprocess.PIPE, stderr=log, text=True)
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(ready.select(20),
                                    f"Démarrage du témoin : code={proc.poll()}, {(root / 'preview.log').read_text()}")
                line = proc.stdout.readline().strip()
                self.assertTrue(line.isdecimal(),
                                f"Port du témoin : {line!r}, {(root / 'preview.log').read_text()}")
                port = int(line)
                self.assertEqual(launcher.read_local(port, '/health')['application'], launcher.APP)
                marker = root / '.local/session-preview.pid'
                marker.write_text(str(proc.pid))
                target = root / 'second-checkout/.local/data'
                with patch.object(launcher, 'terminal_site', return_value='agence.example.test'):
                    launcher.prepare(port, target)
                proc.wait(timeout=5)
                new = Store(target, [], default_settings())
                self.assertEqual(new.settings()['communes'], ['Rennes'])
                self.assertEqual(new.get_run(run['id'])['error'], 'Diagnostic fictif')
                self.assertFalse(marker.exists())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=5)
                proc.stdout.close()
