import os
import selectors
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from radar.seed import default_settings
from radar.store import Store
from scripts import macos_launcher as launcher

HEALTH = {'application': launcher.APP}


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
            env = dict(os.environ, RADAR_DATA_DIR=str(data), RADAR_TOKEN='')
            proc = subprocess.Popen([sys.executable, str(launcher.ROOT / 'server.py'), '--host', '127.0.0.1', '--port', '0'],
                                    cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(ready.select(20), 'Le serveur de test ne signale pas son démarrage.')
                line = proc.stdout.readline().rstrip()
                self.assertTrue(line.startswith('Radar logement · http://127.0.0.1:'), line)
                port = urlsplit(line.split(' · ', 1)[1]).port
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
