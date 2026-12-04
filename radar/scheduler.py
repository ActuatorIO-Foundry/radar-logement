"""Optional local schedule using the same launch path and SQLite lock as the UI."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from .store import AlreadyRunning, Store

LOG = logging.getLogger('logement-radar')
CHECK_SECONDS = 60


def interval_hours(value: str | None) -> int | None:
    raw = (value or '').strip()
    if not raw:
        return None
    if not re.fullmatch(r'[0-9]{1,3}', raw) or not 1 <= int(raw) <= 168:
        raise ValueError('RADAR_INTERVAL_HOURS doit être un nombre entier entre 1 et 168, ou rester vide.')
    return int(raw)


def _reference_time(run: dict) -> float | None:
    for key in ('finishedAt', 'startedAt'):
        value = run.get(key)
        if isinstance(value, str):
            try:
                if value.endswith('Z'):
                    value = value[:-1] + '+00:00'
                instant = datetime.fromisoformat(value)
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=timezone.utc)
                return instant.timestamp()
            except (OSError, OverflowError, ValueError):
                continue
    return None


class Schedule:
    def __init__(self, store: Store, start: Callable[[], object], hours: int, clock: Callable[[], float] = time.time):
        self.store = store
        self.start = start
        self.interval = hours * 3600
        self.clock = clock
        self.not_before = 0.0

    def check(self) -> float:
        """Start at most once. Return seconds until the next useful check."""
        now = self.clock()
        if self.not_before > now:
            return self.not_before - now
        recent = self.store.runs(1)
        if recent:
            latest = recent[0]
            if latest['status'] in ('queued', 'running'):
                return CHECK_SECONDS
            reference = _reference_time(latest)
            if reference is not None and reference + self.interval > now:
                return reference + self.interval - now
        if not self.store.settings().get('communes'):
            return CHECK_SECONDS
        # Keep a cooldown even if a failed launch could not produce a durable run.
        self.not_before = now + self.interval
        try:
            self.start()
        except AlreadyRunning:
            pass  # A manual launch acquired the SQLite lock after the previous check.
        except Exception:
            LOG.exception('Échec du lancement de la recherche périodique.')
        else:
            LOG.info('Recherche périodique lancée.')
        return self.interval


@contextmanager
def scheduled_searches(store: Store, start: Callable[[], object], hours: int | None) -> Iterator[None]:
    if hours is None:
        yield
        return
    schedule = Schedule(store, start, hours)
    stopped = threading.Event()

    def work():
        while not stopped.is_set():
            try:
                delay = schedule.check()
            except Exception:
                LOG.exception('Lecture impossible de l’échéance de recherche.')
                delay = CHECK_SECONDS
            # Recheck wall time after the computer wakes, without opening SQLite each minute.
            deadline = time.time() + delay
            while (remaining := deadline - time.time()) > 0:
                if stopped.wait(min(remaining, CHECK_SECONDS)):
                    return

    thread = threading.Thread(target=work, name='radar-scheduler', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join()
