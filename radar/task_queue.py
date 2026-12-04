"""Durable per-search work and parsed observations. No page HTML is stored."""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from .public_http import persist_pacing
from .sources import publisher

Kind = Literal["catalogue", "detail"]


class CollectionQueue:
    def __init__(self, path: Path, run_id: str):
        self.path = path
        self.run_id = run_id
        self.lock = threading.Lock()
        self.inflight: dict[tuple[str, str], Future] = {}
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS origin_pacing (
                    host TEXT PRIMARY KEY, deadline REAL NOT NULL
                ) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS collection_tasks (
                    run_id TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL,
                    site TEXT NOT NULL, city TEXT, state TEXT NOT NULL DEFAULT 'planned',
                    attempted INTEGER NOT NULL DEFAULT 0, page_read INTEGER NOT NULL DEFAULT 0,
                    result TEXT,
                    PRIMARY KEY (run_id, kind, url)
                ) WITHOUT ROWID;
                CREATE TRIGGER IF NOT EXISTS finish_collection_tasks AFTER UPDATE OF status ON runs
                WHEN new.status IN ('completed','partial','failed')
                BEGIN DELETE FROM collection_tasks WHERE run_id=new.id; END;
                CREATE TRIGGER IF NOT EXISTS clear_collection_tasks AFTER DELETE ON runs
                BEGIN DELETE FROM collection_tasks WHERE run_id=old.id; END;
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            with db:
                yield db
        finally:
            db.close()

    def origin_deadline(self, host: str) -> float:
        with self.connection() as db:
            row = db.execute("SELECT deadline FROM origin_pacing WHERE host=?", (host,)).fetchone()
            return row[0] if row else 0

    def defer_origin(self, host: str, deadline: float) -> None:
        with self.connection() as db:
            db.execute("INSERT INTO origin_pacing(host,deadline) VALUES (?,?) "
                       "ON CONFLICT(host) DO UPDATE SET deadline=max(deadline,excluded.deadline)", (host, deadline))

    def plan(self, kind: Kind, entries: Iterable[tuple[str, str | None]]) -> None:
        def rows():
            for url, city in entries:
                source = publisher(url)
                yield self.run_id, kind, url, source.name if source else "Source inconnue", city
        with self.connection() as db:
            db.executemany("""
                INSERT INTO collection_tasks(run_id,kind,url,site,city) VALUES (?,?,?,?,?)
                ON CONFLICT(run_id,kind,url) DO UPDATE SET city=excluded.city
                WHERE collection_tasks.city IS NULL AND excluded.city IS NOT NULL
            """, rows())

    def reached_via_redirect(self, requested: str, final: str) -> None:
        """A planned page can be the final destination of an earlier request."""
        with self.connection() as db:
            db.execute("""
                UPDATE collection_tasks AS target
                   SET (state,attempted,page_read,result) = (
                       SELECT original.state,1,original.page_read,original.result
                         FROM collection_tasks AS original
                        WHERE original.run_id=target.run_id AND original.kind='catalogue' AND original.url=?
                   )
                 WHERE target.run_id=? AND target.kind='catalogue' AND target.url=? AND target.result IS NULL
            """, (requested, self.run_id, final))

    def read(self, kind: Kind, url: str, load: Callable[[], dict]) -> dict:
        key = (kind, url)
        with self.lock:
            future = self.inflight.get(key)
            if future is None:
                self.inflight[key] = future = Future()
                leader = True
            else:
                leader = False
        if not leader:
            return future.result()
        try:
            result = self._read(kind, url, load)
            future.set_result(result)
            return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                del self.inflight[key]

    def _read(self, kind: Kind, url: str, load: Callable[[], dict]) -> dict:
        key = (self.run_id, kind, url)
        with self.connection() as db:
            row = db.execute("SELECT result FROM collection_tasks WHERE run_id=? AND kind=? AND url=?", key).fetchone()
            if row is None:
                raise ValueError("Tâche absente du plan de collecte.")
            if row[0] is not None:
                return json.loads(row[0])
            db.execute("UPDATE collection_tasks SET state='running', attempted=1 "
                       "WHERE run_id=? AND kind=? AND url=?", key)
        with persist_pacing(self):
            result = load()
        if kind == "catalogue":
            state = result["taskState"]
            read = bool(result.get("readable"))
            deferred = state == "waiting"
            attempted = not deferred or result.get("attemptedBeforeDeferral", False)
        else:
            outcome = result["outcome"]
            deferred = bool(result.get("readDeferred"))
            attempted = not deferred or result.get("attemptedBeforeDeferral", False)
            state = {"active": "read", "blocked": "restricted", "unavailable": "unavailable",
                     "unverified": "error" if result.get("siteError") else "unknown"}[outcome]
            if deferred:
                state = "waiting"
            read = bool(result.get("pageRead") or outcome == "active")
        data = None if deferred else json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        with self.connection() as db:
            db.execute("UPDATE collection_tasks SET state=?,attempted=?,page_read=?,result=?,city=coalesce(city,?) "
                       "WHERE run_id=? AND kind=? AND url=?", (state, attempted, read, data, result.get("_selectedCity"), *key))
        return result

    def progress(self) -> list[dict]:
        with self.connection() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
                SELECT city, site, kind, count(*) AS planned, sum(attempted) AS attempted,
                       sum(page_read) AS read, sum(state='empty') AS empty, sum(state='error') AS error,
                       sum(state='restricted') AS restricted, sum(state='unavailable') AS unavailable,
                       sum(state='unknown') AS unknown, sum(result IS NULL) AS remaining
                  FROM collection_tasks WHERE run_id=?
                 GROUP BY city,site,kind ORDER BY city,site,kind
            """, (self.run_id,))
            return [dict(row) for row in rows]
