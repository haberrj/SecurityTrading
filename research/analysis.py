"""Pure valuation on sealed snapshots. Worker never contacts financial providers."""

import time
from datetime import datetime

from .archive import BERLIN, monday
from .database import MODEL, fingerprint, save_report
from .report import build
from .valuation import analyze


def analyze_batch(archive, run, now=None):
    simulated = now
    now = now or datetime.now(BERLIN)
    settings = archive.defaults()
    with archive.pool.connection() as db:
        batch = db.execute("""SELECT id,session,started,fingerprint,coverage,source FROM batches
          WHERE complete AND source!='legacy' ORDER BY id DESC LIMIT 1""").fetchone()
        if not batch:
            return time.time() + 10
        bid, session, started, version, coverage, source = batch
        if (now.date() - datetime.fromisoformat(session).date()).days > (
            4 if source == "private" else 5
        ):
            return time.time() + 60
        week = monday(datetime.fromisoformat(started)).date().isoformat()
        key = fingerprint([week, version, MODEL, settings.model_dump()])
        last = db.execute(
            "SELECT id,session,batch,model,fingerprint,assumptions FROM reports ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last and (
            last[4] == fingerprint([key, last[2]])
            or (last[2] and last[2] > bid)
            or session < last[1]
        ):
            return time.time() + 15
        records = db.execute(
            "SELECT sid,payload,fingerprint FROM inputs WHERE batch=%s ORDER BY ordinal", (bid,)
        ).fetchall()
        if not records or len(records) != coverage["securities"]:
            raise ValueError("Invalid input manifest")
        if fingerprint([session, source, sorted((s, h) for s, _, h in records)]) != version:
            raise ValueError("Inconsistent input versions")
        # Re-evaluate the coverage gates independently before any publication.
        total = len(records)
        if (
            sum(r.get("close_date") == session and bool(r.get("price")) for _, r, _ in records)
            < 0.8 * total
        ):
            raise ValueError("Insufficient price coverage")
        if source == "private" and (
            sum("eps" in r for _, r, _ in records) < 0.65 * total
            or sum("financials" in r for _, r, _ in records) < 0.6 * total
        ):
            raise ValueError("Insufficient statement or estimate coverage")
        previous = {}
        if last and last[1] == session and last[3] == MODEL and last[5] == settings.model_dump():
            previous = {
                sid: (h, r)
                for sid, h, r in db.execute(
                    "SELECT sid,input_hash,payload FROM valuations WHERE report=%s", (last[0],)
                )
            }
    rows = []
    hashes = {}
    changed = 0
    run.progress(0, len(records))
    for sid, raw, h in records:
        hashes[sid] = h
        old_hash, stored = previous.get(sid, (None, None))
        if old_hash == h:
            value = {
                k: v
                for k, v in stored.items()
                if k not in ("previous", "note", "score", "source_times", "source_versions")
            }
            for k in ("source_times", "source_versions"):
                if k in raw:
                    value[k] = raw[k]
        else:
            value = analyze(raw, session, settings)
            changed += 1
        rows.append(value)
        run.progress(len(rows), len(records), len(rows))
    run.stats.update(unit="securities", changed=changed, reused=len(rows) - changed)
    report = build(rows, session, archive.prior(week), settings, prepared=True)
    report.update(
        started=started,
        week=week,
        version=3,
        model=MODEL,
        coverage=coverage,
        published=(simulated or datetime.now(BERLIN)).isoformat(),
        benchmark=next((r["benchmark"] for r in rows if r.get("benchmark")), None),
    )
    with archive.pool.connection() as db:
        run.check(db)
        db.execute("SELECT pg_advisory_xact_lock(879112)")
        latest = db.execute(
            "SELECT max(id) FROM batches WHERE complete AND source!='legacy'"
        ).fetchone()[0]
        if latest == bid:
            save_report(db, report, bid, fingerprint([key, bid]), hashes)
    return time.time() + 15
