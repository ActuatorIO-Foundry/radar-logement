#!/usr/bin/env python3
"""Local rental search service. Run python3 server.py --open."""
from __future__ import annotations
import argparse
import functools
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import logging
import mimetypes
import os
import re
import secrets
import shlex
import sys
import threading
import time
import webbrowser
import zipfile
from contextlib import contextmanager
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit
from radar import __version__, visit_guide
from radar.task_queue import CollectionQueue
from radar.followup import with_followups, update_followup
from radar.store import AlreadyRunning, Store, encode, now
ROOT = Path(__file__).resolve().parent
MAC_LAUNCHER_URL = '/api/recovery/macos.zip'
LOG = logging.getLogger('logement-radar')
REQUEST_LIMIT = 32 * 1024
MANUAL_IMPORT_LIMIT = 256 * 1024
LOGIN = '<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Accès au Radar logement</title><link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48"><link rel="icon" href="/radar.svg" type="image/svg+xml" sizes="any"><link rel="stylesheet" href="/login.css"><main><h1>Radar logement</h1><p>Saisis le jeton configuré sur le service pour ouvrir ton espace de recherche.</p><form method="post" action="/session"><label>Jeton d’accès <input type="password" name="token" required autofocus autocomplete="current-password"></label><button>Ouvrir le radar</button></form></main></html>'
LOGIN_STYLE = 'body{font:17px/1.5 system-ui;color:#192f30;background:#f8f6f0}main{max-width:28rem;margin:14vh auto;padding:2rem}input,button{box-sizing:border-box;display:block;font:inherit;width:100%;margin:1rem 0;padding:.65rem}button{background:#154c44;color:white;border:0;border-radius:6px;cursor:pointer}'

def recovery_options(app):
    if sys.platform == 'darwin' and app.local and not app.token and (ROOT / 'Radar.command').is_file():
        return {'macLauncher': MAC_LAUNCHER_URL}
    return {}


def mac_launcher_zip(directory, port):
    # Finder may extract the shortcut anywhere. Bind it to this local installation.
    launcher = shlex.quote(str(ROOT / 'Radar.command'))
    folder = shlex.quote(str(Path(directory).resolve()))
    script = (f'#!/bin/sh\nexport RADAR_PORT={int(port)}\nexport RADAR_DATA_DIR={folder}\n'
              f'exec {launcher}\n')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as archive:
        entry = zipfile.ZipInfo('Relancer-Radar.command')
        entry.create_system = 3
        entry.external_attr = 0o100755 << 16
        archive.writestr(entry, script.encode('utf-8'))
    return buf.getvalue()


def commune_results(path, query):
    from radar import localities
    fields = parse_qs(query, keep_blank_values=True, max_num_fields=4)
    if path == '/api/communes/sectors':
        if fields:
            raise ValueError('La liste des secteurs ne demande aucun paramètre.')
        return {'sectors': localities.sectors()}
    if path == '/api/communes':
        if set(fields) - {'q'} or len(fields.get('q', [''])) != 1:
            raise ValueError('Indiquez un seul nom, code postal ou code INSEE.')
        value = fields.get('q', [''])[0].strip()
        if len(value) > 100:
            raise ValueError('Le texte de recherche est trop long.')
        rows = localities.search(value, limit=20) if value else []
    else:
        if set(fields) != {'code', 'km'} or any(len(values) != 1 for values in fields.values()):
            raise ValueError('Indiquez un code INSEE et un rayon en kilomètres.')
        code = fields['code'][0].strip().upper()
        km = fields['km'][0]
        if not re.fullmatch(r'[0-9]{1,2}', km) or int(km) > 50:
            raise ValueError('Choisissez un rayon entier entre 0 et 50 km.')
        if not localities.get(code):
            raise ValueError('Commune de départ inconnue.')
        rows = localities.within(code, int(km))
    return {'communes': rows, 'total': len(rows)}


def loopback(host):
    if host.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

def data_directory():
    override = os.environ.get('RADAR_DATA_DIR')
    if override:
        return Path(override).expanduser()
    portable = ROOT / '.local' / 'data'
    if portable.is_dir():
        return portable
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'RadarLogementCommunity'
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'RadarLogementCommunity'
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share') / 'radar-logement-community'


def already_serving_locally(port):
    """Reuse the local service when the web app is opened a second time."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1.5)
    try:
        conn.request('GET', '/health')
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read(1024)).get('application') == 'radar-logement-community'
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        conn.close()


@contextmanager
def exclusive_store(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / '.instance.lock').open('a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                if not handle.tell():
                    handle.write(b'0')
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('Une instance utilise déjà ce dossier de données.') from exc
        yield

class Radar:

    def __init__(self, store, token, local, pipeline, discover, inspect):
        self.store, self.token, self.local = (store, token, local)
        self.pipeline, self.discover, self.inspect = (pipeline, discover, inspect)
        self.session_secret = secrets.token_bytes(32)
        self.active_queue = None

    def issue_cookie(self):
        expiry = str(int(time.time()) + 12 * 3600)
        signature = hmac.new(self.session_secret, expiry.encode(), hashlib.sha256).hexdigest()
        return expiry + '.' + signature

    def authenticated(self, headers):
        if not self.token:
            return self.local
        auth = headers.get('Authorization', '')
        if auth.startswith('Bearer ') and hmac.compare_digest(auth[7:].encode(), self.token.encode()):
            return True
        cookie = SimpleCookie()
        try:
            cookie.load(headers.get('Cookie', ''))
            value = cookie['radar_session'].value
            expiry, sig = value.split('.', 1)
            if not expiry.isdecimal() or len(expiry) > 12 or int(expiry) < time.time():
                return False
            expected = hmac.new(self.session_secret, expiry.encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig.encode(), expected.encode())
        except (CookieError, KeyError, ValueError, TypeError):
            return False

    def start(self):
        return self._launch(self.store.create_run())

    def resume(self):
        # Called once, after acquiring the exclusive database-directory lock.
        item = self.store.resumable_run()
        if item:
            self.store.event(item['id'], 'Reprise', 'running',
                             'Reprise du périmètre enregistré et des lectures en attente.')
            return self._launch(item)

    def with_progress(self, item):
        queue = self.active_queue
        if item and item['status'] in ('queued', 'running') and queue and queue.run_id == item['id']:
            item['taskProgress'] = queue.progress()
        return item

    def recent_runs(self):
        return [self.with_progress(item) for item in self.store.runs()]

    def _launch(self, item):
        def work():
            rid = item['id']
            try:
                self.store.update_run(rid, lambda r: r.update(status='running'))
                queue = CollectionQueue(self.store.path, rid)
                self.active_queue = queue
                staged = []
                settings = dict(item['settings'], _recentChecks=self.store.recent_checks(),
                                _taskQueue=queue, _stageListing=lambda row, change: staged.append((row, change)))
                settings['_saveCoverage'] = lambda rows, errors: self.store.update_run(
                    rid, lambda r: r.update(coverage=rows, siteErrors=errors, siteErrorsPartial=True))
                stats = self.pipeline(settings, self.store.listings(), self.discover, self.inspect,
                                      lambda name, status, detail: self.store.event(rid, name, status, detail),
                                      self.store.save_listing)
                status = stats.get('status') or ('partial' if stats.get('failures') else 'completed')
                if status not in ('completed', 'partial', 'failed'):
                    raise ValueError('Statut de sortie de recherche incorrect.')
                self.store.finish_run(rid, stats, status, staged)
            except Exception:
                LOG.exception('Échec de la recherche %s', rid)
                progress = self.with_progress({'id': rid, 'status': 'running'}).get('taskProgress', [])
                self.store.update_run(rid, lambda r: r.update(status='failed', finishedAt=now(),
                    stats={'taskProgress': progress},
                    error='La recherche a échoué. Les étapes terminées sont disponibles dans le journal.'))
        try:
            threading.Thread(target=work, daemon=True, name='radar-' + item['id'][:8]).start()
        except RuntimeError:
            self.store.update_run(item['id'], lambda r: r.update(status='failed', finishedAt=now(), error='Le processus de recherche n’a pas pu démarrer.'))
            raise
        return item

class RadarHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer normally performs a reverse DNS lookup for its display name.
        # The local UI and health endpoint must start even when DNS is unavailable.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Handler(BaseHTTPRequestHandler):
    server_version = f"Radar/{__version__}"
    timeout = 30

    def __init__(self, *args, app=None, **kwargs):
        self.app = app
        super().__init__(*args, **kwargs)

    def reply(self, code, body=b'', content_type='application/json; charset=utf-8', extra=None):
        if isinstance(body, (dict, list)):
            body = encode(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def gate(self):
        host = self.headers.get('Host', '')
        parsed = urlsplit('//' + host)
        if (len(self.headers.get_all('Host') or []) != 1 or not parsed.hostname
                or parsed.username is not None or parsed.path or parsed.query or parsed.fragment):
            raise ValueError('En-tête Host incorrect.')
        if self.app.local and (not loopback(parsed.hostname or '')):
            self.reply(403, {'error': 'Utilise l’adresse locale du service.'})
            return False
        if self.command in ('POST', 'PUT'):
            origins = self.headers.get_all('Origin') or []
            protocol = 'https' if self.headers.get('X-Forwarded-Proto') == 'https' else 'http'
            if origins and (len(origins) != 1 or origins[0].casefold() != f'{protocol}://{host.casefold()}'):
                self.reply(403, {'error': 'Origine de la requête non autorisée.'})
                return False
            if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                self.reply(403, {'error': 'Origine de la requête non autorisée.'})
                return False
        return True

    def read_body(self, mime, limit=REQUEST_LIMIT):
        sizes = self.headers.get_all('Content-Length') or ['0']
        if (len(sizes) != 1 or not re.fullmatch(r'[0-9]{1,10}', sizes[0])
                or int(sizes[0]) > limit or self.headers.get('Transfer-Encoding') is not None):
            raise ValueError('Corps de requête trop long ou non pris en charge.')
        size = int(sizes[0])
        if (size or self.headers.get('Origin')) and self.headers.get_content_type() != mime:
            raise ValueError('Type de contenu inattendu.')
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError('Corps de requête incomplet.')
        return body.decode('utf-8')

    def read_json(self, limit=REQUEST_LIMIT):
        def unique_fields(pairs):
            fields = {}
            for key, value in pairs:
                if key in fields:
                    raise ValueError('Un champ JSON est présent plusieurs fois.')
                fields[key] = value
            return fields

        def reject_constant(_):
            raise ValueError('Le document JSON contient un nombre non valide.')

        try:
            data = json.loads(self.read_body('application/json', limit) or '{}',
                              object_pairs_hook=unique_fields, parse_constant=reject_constant)
        except (json.JSONDecodeError, RecursionError, UnicodeDecodeError):
            raise ValueError('Le document JSON est illisible.') from None
        if not isinstance(data, dict):
            raise ValueError('Un objet JSON est attendu.')
        return data

    def handle_api(self):
        if not self.gate():
            return
        path = urlsplit(self.path).path
        app = self.app
        read = self.command in ('GET', 'HEAD')
        if read and path == '/health':
            return self.reply(200, {'status': 'ok', 'service': 'logement-radar', 'version': __version__, 'application': 'radar-logement-community'})
        if read and path == '/login.css':
            return self.reply(200, LOGIN_STYLE, 'text/css; charset=utf-8')
        if path == '/session' and self.command == 'POST':
            data = parse_qs(self.read_body('application/x-www-form-urlencoded'))
            if not app.token or not hmac.compare_digest(data.get('token', [''])[0].encode(), app.token.encode()):
                return self.reply(401, 'Jeton incorrect. Reviens à la page précédente pour réessayer.', 'text/plain; charset=utf-8')
            cookie = 'radar_session=' + app.issue_cookie() + '; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200'
            if self.headers.get('X-Forwarded-Proto') == 'https':
                cookie += '; Secure'
            return self.reply(303, extra={'Location': '/', 'Set-Cookie': cookie})
        public_icon = read and path in ('/radar.svg', '/favicon.ico')
        if not public_icon and not app.authenticated(self.headers):
            if path == '/' and read:
                return self.reply(200, LOGIN, 'text/html; charset=utf-8')
            return self.reply(401, {'error': 'Jeton requis. Ouvre la page d’accueil pour te connecter.'})
        detail = re.fullmatch(r'/api/listings/([a-zA-Z0-9._-]{1,128})/(history|visit-guide|photo)', path)
        if detail and (read or (self.command == 'POST' and detail[2] == 'visit-guide')):
            listing_id, resource = detail.groups()
            try:
                if resource == 'history':
                    return self.reply(200, {'events': app.store.listing_history(listing_id)})
                if resource == 'photo':
                    return self.reply(200, app.store.listing_photo(listing_id), 'image/jpeg')
                use_model = self.command == 'POST'
                if use_model and self.read_json():
                    raise ValueError('Le guide utilise les critères enregistrés.')
                return self.reply(200, visit_guide.prepare(app.store.listing(listing_id), use_model))
            except KeyError:
                return self.reply(404, {'error': 'Ressource introuvable pour ce logement.'})
        if read:
            if path in ('/api/communes', '/api/communes/radius', '/api/communes/sectors'):
                return self.reply(200, commune_results(path, urlsplit(self.path).query))
            if path == MAC_LAUNCHER_URL and recovery_options(app):
                return self.reply(200, mac_launcher_zip(app.store.directory, self.server.server_port),
                                  'application/zip', {'Content-Disposition': 'attachment; filename="Relancer-Radar.zip"'})
            if path == '/api/metrics':
                metrics = app.store.metrics()
                app.with_progress(metrics.get('lastRun'))
                return self.reply(200, metrics)
            if path == '/api/state':
                listings = with_followups(app.store, app.store.listings())
                return self.reply(200, {
                    'settings': app.store.settings(),
                    'capabilities': {'clearSearch': True},
                    'baselineDate': app.store.baseline_date(),
                    'listings': listings,
                    'runs': app.recent_runs(),
                    'recovery': recovery_options(app),
                    'integrations': {'dashboard': 'Scope', 'metricsUrl': '/api/metrics'}
                })
            if path == '/api/runs':
                return self.reply(200, {'runs': app.recent_runs()})
            if path == '/api/settings':
                return self.reply(200, app.store.settings())
            if re.fullmatch('/api/runs/[a-f0-9]{32}', path):
                item = app.with_progress(app.store.get_run(path.rsplit('/', 1)[1]))
                return self.reply(200 if item else 404, item or {'error': 'Recherche introuvable.'})
            if path == '/' or re.fullmatch('/[\\w.-]+\\.(?:css|js|svg|ico|woff2|html)', path):
                file = ROOT / 'public' / ('index.html' if path == '/' else path[1:])
                if file.is_file() and (not file.is_symlink()):
                    return self.reply(200, file.read_bytes(), mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
        followup = re.fullmatch(r'/api/listings/([a-zA-Z0-9._-]{1,128})/followup', path)
        if self.command == 'PUT' and followup:
            data = self.read_json()
            try:
                saved = update_followup(app.store, followup.group(1), data)
            except KeyError:
                return self.reply(404, {'error': 'Annonce introuvable.'})
            return self.reply(200, saved)
        if self.command == 'POST' and path == '/api/listings/manual':
            from radar.manual import add_manual
            data = self.read_json(MANUAL_IMPORT_LIMIT)
            row, created = add_manual(app.store, data)
            return self.reply(201 if created else 200, row)
        if self.command == 'POST' and path == '/api/search/clear':
            data = self.read_json()
            if set(data) != {'confirm'} or data['confirm'] is not True:
                raise ValueError('Confirme explicitement l’effacement de la recherche.')
            return self.reply(200, app.store.clear_search())
        if (self.command, path) in {('POST', '/api/runs'), ('PUT', '/api/settings')}:
            data = self.read_json()
            if path == '/api/settings':
                return self.reply(200, app.store.update_settings(data))
            if data:
                raise ValueError('Règle le périmètre dans les paramètres avant le lancement.')
            item = app.start()
            return self.reply(202, item, extra={'Location': '/api/runs/' + item['id']})
        return self.reply(404, {'error': 'Ressource introuvable.'})

    def dispatch(self):
        try:
            self.handle_api()
        except AlreadyRunning as exc:
            self.reply(409, {'id': exc.run['id'], 'status': exc.run['status'], 'error': 'Une recherche est déjà en cours.'})
        except (ValueError, UnicodeError) as exc:
            self.reply(400, {'error': str(exc)[:240]})
        except (ConnectionError, TimeoutError):
            pass
        except Exception:
            LOG.exception('Erreur de service')
            self.reply(500, {'error': 'Erreur interne du service.'})
    do_GET = do_POST = do_PUT = do_HEAD = dispatch

    def log_message(self, fmt, *args):
        LOG.debug('%s %s', self.command, urlsplit(self.path).path)

def main():
    from radar.seed import load_baseline, default_settings
    from radar.pipeline import run
    from radar.scheduler import interval_hours, scheduled_searches
    from radar.discover import discover, inspect_listing
    parser = argparse.ArgumentParser(description="Radar Logement · assistant local de recherche locative")
    parser.add_argument('--version', action='version', version=f'Radar Logement {__version__}')
    parser.add_argument('--host', default=os.getenv('RADAR_HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.getenv('RADAR_PORT', '8766')))
    parser.add_argument('--open', action='store_true', help='Ouvrir l’interface dans le navigateur')
    opts = parser.parse_args()
    try:
        hours = interval_hours(os.getenv('RADAR_INTERVAL_HOURS'))
    except ValueError as exc:
        parser.error(str(exc))
    local = loopback(opts.host)
    token = os.getenv('RADAR_TOKEN', '')
    if not local and len(token) < 24:
        parser.error('Pour écouter hors de la boucle locale, configure RADAR_TOKEN avec au moins 24 caractères.')
    if opts.open and local and already_serving_locally(opts.port):
        url = f'http://127.0.0.1:{opts.port}/'
        print(f'Radar logement est déjà ouvert sur {url}', flush=True)
        webbrowser.open(url)
        return
    loc = data_directory()
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    with exclusive_store(loc):
        store = Store(loc, load_baseline(), default_settings())
        app = Radar(store, token, local, run, discover, inspect_listing)
        with RadarHTTPServer((opts.host, opts.port), functools.partial(Handler, app=app)) as http:
            app.resume()
            url = f'http://127.0.0.1:{http.server_port}/'
            print(f'Radar logement · {url}\nDonnées : {loc.resolve()}\nCtrl+C pour arrêter.', flush=True)
            if opts.open:
                webbrowser.open(url)
            try:
                with scheduled_searches(store, app.start, hours):
                    http.serve_forever()
            except KeyboardInterrupt:
                pass
if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(f'Démarrage impossible : {exc}', file=sys.stderr)
        sys.exit(1)
