"""Durable state for the service and its read-only monitoring endpoints."""
from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
from . import __version__, preferences
from .sources import CITY_GROUP, CUSTOM_ZONE, city_name, fold

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _set_communes(settings, values):
    if not isinstance(values, list) or not values or len(values) > 250:
        raise ValueError('Choisis entre 1 et 250 communes.')
    zones = settings['zones']
    existing = {fold(city): city for group in zones.values() for city in group}
    chosen = {}
    for value in values:
        city = city_name(value)
        key = fold(city)
        if key not in existing:
            zones.setdefault(CITY_GROUP.get(key, CUSTOM_ZONE), []).append(city)
            existing[key] = city
        chosen[key] = existing[key]
    settings['communes'] = list(chosen.values())


def _refresh_profile(row, settings):
    if row.get('origin') not in ('manual', 'live'):
        return row
    if row.get('verification') == 'unavailable':
        return {**row, 'status': 'unavailable', 'confidence': 'low'}
    if row['origin'] == 'live' and row.get('verification') not in ('active', 'blocked', 'unverified'):
        return row
    # The pipeline also uses the store's timestamp helper.
    from .pipeline import assess_listing
    updated = {**row, **assess_listing(row, settings)}
    if row.get('notesMode') == 'automated':
        match = updated['match']
        updated['notes'] = ' · '.join(match['conflicts'] + match['missing'])
    return updated


def _baseline_date(rows):
    dates = []
    for row in rows:
        if row.get('origin') != 'baseline':
            continue
        for field in ('firstSeenAt', 'seenAt'):
            try:
                dates.append(date.fromisoformat(str(row.get(field))[:10]))
                break
            except ValueError:
                continue
    return max(dates).isoformat() if dates else None

class AlreadyRunning(Exception):

    def __init__(self, run):
        self.run = run

class Store:

    def __init__(self, directory, baseline, defaults):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.directory / 'radar.sqlite3'
        self.defaults = defaults
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS listings(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs((1))
                    WHERE status IN ('queued','running');
            """)
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("SELECT 1 FROM meta WHERE key='seed'").fetchone():
                db.executemany('INSERT OR IGNORE INTO listings VALUES (?,?)', [(r['id'], encode(r)) for r in baseline])
                db.execute('INSERT INTO meta VALUES (?,?)', ('seed', encode(True)))
            stored = db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()
            settings = {**deepcopy(defaults), **(json.loads(stored[0]) if stored else {})}
            settings['criteria'] = preferences.validate(settings.get('criteria', preferences.defaults()))
            if settings.get('communes'):
                _set_communes(settings, settings['communes'])
            db.execute("INSERT INTO meta VALUES ('settings',?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload", (encode(settings),))

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            with db:
                yield db
        finally:
            db.close()

    def settings(self):
        with self.connection() as db:
            return json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])

    def update_settings(self, data):
        if not isinstance(data, dict) or set(data) - {'budgetTarget', 'budgetMax', 'communes', 'criteria'}:
            raise ValueError('Paramètre de recherche inconnu.')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            settings = json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])
            if 'criteria' in data:
                if not isinstance(data['criteria'], dict):
                    raise ValueError('Le profil de critères doit être un objet.')
                settings['criteria'] = preferences.validate({**settings['criteria'], **data['criteria']})
            if 'communes' in data:
                _set_communes(settings, data['communes'])
            for name in ('budgetTarget', 'budgetMax'):
                if name in data:
                    settings[name] = data[name]
            target, maximum = (settings['budgetTarget'], settings['budgetMax'])
            if type(target) is not int or type(maximum) is not int or (not 1 <= target <= maximum <= 20000):
                raise ValueError('Indique deux loyers entiers positifs, avec un plafond au moins égal à la cible.')
            db.execute("UPDATE meta SET payload=? WHERE key='settings'", (encode(settings),))
            for listing_id, payload in db.execute('SELECT id,payload FROM listings').fetchall():
                row = json.loads(payload)
                updated = _refresh_profile(row, settings)
                if updated != row:
                    db.execute('UPDATE listings SET payload=? WHERE id=?', (encode(updated), listing_id))
            return settings

    def listings(self):
        with self.connection() as db:
            return [json.loads(v) for v, in db.execute('SELECT payload FROM listings ORDER BY rowid')]

    def baseline_date(self):
        return _baseline_date(self.listings())

    def save_listing(self, row):
        from .pipeline import all_urls, normalize_url
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if row.get('origin') == 'live':
                keys = {normalize_url(url) for url in all_urls(row)}
                if keys:
                    # Additions manuelles et résultats d'une recherche partagent ce verrou.
                    for (payload,) in db.execute('SELECT payload FROM listings'):
                        other = json.loads(payload)
                        if other.get('origin') == 'manual' and any(normalize_url(url) in keys for url in all_urls(other)):
                            return False
            # A user may update the profile while a search is reading a publisher.
            settings = json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])
            updated = _refresh_profile(row, settings)
            db.execute('INSERT INTO listings VALUES(?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload', (updated['id'], encode(updated)))
            return True

    def _public_run(self, payload):
        item = json.loads(payload)
        item.pop('checkedUrls', None)
        return item

    def runs(self, limit=50):
        with self.connection() as db:
            rows = db.execute('SELECT payload FROM runs ORDER BY rowid DESC LIMIT ?', (limit,))
            return [self._public_run(payload) for payload, in rows]

    def get_run(self, rid):
        with self.connection() as db:
            row = db.execute('SELECT payload FROM runs WHERE id=?', (rid,)).fetchone()
            return self._public_run(row[0]) if row else None

    def recent_checks(self):
        with self.connection() as db:
            rows = list(db.execute("SELECT payload FROM runs WHERE status IN ('completed','partial','failed') ORDER BY rowid DESC LIMIT 50"))
        return [url for payload, in reversed(rows) for url in json.loads(payload).get('checkedUrls', [])]

    def create_run(self):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            active = db.execute("SELECT payload FROM runs WHERE status IN ('queued','running')").fetchone()
            if active:
                raise AlreadyRunning(json.loads(active[0]))
            settings = json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])
            if not settings.get('communes'):
                raise ValueError('Choisissez au moins une commune dans les paramètres avant de lancer une recherche.')
            item = dict(id=uuid.uuid4().hex, status='queued', startedAt=now(), finishedAt=None, settings=settings, stages=[], events=[], stats={}, error=None)
            db.execute('INSERT INTO runs VALUES (?,?,?)', (item['id'], item['status'], encode(item)))
            return item

    def update_run(self, rid, modify):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            item = json.loads(db.execute('SELECT payload FROM runs WHERE id=?', (rid,)).fetchone()[0])
            modify(item)
            db.execute('UPDATE runs SET status=?,payload=? WHERE id=?', (item['status'], encode(item), rid))

    def event(self, rid, name, status, detail):

        def update(item):
            event = dict(name=str(name)[:120], status=str(status)[:40], detail=str(detail)[:550], at=now())
            current = next((s for s in item['stages'] if s['name'] == event['name']), None)
            if current is None:
                item['stages'].append(event)
            else:
                current.update(event)
            item['events'] = (item['events'] + [event])[-100:]
        self.update_run(rid, update)

    def recover(self):
        with self.connection() as db:
            active = [r for r, in db.execute("SELECT id FROM runs WHERE status IN ('queued','running')")]
        for rid in active:
            self.update_run(rid, lambda r: r.update(status='interrupted', finishedAt=now(), error='Service redémarré pendant la recherche. Les observations déjà enregistrées sont conservées.'))

    def metrics(self):
        listings = self.listings()
        last = self.runs(1)
        latest = last[0] if last else None
        live = [r for r in listings if r.get('origin') == 'live']
        with self.connection() as db:
            counts = dict(db.execute('SELECT status,COUNT(*) FROM runs GROUP BY status'))
        last_run = None if latest is None else {k: latest[k] for k in ('id', 'status', 'startedAt', 'finishedAt', 'stats', 'stages', 'error')}
        return dict(service='logement-radar', version=__version__, status='ok', observedAt=now(), active=bool(latest and latest['status'] in ('queued', 'running')), totalRuns=sum(counts.values()), runsByStatus=counts, baselineDate=_baseline_date(listings), totalListings=len(listings), liveListings=len(live), liveCandidates=sum((r.get('status') == 'candidate' for r in live)), lastRun=last_run)
