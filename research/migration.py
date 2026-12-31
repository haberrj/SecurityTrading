"""Explicit, transactional, one-way copy. The old database remains untouched."""

import hashlib
import json
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path

from psycopg import sql
from psycopg.types.json import Jsonb

from .database import begin_batch, fingerprint, save_report, store_input
from .valuation import DEFAULT, DCFSettings


def import_sqlite(db, path, dry=False):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as old:
        old.execute("BEGIN")
        if old.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Legacy integrity check failed")
        names = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "reports" not in names:
            raise ValueError("Missing legacy reports")
        db.execute("SELECT pg_advisory_xact_lock(879111)")
        prev = db.execute("SELECT manifest FROM imports WHERE id=1").fetchone()
        manifest = {}
        tables = {
            "reports": "SELECT * FROM reports ORDER BY rowid",
            "quotes": "SELECT * FROM quotes ORDER BY rowid",
            "events": "SELECT * FROM events ORDER BY rowid",
            "preferences": "SELECT * FROM preferences ORDER BY rowid",
            "sources": "SELECT * FROM sources ORDER BY rowid",
        }
        for name in tables:
            if name in names:
                h = hashlib.sha256()
                count = 0
                for item in old.execute(tables[name]):
                    h.update(repr(item).encode())
                    count += 1
                manifest[name] = [count, h.hexdigest()]
        if prev:
            if manifest != prev[0]:
                raise ValueError("Legacy data changed after import")
            return manifest
        if db.execute("SELECT 1 FROM reports UNION SELECT 1 FROM batches LIMIT 1").fetchone():
            raise ValueError("Import requires empty shared market storage")
        for rid, week, started, session, data in old.execute("SELECT * FROM reports ORDER BY id"):
            report = json.loads(zlib.decompress(data))
            report.setdefault("assumptions", DEFAULT.model_dump())
            DCFSettings.model_validate(report["assumptions"])
            if (report["week"], report["started"], report["session"]) != (week, started, session):
                raise ValueError("Inconsistent report metadata")
            if dry:
                continue
            batch = begin_batch(db, "legacy-" + str(rid), started, session, "legacy")
            for n, row in enumerate(report["rows"]):
                # Preserve original history without manufacturing source timestamps.
                store_input(db, batch, n, row)
            save_report(db, report, batch, "legacy-" + str(rid), {}, legacy_id=rid)
            check = db.execute("SELECT data FROM reports WHERE id=%s", (rid,)).fetchone()[0]
            if fingerprint(json.loads(zlib.decompress(check))) != fingerprint(report):
                raise ValueError("Report verification failed")
        if not dry:
            for name in ("quotes", "preferences", "events", "sources"):
                if name in names:
                    for values in old.execute(tables[name]):
                        db.execute(
                            sql.SQL("INSERT INTO {} VALUES ({})").format(
                                sql.Identifier(name),
                                sql.SQL(",").join([sql.Placeholder()] * len(values)),
                            ),
                            values,
                        )
            db.execute(
                "SELECT setval(pg_get_serial_sequence('reports','id'),coalesce(max(id),1),count(*)>0) FROM reports"
            )
            db.execute("INSERT INTO imports VALUES(1,%s)", (Jsonb(manifest),))
        return manifest
