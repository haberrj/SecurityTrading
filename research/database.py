"""Shared research database. Account records always use the separate Vault."""

import json
import os
import zlib
from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .analytics import security
from .archive import Archive
from .platformkit import digest, environment, secret
from .valuation import DEFAULT, DCFSettings

MODEL = "earnings-cashflow-v1"


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")))


def pack(value):
    return zlib.compress(json.dumps(value, allow_nan=False, separators=(",", ":")).encode(), 2)


def unpack(value):
    return json.loads(zlib.decompress(value))


@lru_cache(maxsize=4)
def pool(url):
    if environment() != "development" and conninfo_to_dict(url).get("sslmode") != "verify-full":
        raise RuntimeError("Research PostgreSQL requires verified TLS")
    return ConnectionPool(
        url,
        open=True,
        min_size=1,
        max_size=int(os.getenv("RESEARCH_POOL_SIZE", "8")),
        timeout=10,
        kwargs={"connect_timeout": 5},
        check=ConnectionPool.check_connection,
    )


def migrate(db):
    db.execute("SELECT pg_advisory_xact_lock(879111)")
    db.execute(Path(__file__).with_name("schema.sql").read_text())
    db.execute(
        "INSERT INTO research_schema VALUES (1,%s) ON CONFLICT DO NOTHING",
        (environment(),),
    )
    if db.execute("SELECT * FROM research_schema").fetchall() != [(1, environment())]:
        raise RuntimeError("Incompatible schema or environment")


def open_archive():
    path = os.getenv("RESEARCH_DB", "data/research.sqlite3")
    url = secret("RESEARCH_DATABASE_URL")
    if url:
        return Market(path, url)
    if environment() != "development":
        raise RuntimeError("Configure RESEARCH_DATABASE_URL_FILE")
    return Archive(path)


class Market(Archive):
    def __init__(self, path, url):
        self.path = Path(path)
        self.pool = pool(url)
        with self.pool.connection() as db:
            if db.execute("SELECT * FROM research_schema").fetchall() != [(1, environment())]:
                raise RuntimeError("Run research migration for this environment")

    def index(self):
        with self.pool.connection() as db:
            return (
                db.cursor(row_factory=dict_row)
                .execute("SELECT id,week,started,session,published FROM reports ORDER BY id DESC")
                .fetchall()
            )

    def defaults(self):
        with self.pool.connection() as db:
            row = db.execute("SELECT value FROM preferences WHERE name='dcf'").fetchone()
        return DCFSettings.model_validate_json(row[0]) if row else DEFAULT

    def save_defaults(self, settings):
        raise PermissionError("System defaults are operator managed")

    def read(self, report_id):
        with self.pool.connection() as db:
            row = db.execute("SELECT data FROM reports WHERE id=%s", (report_id,)).fetchone()
        if row:
            result = unpack(row[0])
            result.setdefault("assumptions", DEFAULT.model_dump())
            return dict(result, id=report_id)

    def prior(self, week):
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT id FROM reports WHERE week < %s ORDER BY id DESC LIMIT 1",
                (week,),
            ).fetchone()
        return self.read(row[0]) if row else None

    def publish(self, *args, **kwargs):
        raise PermissionError("Use the analysis worker")

    def detail(self, report_id, symbol, settings=None):
        # Only the selected row and its prior-week comparison are needed.
        from .report import note
        from .valuation import revalue

        with self.pool.connection() as db:
            found = db.execute(
                """SELECT r.started,r.session,v.payload,r.assumptions
                FROM valuations v JOIN reports r ON r.id=v.report
                WHERE v.report=%s AND v.symbol=%s""",
                (report_id, symbol),
            ).fetchone()
        if not found:
            return None
        started, session, row, assumptions = found
        if settings and settings.model_dump() != assumptions:
            original = row
            row = revalue(original, settings)
            row["note"] = note(row, settings)
            assumptions = settings.model_dump()
            if original.get("previous"):
                # Prior picks depend on the complete ranking under the same settings.
                from .scenarios import cached

                scenario = cached(self, report_id, settings)
                if scenario:
                    row = next(item for item in scenario["rows"] if item["symbol"] == symbol)
        return dict(row, retrieved=started, session=session, assumptions=assumptions)

    def as_of(self, sid, cutoff):
        # A report becomes knowable at publication, even for an earlier close.
        if cutoff.tzinfo is None:
            raise ValueError("An offset-aware cutoff is required")
        with self.pool.connection() as db:
            row = db.execute(
                """SELECT r.id,v.payload FROM reports r JOIN valuations v ON v.report=r.id WHERE v.sid=%s AND r.published<=%s ORDER BY r.published DESC,r.id DESC LIMIT 1""",
                (sid, cutoff),
            ).fetchone()
        return dict(report=row[0], security=row[1]) if row else None

    def summary(self):
        with self.pool.connection() as db:
            return db.execute("""SELECT b.id,b.session,b.started,count(i.sid) FROM batches b
                LEFT JOIN inputs i ON i.batch=b.id WHERE b.id=(SELECT max(id) FROM batches)
                GROUP BY b.id""").fetchone()

    def preview(self):
        with self.pool.connection() as db:
            batch = db.execute(
                "SELECT id,session,started FROM batches ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not batch:
                return None
            # Provisional rows have no valuations, rankings, or unverified shortlist.
            rows = [
                dict(
                    r,
                    action="Review",
                    issues=r.get("issues", []) + ["Pending analysis"],
                    cautions=[],
                    dcf=None,
                    legacy=None,
                    note={
                        "hypothesis": "Pending analysis",
                        "evidence": "Source checks are in progress.",
                        "test": "Check the published report.",
                        "plan": "No ranking available yet.",
                    },
                )
                for (r,) in db.execute(
                    "SELECT payload FROM inputs WHERE batch=%s ORDER BY ordinal LIMIT 500",
                    (batch[0],),
                )
            ]
        if rows:
            return dict(
                id=0,
                provisional=True,
                session=batch[1],
                started=batch[2],
                rows=rows,
                picks=[],
                counts={"Review": len(rows)},
                modeled=0,
                assumptions=DEFAULT.model_dump(),
                priced=sum(r.get("close_date") == batch[1] for r in rows),
                issuers=len({r.get("cik") for r in rows}),
                prior_picks=[],
                previous_session=None,
            )


def begin_batch(db, token, started, session, source):
    return db.execute(
        "INSERT INTO batches(token,started,session,source) VALUES(%s,%s,%s,%s) RETURNING id",
        (token, started, session, source),
    ).fetchone()[0]


def store_input(db, batch, ordinal, r):
    basis = {k: v for k, v in r.items() if k not in ("source_times", "source_versions")}
    db.execute(
        """INSERT INTO inputs(batch,sid,symbol,issuer,currency,exchange,universes,close_date,
       price,financial_date,eps,dividend,payload,fingerprint,ordinal)
       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            batch,
            security(r),
            r["symbol"],
            r.get("cik"),
            r.get("currency", "USD"),
            r.get("exchange"),
            r.get("universes", ["sp500"]),
            r.get("close_date"),
            r.get("price"),
            r.get("financial_date"),
            r.get("eps"),
            r.get("dividend"),
            Jsonb(r),
            fingerprint(basis),
            ordinal,
        ),
    )


def save_report(db, report, batch, key, hashes, legacy_id=None):
    """Call inside the same transaction that checks the publication fence."""
    args = (
        report["week"],
        report["started"],
        report["session"],
        pack(report),
        batch,
        "legacy" if legacy_id is not None else MODEL,
        key,
        Jsonb(report["assumptions"]),
        report.get("published", report["started"]),
    )
    if legacy_id is None:
        rid = db.execute(
            """INSERT INTO reports(week,started,session,data,batch,model,fingerprint,assumptions,published)
         VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            args,
        ).fetchone()[0]
    else:
        db.execute("INSERT INTO reports VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", (legacy_id, *args))
        rid = legacy_id
    with db.cursor() as cur:
        cur.executemany(
            "INSERT INTO valuations VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [
                (
                    rid,
                    security(r),
                    r["symbol"],
                    r.get("sector"),
                    r["action"],
                    r["dcf"]["base"]["fair"] if r.get("dcf") else None,
                    r.get("entry"),
                    r.get("score"),
                    hashes.get(security(r)),
                    Jsonb(r),
                )
                for r in report["rows"]
            ],
        )
    return rid
