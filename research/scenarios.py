"""Private handles to deduplicated numeric calculations on immutable shared reports."""

import time

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.types.json import Jsonb

from .accounts import current, vault
from .database import MODEL, fingerprint, pack, unpack
from .platformkit import environment
from .valuation import DCFSettings
from .vault import uid

router = APIRouter()
TTL = 3600


def owner(t, request, response=None):
    account = current(t, request, required=environment() != "development")
    if account:
        return account["id"]
    guest = request.cookies.get("research_guest")
    if not guest and response is not None:
        guest = uid()
        response.set_cookie(
            "research_guest", guest, httponly=True, samesite="strict", max_age=86400
        )
    if not guest:
        return None
    return "guest-" + t.vault.lookup(guest)


def cache_key(report, settings):
    return fingerprint([MODEL, report, settings.model_dump()])


def cached(archive, report, settings):
    with archive.pool.connection() as db:
        row = db.execute(
            "SELECT data FROM scenarios WHERE key=%s AND state='ready' AND expires>%s",
            (cache_key(report, settings), int(time.time())),
        ).fetchone()
    return unpack(row[0]) if row else None


def enqueue(archive, report, settings):
    key = cache_key(report, settings)
    now = int(time.time())
    with archive.pool.connection() as db:
        db.execute("SELECT pg_advisory_xact_lock(879113)")
        row = db.execute(
            "SELECT state FROM scenarios WHERE key=%s AND expires>%s", (key, now)
        ).fetchone()
        if row:
            return key, row[0]
        if (
            db.execute(
                "SELECT count(*) FROM scenarios WHERE expires>%s", (now,)
            ).fetchone()[0]
            >= 128
        ):
            raise HTTPException(429, "Scenario capacity reached. Try again later.")
        inserted = db.execute(
            """INSERT INTO scenarios(key,report,settings,created,expires)
          VALUES(%s,%s,%s,%s,%s) ON CONFLICT(key) DO NOTHING RETURNING key""",
            (key, report, Jsonb(settings.model_dump()), now, now + TTL),
        ).fetchone()
        if not inserted:
            raise HTTPException(
                429, "Calculation expired. Retry after the worker cleanup."
            )
    return key, "queued"


def calculate(archive):
    """SKIP LOCKED permits several consumers. An expired worker cannot replace its successor."""
    now = int(time.time())
    token = uid()
    with archive.pool.connection() as db:
        db.execute("DELETE FROM scenarios WHERE expires<=%s", (now,))
        db.execute(
            "UPDATE scenarios SET state='failed' WHERE state='running' AND lease<=%s AND attempts>=3",
            (now,),
        )
        row = db.execute(
            """UPDATE scenarios SET lease=%s,token=%s,state='running',attempts=attempts+1
         WHERE key=(SELECT key FROM scenarios WHERE state IN ('queued','running') AND lease<=%s
          ORDER BY created LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING key,report,settings""",
            (now + 300, token, now),
        ).fetchone()
    if not row:
        return False
    key, rid, raw = row
    try:
        settings = DCFSettings.model_validate(raw)
        if key != cache_key(rid, settings):
            raise ValueError("Invalid calculation key")
        data = pack(archive.view(rid, settings))
        if len(data) > 32_000_000:
            raise ValueError("Scenario exceeds capacity")
    except Exception:
        with archive.pool.connection() as db:
            db.execute("UPDATE scenarios SET state='failed' WHERE token=%s", (token,))
        raise
    with archive.pool.connection() as db:
        db.execute(
            "UPDATE scenarios SET data=%s,state='ready',lease=0 WHERE token=%s AND lease>%s",
            (data, token, int(time.time())),
        )
    return True


@router.post("/api/v1/scenarios/{report_id}")
def submit(report_id: int, settings: DCFSettings, request: Request, response: Response):
    archive = request.app.state.service.archive
    with vault(request).tx() as t:
        identity = owner(t, request, response)
        t.limit("scenario-" + identity, 12, 60)
        if not hasattr(archive, "pool"):
            return {"state": "local"}
        with archive.pool.connection() as db:
            summary = db.execute(
                "SELECT assumptions FROM reports WHERE id=%s", (report_id,)
            ).fetchone()
            if not summary:
                raise HTTPException(404, "Select a published report.")
            if summary[0] == settings.model_dump():
                return {"state": "ready"}
            live = [x["key"] for _, _, x in t.items("scenario", identity)]
            if (
                live
                and db.execute(
                    "SELECT count(*) FROM scenarios WHERE key=ANY(%s) AND state IN ('queued','running')",
                    (live,),
                ).fetchone()[0]
                >= 3
            ):
                raise HTTPException(429, "Wait for your pending calculations.")
        key, state = enqueue(archive, report_id, settings)
        handle = t.put("scenario", identity, {"key": key}, ttl=TTL)
    return dict(job=handle, state=state)


@router.get("/api/v1/scenarios/{job}")
@router.delete("/api/v1/scenarios/{job}")
def status(job: str, request: Request):
    with vault(request).tx() as t:
        identity = owner(t, request)
        ref = t.get("scenario", job, identity) if identity else None
        if not ref:
            raise HTTPException(404, "Unknown or expired calculation.")
        if request.method == "DELETE":
            # Other users may still be waiting for this same numeric result.
            t.delete(identity, "scenario", job)
            return {"state": "canceled"}
    with request.app.state.service.archive.pool.connection() as db:
        row = db.execute(
            "SELECT state FROM scenarios WHERE key=%s AND expires>%s",
            (ref["key"], int(time.time())),
        ).fetchone()
    return {"state": row[0] if row else "expired"}
