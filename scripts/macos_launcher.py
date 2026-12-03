"""Reopen Radar, take over an opted-in preview, or reload this checkout after an update."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from functools import partial

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar import __version__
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


def version(value):
    if isinstance(value, str) and re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}', value):
        return tuple(int(part) for part in value.split('.'))
    return None


def native_owner(port, destination):
    """Recognize only the idle service started by this checkout's native launcher."""
    import fcntl
    lock = destination / '.instance.lock'
    if not lock.is_file():
        return None
    listeners = lsof('-iTCP:' + str(port), '-sTCP:LISTEN', '-t')
    if len(listeners) != 1 or not listeners[0].isdecimal() or int(listeners[0]) <= 1:
        return None
    pid = listeners[0]
    if lsof('-t', str(lock)) != [pid]:
        return None
    if 'n' + str(ROOT) not in lsof('-a', '-p', pid, '-d', 'cwd', '-Fn'):
        return None
    try:
        # macOS ps prints argv with spaces. Match the complete known invocation from main().
        result = subprocess.run(['/bin/ps', '-ww', '-p', pid, '-o', 'uid=', '-o', 'command='],
                                capture_output=True, text=True, timeout=3)
        parts = result.stdout.strip().split(None, 1)
        executables = (sys.executable, Path(sys.executable).resolve(),
                       Path(sys.base_prefix) / 'Resources/Python.app/Contents/MacOS/Python')
        expected = {f'{exe} {ROOT / "server.py"} --host 127.0.0.1 --port {port} --open' for exe in executables}
        if result.returncode or len(parts) != 2 or parts[0] != str(os.getuid()) or parts[1] not in expected:
            return None
        # lsof on macOS reports a blank lock mode even with a real flock. Probe the lock
        # only after identifying its sole open file holder and close it immediately.
        with lock.open('rb') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return int(pid), None, destination
    except (OSError, subprocess.TimeoutExpired):
        pass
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
    verify_owner = partial(preview_owner, port)
    owner = verify_owner()
    metrics = read_local(port, '/api/metrics')
    running, installed = version(health.get('version')), version(__version__)
    if not owner and running and installed and running < installed:
        verify_owner = partial(native_owner, port, destination)
        owner = verify_owner()
        if not owner:
            raise RuntimeError(f"Radar {health['version']} écoute sur le port {port}. "
                               "Une fois vos recherches terminées, arrêtez Radar avec Ctrl+C dans son Terminal "
                               f"puis rouvrez Radar.command pour démarrer la version {__version__}.")
    if not owner:
        last = metrics.get('lastRun') or {}
        if (last.get('stats') or {}).get('networkIssue') == 'dns' or 'dns' in str(last.get('error') or '').lower():
            site = terminal_site()
            raise RuntimeError(f'Ce Terminal peut joindre {site}, mais le dernier contrôle du radar a échoué. '
                               'Fermez le radar depuis son terminal avec Ctrl+C, puis double-cliquez sur Radar.command.')
        return  # A regular instance supports reopening its existing UI, including its login.
    if metrics.get('active') is not False:
        raise RuntimeError('Le radar effectue une recherche ou son état est inaccessible. Réessayez après sa clôture.')
    pid, marker, source = owner
    message = (f'{terminal_site()} est accessible en HTTPS depuis ce Terminal. Reprise de votre profil…'
               if marker else f'Mise à jour de Radar {health["version"]} vers {__version__}…')
    if source != destination and destination.exists() and any(destination.iterdir()):
        raise RuntimeError(f'Ce clone utilise déjà un autre profil. Pour reprendre votre recherche, '
                           f'ouvrez le lanceur du dossier {marker.parent.parent}.')
    # Serialize the last idle check with the server's create_run transaction.
    with closing(sqlite3.connect((source / 'radar.sqlite3').as_uri() + '?mode=rw', uri=True, timeout=3)) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running') LIMIT 1").fetchone():
            raise RuntimeError('Une recherche vient de démarrer. Réessayez après sa clôture.')
        with stage_profile(source, destination):
            if verify_owner() != owner:
                raise RuntimeError('L’instance du radar a changé. Relancez Radar.command.')
            print(message, flush=True)
            os.kill(pid, signal.SIGINT)
            for _ in range(60):
                if not lsof('-iTCP:' + str(port), '-sTCP:LISTEN', '-t'):
                    if not lsof('-a', '-p', str(pid), '-t', str(source / '.instance.lock')):
                        break
                time.sleep(.1)
            else:
                raise RuntimeError('Le radar reste en cours. Fermez son Terminal puis relancez Radar.command.')
    if marker and marker.is_file() and marker.read_text().strip() == str(pid):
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
