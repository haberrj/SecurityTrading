"""Exchange calendar and feed access. Legacy SQLite claims support offline archives."""

import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from functools import lru_cache

from .archive import BERLIN, monday
from .feeds import FeedStore
from .market import NY
from .platformkit import retry_delay

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def calendar():
    import exchange_calendars

    return exchange_calendars.get_calendar("XNYS")


def session_bounds(day):
    market = calendar()
    label = day.isoformat()
    if not market.is_session(label):
        return None
    return (market.session_open(label).timestamp(), market.session_close(label).timestamp())


def next_market(now, minutes, grace=0):
    """First eligible tick after now, including early closes and holiday skips."""
    local = now.astimezone(NY)
    for delta in range(12):
        bounds = session_bounds(local.date() + timedelta(days=delta))
        if bounds:
            start, end = bounds
            candidate = max(now.timestamp() + 60 * minutes, start)
            if candidate <= end + 60 * grace:
                return datetime.fromtimestamp(candidate, BERLIN)
    raise RuntimeError("No market session")


def next_analysis(now):
    hourly = next_market(now, max(15, int(os.getenv("ANALYSIS_MINUTES", "60"))), 90)
    return min(monday(now) + timedelta(days=7), hourly)


class Jobs:
    def __init__(self, archive):
        self.archive = archive
        self.store = FeedStore(archive.path, getattr(archive, "pool", None))

    def claim(self, name, now, lease, manual=False):
        with closing(sqlite3.connect(self.store.path, timeout=10)) as db, db:
            db.execute("INSERT OR IGNORE INTO jobs(name) VALUES(?)", (name,))
            return bool(
                db.execute(
                    """UPDATE jobs SET started=?,lease=?,stage='fetching'
                WHERE name=? AND lease<=? AND (due<=? OR ?)""",
                    (now, now + lease, name, now, now, int(manual)),
                ).rowcount
            )

    def finish(self, name, due, error=None, cost=0):
        now = int(time.time())
        with closing(sqlite3.connect(self.store.path)) as db, db:
            if error:
                n = db.execute("SELECT attempts FROM jobs WHERE name=?", (name,)).fetchone()[0]
                due = now + retry_delay(n)
            db.execute(
                """UPDATE jobs SET lease=0,stage=?,error=?,due=?,attempts=?,
                cost=cost+?,success=CASE WHEN ? IS NULL THEN ? ELSE success END WHERE name=?""",
                (
                    "failed" if error else "idle",
                    error,
                    int(due),
                    n + 1 if error else 0,
                    cost,
                    error,
                    now,
                    name,
                ),
            )

    def latest(self):
        index = self.archive.index()
        return self.archive.read(index[0]["id"]) if index else None
