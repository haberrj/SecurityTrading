"""Independent, bounded work loops. Leases and retry times survive process restarts."""

import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from functools import lru_cache

from .archive import BERLIN, monday
from .feeds import FeedStore, provider, updates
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
        self.store = FeedStore(archive.path)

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

    def stage(self, name, stage):
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute(
                "UPDATE jobs SET stage=?, lease=? WHERE name=?",
                (stage, int(time.time()) + 600, name),
            )

    def work(self, name, task, stop, period):
        while not stop.is_set():
            now = int(time.time())
            try:
                if self.claim(name, now, 600):
                    try:
                        task()
                        due = period() if callable(period) else time.time() + period
                        self.finish(name, due)
                    except Exception as exc:
                        log.warning("worker=%s failure=%s", name, type(exc).__name__)
                        self.finish(name, 0, type(exc).__name__)
            except Exception as exc:
                log.error("scheduler=%s failure=%s", name, type(exc).__name__)
            stop.wait(10)

    def latest(self):
        index = self.archive.index()
        return self.archive.read(index[0]["id"]) if index else None

    def prices(self):
        now = datetime.now(NY)
        bounds = session_bounds(now.date())
        if not bounds or not bounds[0] <= now.timestamp() <= bounds[1] + 1800:
            return
        feed = provider("quotes", universes=os.getenv("UNIVERSES", "sp500,nasdaq"))
        self.store.update_quotes(feed["items"], int(time.time()))

    def tasks(self, vault):
        from .delivery import alerts, deliver

        yield "delivery", lambda: deliver(vault), 30
        yield "alerts", lambda: alerts(vault, self.latest(), self.store), 300
        if os.getenv("MARKET_URL"):
            yield (
                "quotes",
                self.prices,
                lambda: next_market(
                    datetime.now(NY), max(15, int(os.getenv("QUOTE_MINUTES", "15"))), 30
                ).timestamp(),
            )
        if os.getenv("ENABLE_EVENTS") == "1":
            yield (
                "events",
                lambda: updates(self.store, self.latest()),
                max(300, int(os.getenv("EVENT_SECONDS", "900"))),
            )
