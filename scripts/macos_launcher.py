"""Reopen Radar, or hand an opted-in local preview to the user's Terminal."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.public_http import AccessError, check_source_connection
from server import data_directory

APP = 'radar-logement-community'
SITES = ('www.orpi.com', 'www.century21.fr', 'www.agencejoly.com')


def read_local(port, path):
    with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=3)) as client:
        headers = {}
        if path != '/health' and os.getenv('RADAR_TOKEN'):
            headers['Authorization'] = 'Bearer ' + os.environ['RADAR_TOKEN']
        client.request('GET', path, headers=headers)
        reply = client.getresponse()
        if reply.status == 401:
            return {}
        if reply.status != 200:
            raise RuntimeError(f'Le service sur le port {port} a répondu HTTP {reply.status}.')
        return json.load(reply)


def lsof(*args):
    result = subprocess.run(['/usr/sbin/lsof', '-nP', *args], capture_output=True, text=True)
    return result.stdout.splitlines() if result.returncode == 0 else []


def preview_owner(port):
    """Only recognize a listener that opted in and holds this checkout's data lock."""
    listener = lsof('-iTCP:' + str(port), '-sTCP:LISTEN', '-t')
    if len(listener) != 1 or not listener[0].isdecimal() or int(listener[0]) <= 1:
        return None
    pid = listener[0]
    for entry in lsof('-a', '-p', pid, '-d', 'cwd', '-Fn'):
        if not entry.startswith('n/'):
            continue
        checkout = Path(entry[1:])
        marker = checkout / '.local/session-preview.pid'
        data = checkout / '.local/data'
        if marker.is_symlink() or not marker.is_file() or marker.stat().st_uid != os.getuid():
            continue
        if marker.read_text().strip() != pid:
            continue
        if lsof('-a', '-p', pid, '-t', str(data / '.instance.lock')) == [pid]:
            return int(pid), marker, data.resolve()
    return None


def terminal_site():
    for host in SITES:
        try:
            check_source_connection(host)
            return host
        except AccessError:
            continue
    raise RuntimeError('Ce Terminal ne peut joindre aucune des trois agences en HTTPS. '
                       'Vérifiez la connexion, le DNS, le proxy ou le VPN, puis rouvrez Radar.command.')


@contextmanager
def stage_profile(source, target):
    """Prepare a complete snapshot while writes are locked; publish after a successful handoff."""
    if source == target:
        yield
        return
    if target.exists() and any(target.iterdir()):
        raise RuntimeError(f'Un profil existe déjà dans {target}. Le profil à reprendre se trouve dans {source}.')
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.radar-reprise-', dir=target.parent))
    try:
        for name in ('radar.sqlite3', 'followup.sqlite3'):
            original = source / name
            if name == 'followup.sqlite3' and not original.exists():
                continue
            with closing(sqlite3.connect(original.as_uri() + '?mode=ro', uri=True)) as old:
                with closing(sqlite3.connect(stage / name)) as new:
                    old.backup(new)
            (stage / name).chmod(0o600)
        yield
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def prepare(port, destination):
    try:
        health = read_local(port, '/health')
    except ConnectionRefusedError:
        return
    except TimeoutError:
        if lsof('-iTCP:' + str(port), '-sTCP:LISTEN', '-t'):
            raise RuntimeError(f'Le service sur le port {port} ne répond pas pour le moment.') from None
        return
    if health.get('application') != APP:
        raise RuntimeError(f'Le port {port} appartient à un autre service.')
    owner = preview_owner(port)
    metrics = read_local(port, '/api/metrics')
    if not owner:
        last = metrics.get('lastRun') or {}
        if (last.get('stats') or {}).get('networkIssue') == 'dns' or 'dns' in str(last.get('error') or '').lower():
            site = terminal_site()
            raise RuntimeError(f'Ce Terminal peut joindre {site}, mais le dernier contrôle du radar a échoué. '
                               'Fermez le radar depuis son terminal avec Ctrl+C, puis double-cliquez sur Radar.command.')
        return  # A regular instance supports reopening its existing UI, including its login.
    if metrics.get('active') is not False:
        raise RuntimeError('Le radar effectue une recherche ou son état est inaccessible. Réessayez après sa clôture.')
    site = terminal_site()
    pid, marker, source = owner
    if source != destination and destination.exists() and any(destination.iterdir()):
        raise RuntimeError(f'Ce clone utilise déjà un autre profil. Pour reprendre votre recherche, '
                           f'ouvrez le lanceur du dossier {marker.parent.parent}.')
    # Serialize the last idle check with the server's create_run transaction.
    with closing(sqlite3.connect((source / 'radar.sqlite3').as_uri() + '?mode=rw', uri=True, timeout=3)) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running') LIMIT 1").fetchone():
            raise RuntimeError('Une recherche vient de démarrer. Réessayez après sa clôture.')
        with stage_profile(source, destination):
            if preview_owner(port) != owner:
                raise RuntimeError('L’instance du radar a changé. Relancez Radar.command.')
            print(f'{site} est accessible en HTTPS depuis ce Terminal. Reprise de votre profil…', flush=True)
            os.kill(pid, signal.SIGINT)
            for _ in range(60):
                if not lsof('-iTCP:' + str(port), '-sTCP:LISTEN', '-t'):
                    if not lsof('-a', '-p', str(pid), '-t', str(source / '.instance.lock')):
                        break
                time.sleep(.1)
            else:
                raise RuntimeError('Le radar reste en cours. Fermez la prévisualisation puis relancez Radar.command.')
    if marker.is_file() and marker.read_text().strip() == str(pid):
        marker.unlink()


def main():
    port = int(os.getenv('RADAR_PORT', '8766'))
    prepare(port, data_directory().resolve())
    os.execv(sys.executable, [sys.executable, str(ROOT / 'server.py'), '--host', '127.0.0.1', '--port', str(port), '--open'])


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, sqlite3.Error, ValueError, http.client.HTTPException) as exc:
        sys.exit(f'Ouverture du radar : {exc}')
