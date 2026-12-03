"""Private viewing decisions, stored separately from source facts and metrics."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

STAGES = ("new", "saved", "contacted", "visit", "applied", "declined", "archived")
NOTE_LIMIT = 4000
DATABASE = "followup.sqlite3"


def _checked(data):
    if not isinstance(data, dict) or set(data) != {"stage", "note", "visitDate"}:
        raise ValueError("Le suivi doit contenir l’étape, la note et la date de visite.")
    stage, note, visit_date = data["stage"], data["note"], data["visitDate"]
    if stage not in STAGES:
        raise ValueError("Étape de suivi inconnue.")
    if not isinstance(note, str) or len(note) > NOTE_LIMIT:
        raise ValueError("La note personnelle peut contenir jusqu’à 4 000 caractères.")
    if any((ord(char) < 32 and char not in "\r\n\t") or 0xD800 <= ord(char) <= 0xDFFF for char in note):
        raise ValueError("La note contient un caractère non pris en charge.")
    if visit_date is not None:
        try:
            if date.fromisoformat(visit_date).isoformat() != visit_date:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("Indique une date de visite valide au format AAAA-MM-JJ.") from None
    return {"stage": stage, "note": note, "visitDate": visit_date}


def saved_followups(store):
    """Return only explicit follow-ups, keeping the private database read-only."""
    saved = {}
    path = (Path(store.directory) / DATABASE).resolve()
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
            # First writer can have created the file but not yet committed its table.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='followups'").fetchone():
                for listing_id, stage, note, visit_date in db.execute(
                    "SELECT listing_id, stage, note, visit_date FROM followups"
                ):
                    saved[listing_id] = {"stage": stage, "note": note, "visitDate": visit_date}
    return saved


def with_followups(store, listings):
    """Enrich independent copies for the authenticated local UI only."""
    saved = saved_followups(store)
    return [
        {**row, "followup": saved.get(row["id"], {"stage": "new", "note": "", "visitDate": None})}
        for row in listings
    ]


def update_followup(store, listing_id, data):
    """Replace the complete follow-up. KeyError denotes an unknown listing."""
    item = _checked(data)
    path = Path(store.directory) / DATABASE
    # SQLite would otherwise use process-wide default create permissions.
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    with store.connection() as db:
        db.execute("ATTACH DATABASE ? AS private", (str(path),))
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM main.listings WHERE id=?", (listing_id,)).fetchone():
            raise KeyError(listing_id)
        db.execute("""
            CREATE TABLE IF NOT EXISTS private.followups (
                listing_id TEXT PRIMARY KEY, stage TEXT NOT NULL, note TEXT NOT NULL, visit_date TEXT
            )
        """)
        if item == {"stage": "new", "note": "", "visitDate": None}:
            db.execute("DELETE FROM private.followups WHERE listing_id=?", (listing_id,))
        else:
            db.execute("""
                INSERT INTO private.followups (listing_id, stage, note, visit_date) VALUES (?, ?, ?, ?)
                ON CONFLICT(listing_id) DO UPDATE SET
                    stage=excluded.stage, note=excluded.note, visit_date=excluded.visit_date
            """, (listing_id, item["stage"], item["note"], item["visitDate"]))
    return item
