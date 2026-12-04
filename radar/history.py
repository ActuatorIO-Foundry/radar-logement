"""Private observation timeline. Profile reclassification never creates a market event."""
from __future__ import annotations

import json
import sqlite3

from .identity import normalize_url


def create_schema(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS listing_history (
            seq INTEGER PRIMARY KEY,
            listing_id TEXT NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
            verification TEXT NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS history_by_listing ON listing_history(listing_id, seq);
        CREATE INDEX IF NOT EXISTS history_by_verification ON listing_history(listing_id, verification, seq);
    """)


def record(db: sqlite3.Connection, row: dict, at: str | None, *, imported=False) -> dict | None:
    """Append observations in the transaction that materializes the listing."""
    from .discover import needs_price_recheck
    from .pipeline import all_urls
    from .store import encode

    listing_id = row["id"]
    verification = row.get("verification") or ("manual" if row.get("origin") == "manual" else "unverified")
    sources = sorted(all_urls(row))
    basis = row.get("priceBasis")
    price = row.get("listedPrice")
    if verification not in ("manual", "active") or needs_price_recheck(row) or type(price) not in (int, float):
        price = None
    snapshot = dict(at=at, url=row.get("url"), sources=sources, price=price,
                    priceBasis=basis if price is not None else None, verification=verification)
    previous = db.execute("SELECT payload FROM listing_history WHERE listing_id=? ORDER BY seq DESC LIMIT 1",
                          (listing_id,)).fetchone()
    previous = json.loads(previous[0]) if previous else None
    if previous and all(previous.get(k) == v for k, v in snapshot.items()):
        return None

    events = []
    if not previous:
        kind = "manual" if verification == "manual" else "observed" if imported else "firstSeen"
        events.append({"kind": kind})
    else:
        new_urls = {normalize_url(u) for u in sources} - {normalize_url(u) for u in previous["sources"]}
        if new_urls:
            events.append({"kind": "sourceAdded"})
        if verification in ("active", "unavailable"):
            last = db.execute("""SELECT payload FROM listing_history WHERE listing_id=?
                                 AND verification IN ('active', 'unavailable') ORDER BY seq DESC LIMIT 1""",
                              (listing_id,)).fetchone()
            last = json.loads(last[0]) if last else {}
            if verification == "unavailable" and last.get("verification") != verification:
                events.append({"kind": "unavailable"})
            elif verification == "active" and last.get("verification") == "unavailable":
                events.append({"kind": "available"})
            if price is not None and basis in ("CC", "HC"):
                quoted = db.execute("""SELECT payload FROM listing_history WHERE listing_id=? AND verification='active'
                                       ORDER BY seq DESC LIMIT 1""", (listing_id,)).fetchone()
                quoted = json.loads(quoted[0]) if quoted else {}
                before = quoted.get("price")
                if before is not None and basis == quoted.get("priceBasis") and price != before:
                    events.append({"kind": "priceDrop" if price < before else "priceRise", "previousPrice": before})
    if not events:
        events.append({"kind": "observed"})
    db.executemany("INSERT INTO listing_history(listing_id,verification,payload) VALUES(?,?,?)",
                   [(listing_id, verification, encode({**snapshot, **event})) for event in events])
    if events[-1]["kind"] == "observed" and previous:
        return None
    return {"kind": events[-1]["kind"], "at": at}
