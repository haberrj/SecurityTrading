"""Providers are reached only through scheduled ingestion tasks."""

import os
import time
from datetime import datetime

from psycopg.types.json import Jsonb

from .archive import BERLIN
from .collect import collect
from .database import begin_batch, fingerprint, store_input
from .feeds import licensed_screen, updates
from .jobs import next_analysis, next_market, session_bounds
from .market import NY
from .platformkit import environment
from .watchdog import Checkpoints, Watchdog


def ingest(archive, run, now=None):
    now = now or datetime.now(BERLIN)
    watch = Watchdog(archive.pool)
    source = "private"
    batch = None
    available = 0
    totals = dict(prices=0, estimates=0, filings=0)
    run.stats.update(unit="source requests", floors=[0.8, 0.65, 0.60])

    def progress(done, total):
        run.progress(done, total, available)

    def row(value, session):
        nonlocal batch, available
        with archive.pool.connection() as db:
            run.check(db)
            if batch is None:
                batch = begin_batch(db, run.token, now.isoformat(), session, source)
            store_input(db, batch, available, value)
        available += 1
        totals["prices"] += int(value.get("close_date") == session and bool(value.get("price")))
        totals["estimates"] += int("eps" in value)
        totals["filings"] += int("financials" in value)
        run.stats.update(**totals, securities=available)

    if os.getenv("MARKET_URL"):
        run.stats.update(unit="listings", floors=[0.8, None, None])

        def gateway(fetch, name):
            rows, session = licensed_screen(now, progress, None, fetch)
            return rows, session, name

        rows, session, source = watch.gateway("screen", gateway)
        for value in rows:
            row(value, session)
        progress(len(rows), len(rows))
    else:
        if environment() != "development":
            raise RuntimeError("Authorized market feed required")
        client = Checkpoints(watch)
        latest = archive.index()
        if latest:
            client.picks = set(archive.read(latest[0]["id"])["picks"])
        rows, session = collect(now, progress, client, row)
        run.stats["network_calls"] = client.network_calls
    with archive.pool.connection() as db:
        run.check(db)
        hashes = db.execute(
            "SELECT sid,fingerprint FROM inputs WHERE batch=%s ORDER BY sid", (batch,)
        ).fetchall()
        if len(hashes) != len(rows) or not hashes:
            raise ValueError("Incomplete batch")
        key = fingerprint([session, source, sorted(hashes)])
        db.execute("SELECT pg_advisory_xact_lock(879112)")
        db.execute(
            """UPDATE batches SET complete=true,coverage=%s,fingerprint=%s WHERE id=%s""",
            (Jsonb(run.stats), key, batch),
        )
        # Never delete a version referenced by a published report.
        db.execute(
            """DELETE FROM batches b WHERE b.id<%s AND b.started::timestamptz < now()-interval '2 days'
          AND NOT EXISTS(SELECT 1 FROM reports WHERE batch=b.id)""",
            (batch,),
        )
    due = next_analysis(datetime.now(BERLIN)).timestamp()
    if source == "private":
        with archive.pool.connection() as db:
            retry = db.execute(
                "SELECT min(retry) FROM failures WHERE retry>%s", (int(time.time()),)
            ).fetchone()[0]
        if retry:
            due = min(due, retry)
    return due


def quotes(service, run):
    now = datetime.now(NY)
    bounds = session_bounds(now.date())
    if bounds and bounds[0] <= now.timestamp() <= bounds[1] + 1800:

        def refresh(fetch, name):
            feed = fetch("quotes", universes=os.getenv("UNIVERSES", "sp500,nasdaq"))
            service.jobs.store.update_quotes(feed["items"], int(time.time()), name)

        Watchdog(run.pool).gateway("quotes", refresh)
    return next_market(now, max(15, int(os.getenv("QUOTE_MINUTES", "15"))), 30).timestamp()


def events(service, run):
    watch = Watchdog(run.pool)

    def fetch(path, **params):
        return watch.gateway(path, lambda provider, name: provider(path, **params))

    updates(service.jobs.store, service.jobs.latest(), fetch, Checkpoints(watch))
    return time.time() + max(300, int(os.getenv("EVENT_SECONDS", "900")))
