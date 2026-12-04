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
from . import history, localities
from .historical_errors import annotate_historical_errors
from .sources import CUSTOM_ZONE, REGIONAL_GROUPS, city_name, fold, regional_group, town_code, town_label


PROFILE_SCORING_VERSION = 3


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _legacy_areas(names):
    if not isinstance(names, list) or len(names) > 250:
        raise ValueError('Choisis au maximum 250 communes.')
    return [{'name': city_name(name), 'radiusKm': 0} for name in names]


def _set_areas(settings, areas):
    if not isinstance(areas, list) or len(areas) > 250:
        raise ValueError('Choisis au maximum 250 communes de départ.')
    anchors = {}
    for area in areas:
        if not isinstance(area, dict):
            raise ValueError('Zone géographique incorrecte.')
        radius = area.get('radiusKm', 0)
        if type(radius) is not int or not 0 <= radius <= 50:
            raise ValueError('Le rayon doit être un nombre entier entre 0 et 50 km.')
        if 'code' in area:
            if not isinstance(area['code'], str):
                raise ValueError('Code INSEE invalide.')
            place = localities.get(area['code'])
            if not place:
                raise ValueError('Code INSEE inconnu.')
            name = place['name']
        else:
            if radius:
                raise ValueError('Choisis une commune du référentiel pour utiliser un rayon.')
            name = city_name(area.get('name'))
            code = town_code(name)
            if code:
                place = localities.get(code)
            else:
                places = localities.by_name(name)
                place = places[0] if len(places) == 1 else None
        key = ('code', place['code']) if place else ('name', fold(name))
        if key in anchors and anchors[key]['radiusKm'] >= radius:
            continue
        anchor = {'name': name, 'radiusKm': radius}
        if place:
            anchor.update({k: place[k] for k in ('code', 'name', 'department', 'postcodes', 'lat', 'lon')})
        anchors[key] = anchor
    resolved_names = {fold(item['name']) for item in anchors.values() if 'code' in item}
    for name in resolved_names:
        anchors.pop(('name', name), None)
    towns = {}
    excluded = set(settings.get('excludedCommuneCodes', []))
    excluded.difference_update(item.get('code') for item in anchors.values())
    omitted = set()
    # Put explicit centres first, then add all distinct neighbours to the effective scope.
    for item in anchors.values():
        label = town_label(item) if 'code' in item else item['name']
        towns[fold(label)] = label
    for item in anchors.values():
        if item['radiusKm']:
            for place in localities.within(item['code'], item['radiusKm']):
                if place['code'] in excluded:
                    omitted.add(place['code'])
                    continue
                label = town_label(place)
                towns.setdefault(fold(label), label)
    previous_groups = {fold(city): group for group, cities in settings['zones'].items() for city in cities}
    zones = {}
    for key, city in towns.items():
        group = previous_groups.get(key)
        if group is None or group == CUSTOM_ZONE or group in REGIONAL_GROUPS:
            group = regional_group(city) or group or CUSTOM_ZONE
        zones.setdefault(group, []).append(city)
    settings.update(geoAreas=list(anchors.values()), communes=list(towns.values()), zones=zones,
                    excludedCommuneCodes=sorted(omitted))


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
                CREATE INDEX IF NOT EXISTS manual_listing_candidates ON listings(id)
                    WHERE instr(payload, '"manual"') > 0;
                CREATE TABLE IF NOT EXISTS listing_photos(
                    listing_id TEXT PRIMARY KEY REFERENCES listings(id) ON DELETE CASCADE,
                    jpeg BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs((1))
                    WHERE status IN ('queued','running');
            """)
            history.create_schema(db)
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("SELECT 1 FROM meta WHERE key='seed'").fetchone():
                db.executemany('INSERT OR IGNORE INTO listings VALUES (?,?)', [(r['id'], encode(r)) for r in baseline])
                db.execute('INSERT INTO meta VALUES (?,?)', ('seed', encode(True)))
            stored = db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()
            existing = json.loads(stored[0]) if stored else {}
            migrate_periods = stored is not None and 'leasePeriod' not in existing.get('criteria', {})
            if stored and 'criteria' not in existing:
                existing['criteria'] = preferences.defaults()
            settings = {**deepcopy(defaults), **existing}
            settings.setdefault('excludedCommuneCodes', [])
            settings['criteria'] = preferences.validate(settings.get('criteria', preferences.defaults()))
            if 'geoAreas' not in existing:
                _set_areas(settings, _legacy_areas(settings.get('communes', [])))
            elif migrate_periods or any('code' in area and 'lat' not in area for area in existing['geoAreas']):
                _set_areas(settings, existing['geoAreas'])
            db.execute("INSERT INTO meta VALUES ('settings',?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload", (encode(settings),))
            scored_with = db.execute("SELECT payload FROM meta WHERE key='profileScoringVersion'").fetchone()
            scoring_changed = scored_with is None or json.loads(scored_with[0]) != PROFILE_SCORING_VERSION
            if migrate_periods or (stored is not None and scoring_changed):
                self._refresh_listings(db, settings)
            if scoring_changed:
                db.execute("INSERT INTO meta VALUES ('profileScoringVersion',?) "
                           "ON CONFLICT(key) DO UPDATE SET payload=excluded.payload", (encode(PROFILE_SCORING_VERSION),))

            if not db.execute("SELECT 1 FROM meta WHERE key='listingHistoryVersion'").fetchone():
                for (payload,) in db.execute("SELECT payload FROM listings"):
                    row = json.loads(payload)
                    observed_at = row.get('checkedAt') or row.get('addedAt') or row.get('seenAt') or row.get('firstSeenAt')
                    history.record(db, row, observed_at, imported=True)
                db.execute("INSERT INTO meta VALUES('listingHistoryVersion','1')")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                yield db
        finally:
            db.close()

    def settings(self):
        with self.connection() as db:
            return json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])

    @staticmethod
    def _refresh_listings(db, settings):
        for listing_id, payload in db.execute('SELECT id,payload FROM listings').fetchall():
            row = json.loads(payload)
            updated = _refresh_profile(row, settings)
            if updated != row:
                db.execute('UPDATE listings SET payload=? WHERE id=?', (encode(updated), listing_id))

    def update_settings(self, data):
        if not isinstance(data, dict) or set(data) - {'budgetTarget', 'budgetMax', 'communes', 'geoAreas', 'criteria', 'excludedCommuneCodes'}:
            raise ValueError('Paramètre de recherche inconnu.')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            settings = json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])
            if 'criteria' in data:
                if not isinstance(data['criteria'], dict):
                    raise ValueError('Le profil de critères doit être un objet.')
                changes = data['criteria']
                merged = {**settings['criteria'], **changes}
                if 'longTerm' in changes and 'leasePeriod' not in changes:
                    merged.pop('leasePeriod', None)
                settings['criteria'] = preferences.validate(merged)
            if 'excludedCommuneCodes' in data:
                codes = data['excludedCommuneCodes']
                if not isinstance(codes, list) or not all(isinstance(code, str) and localities.get(code) for code in codes):
                    raise ValueError('Les exclusions doivent contenir des codes INSEE de communes connues.')
                settings['excludedCommuneCodes'] = [code.upper() for code in codes]
            if 'geoAreas' in data:
                _set_areas(settings, data['geoAreas'])
            elif 'communes' in data and data['communes'] != settings.get('communes'):
                if not data['communes']:
                    raise ValueError('Choisis au moins une commune.')
                _set_areas(settings, _legacy_areas(data['communes']))
            elif 'excludedCommuneCodes' in data:
                _set_areas(settings, settings['geoAreas'])
            for name in ('budgetTarget', 'budgetMax'):
                if name in data:
                    settings[name] = data[name]
            target, maximum = (settings['budgetTarget'], settings['budgetMax'])
            if type(target) is not int or type(maximum) is not int or (not 1 <= target <= maximum <= 20000):
                raise ValueError('Indique deux loyers entiers positifs, avec un plafond au moins égal à la cible.')
            db.execute("UPDATE meta SET payload=? WHERE key='settings'", (encode(settings),))
            self._refresh_listings(db, settings)
            return settings

    def listing(self, listing_id: str) -> dict:
        with self.connection() as db:
            row = db.execute('SELECT payload FROM listings WHERE id=?', (listing_id,)).fetchone()
            if row is None:
                raise KeyError(listing_id)
            return json.loads(row[0])

    def listings(self):
        with self.connection() as db:
            return [json.loads(v) for v, in db.execute('SELECT payload FROM listings ORDER BY rowid')]

    def baseline_date(self):
        return _baseline_date(self.listings())

    def clear_search(self):
        from .followup import saved_followups
        with self.connection() as db:
            # Run creation and follow-up writes both acquire this main-database lock.
            db.execute('BEGIN IMMEDIATE')
            active = db.execute("SELECT payload FROM runs WHERE status IN ('queued','running')").fetchone()
            if active:
                raise AlreadyRunning(json.loads(active[0]))
            followed = saved_followups(self)
            discard = []
            kept = 0
            for listing_id, payload in db.execute('SELECT id,payload FROM listings'):
                if json.loads(payload).get('origin') == 'live':
                    if listing_id in followed:
                        kept += 1
                    else:
                        discard.append((listing_id,))
            db.executemany('DELETE FROM listings WHERE id=?', discard)
            cleared_runs = db.execute('DELETE FROM runs').rowcount
            db.execute("DELETE FROM meta WHERE key='catalogueOffsets'")
            return dict(clearedListings=len(discard), clearedRuns=cleared_runs, keptFollowed=kept)

    def save_listing(self, row):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            return self.save_listing_in(db, row)

    def save_listing_in(self, db: sqlite3.Connection, row: dict) -> bool:
        from .pipeline import all_urls, normalize_url
        if row.get('origin') == 'live':
            keys = {normalize_url(url) for url in all_urls(row)}
            if keys:
                # The partial index also supports SQLite builds without JSON1.
                # The token may occur in another field, so verify the decoded origin.
                for (payload,) in db.execute("""SELECT payload FROM listings WHERE instr(payload, '"manual"') > 0"""):
                    other = json.loads(payload)
                    if other.get('origin') == 'manual' and any(normalize_url(url) in keys for url in all_urls(other)):
                        return False
        # A user may update the profile while a search is reading a publisher.
        settings = json.loads(db.execute("SELECT payload FROM meta WHERE key='settings'").fetchone()[0])
        updated = _refresh_profile(row, settings)
        if row.get('origin') in ('live', 'manual') and 'lastChange' not in updated:
            previous = db.execute('SELECT payload FROM listings WHERE id=?', (row['id'],)).fetchone()
            change = json.loads(previous[0]).get('lastChange') if previous else None
            if change:
                updated = {**updated, 'lastChange': change}
        db.execute('INSERT INTO listings VALUES(?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload', (updated['id'], encode(updated)))
        if row.get("origin") in ("live", "manual"):
            self.record_listing(db, updated)
        return True

    @staticmethod
    def record_listing(db, row):
        at = row.get("checkedAt") or row.get("addedAt") or now()
        change = history.record(db, row, at)
        if change:
            row["lastChange"] = change
            db.execute("UPDATE listings SET payload=? WHERE id=?", (encode(row), row["id"]))

    def listing_photo(self, listing_id: str) -> bytes:
        with self.connection() as db:
            row = db.execute("SELECT jpeg FROM listing_photos WHERE listing_id=?", (listing_id,)).fetchone()
            if not row:
                raise KeyError(listing_id)
            return row[0]

    def listing_history(self, listing_id: str) -> list[dict]:
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM listings WHERE id=?", (listing_id,)).fetchone():
                raise KeyError(listing_id)
            events = db.execute("SELECT payload FROM listing_history WHERE listing_id=? ORDER BY seq DESC", (listing_id,))
            return [json.loads(payload) for payload, in events]

    def _public_run(self, payload):
        item = json.loads(payload)
        item.pop('checkedUrls', None)
        item.pop('retiredUrls', None)
        annotate_historical_errors(item)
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
            rotation = db.execute("SELECT payload FROM meta WHERE key='catalogueOffsets'").fetchone()
            offsets = json.loads(rotation[0]) if rotation else {}
            next_offsets = {}
            for group, cities in settings['zones'].items():
                if len(cities) > 1:
                    first = offsets.get(group, 0) % len(cities)
                    settings['zones'][group] = cities[first:] + cities[:first]
                    next_offsets[group] = (first + 1) % len(cities)
            db.execute("INSERT OR REPLACE INTO meta VALUES ('catalogueOffsets',?)", (encode(next_offsets),))
            events = []
            item = dict(id=uuid.uuid4().hex, status='queued', startedAt=now(), finishedAt=None, settings=settings, stages=list(events), events=events, stats={}, error=None)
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

    def resumable_run(self) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT payload FROM runs WHERE status IN ('queued','running')").fetchone()
            return json.loads(row[0]) if row else None

    def finish_run(self, rid: str, stats: dict, status: str, staged: list) -> None:
        # A forced shutdown commits either the entire publication or none of it.
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            for listing, change in staged:
                if not self.save_listing_in(db, listing):
                    stats['duplicates'] += 1
                    if change:
                        stats[change] -= 1
            item = json.loads(db.execute('SELECT payload FROM runs WHERE id=?', (rid,)).fetchone()[0])
            item.update(status=status, stats=stats, checkedUrls=stats.pop('checkedUrls', []),
                        retiredUrls=stats.pop('retiredUrls', []), finishedAt=now(), error=stats.get('error'))
            if 'coverage' in stats:
                item.pop('coverage', None)
            if 'siteErrors' in stats:
                item.pop('siteErrors', None)
                item.pop('siteErrorsPartial', None)
            db.execute('UPDATE runs SET status=?,payload=? WHERE id=?', (status, encode(item), rid))

    def metrics(self):
        listings = self.listings()
        last = self.runs(1)
        latest = last[0] if last else None
        live = [r for r in listings if r.get('origin') == 'live']
        with self.connection() as db:
            counts = dict(db.execute('SELECT status,COUNT(*) FROM runs GROUP BY status'))
        last_run = None if latest is None else {k: latest[k] for k in ('id', 'status', 'startedAt', 'finishedAt', 'stats', 'stages', 'error')}
        return dict(service='logement-radar', version=__version__, status='ok', observedAt=now(), active=bool(latest and latest['status'] in ('queued', 'running')), totalRuns=sum(counts.values()), runsByStatus=counts, baselineDate=_baseline_date(listings), totalListings=len(listings), liveListings=len(live), liveCandidates=sum((r.get('status') == 'candidate' for r in live)), lastRun=last_run)
