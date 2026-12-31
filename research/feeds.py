"""Point-in-time data adapters. Only operators can configure upstream URLs."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, ConfigDict, Field

from .security import public_https_endpoint
from .vault import environment, secret

SYMBOL = r"^[A-Z0-9.^-]{1,20}$"
EVENTS = {
    "news",
    "filing",
    "release",
    "insider",
    "earnings",
    "dividend",
    "split",
    "merger",
    "delisting",
}
UTC = timezone.utc


def stamp(value):
    dt = datetime.fromisoformat(value)
    if not dt.tzinfo:
        raise ValueError("Missing timezone")
    return int(dt.timestamp())


def remote(url, headers=None, params=None, payload=None, timeout=None):
    public_https_endpoint(url)
    with httpx.stream(
        "POST" if payload is not None else "GET",
        url,
        params=params,
        json=payload,
        headers=headers,
        timeout=timeout or float(os.getenv("PROVIDER_TIMEOUT", "20")),
        trust_env=False,
        follow_redirects=False,
    ) as response:
        response.raise_for_status()
        result = bytearray()
        for block in response.iter_bytes():
            result.extend(block)
            if len(result) > 32_000_000:
                raise ValueError("Oversized feed")
    return bytes(result)


def provider(path, **params):
    root = os.getenv("MARKET_URL", "")
    if not root or os.getenv("DISPLAY_RIGHTS") != "1":
        raise RuntimeError("Configure an authorized market provider")
    return json.loads(
        remote(
            root.rstrip("/") + "/" + path,
            {"Authorization": "Bearer " + secret("MARKET_TOKEN")},
            params,
        )
    )


def listings(items):
    by_id = {}
    symbols = {}
    for item in items:
        sid = item["security_id"]
        symbol = item["symbol"]
        kind = item.get("instrument")
        if kind not in {"equity", "etf"} or item.get("listing_status", "active") != "active":
            continue
        if not sid or not re.fullmatch(SYMBOL, symbol):
            raise ValueError("Invalid security")
        if not re.fullmatch("[A-Z]{3}", item["currency"]):
            raise ValueError("Invalid currency")
        if symbol in symbols and symbols[symbol] != sid:
            raise ValueError("Use exchange-qualified symbols")
        symbols[symbol] = sid
        old = by_id.get(sid, {})
        if old and (old["currency"] != item["currency"] or old.get("asof") != item.get("asof")):
            raise ValueError("Incompatible overlapping listings")
        row = {**old, **item}
        row["market_source"] = "gateway"
        row["universes"] = sorted(set(old.get("universes", []) + item["universes"]))
        row.setdefault("issues", [])
        row.setdefault("cik", sid)
        row.setdefault("industry", kind)
        row.setdefault("sector", "Funds" if kind == "etf" else "Other")
        row["currency"] = item["currency"]
        by_id[sid] = row
    return list(by_id.values())


def licensed_screen(now, progress, on_row, fetch=provider):
    universes = os.getenv("UNIVERSES", "sp500,nasdaq")
    cursor = ""
    rows = []
    seen = set()
    cutoff = int(now.timestamp())
    for i in range(int(os.getenv("MARKET_MAX_PAGES", "100"))):
        page = fetch("screen", asof=now.isoformat(), universes=universes, cursor=cursor)
        if i == 0:
            session = page["session"]
        if page["session"] != session or session > now.date().isoformat():
            raise ValueError("Mixed or future session")
        for r in page["items"]:
            if (
                stamp(r["asof"]) > cutoff
                or any(d > session for d, _ in r.get("history", []))
                or (r.get("close_date") or "") > session
                or any(
                    (f.get("filed") or "") > now.date().isoformat() for f in r.get("filings", [])
                )
            ):
                raise ValueError("Future market input")
            rows.append(r)
        progress(len(rows), page["total"])
        cursor = page.get("next")
        if not cursor:
            break
        if cursor in seen:
            raise ValueError("Duplicate provider page")
        seen.add(cursor)
    else:
        raise ValueError("Market page budget exhausted")
    if len(rows) != page["total"]:
        raise ValueError("Incomplete market snapshot")
    eligible = listings(rows)
    if (now.date() - datetime.fromisoformat(session).date()).days > 5:
        raise ValueError("Stale session")
    priced = sum(r.get("close_date") == session and bool(r.get("price")) for r in eligible)
    if not eligible or priced < 0.8 * len(eligible):
        raise ValueError("Insufficient quote coverage")
    if page.get("benchmark"):
        eligible[0]["benchmark"] = page["benchmark"]
    for row in eligible:
        if on_row:
            on_row(row, session)
    return eligible, session


class Quote(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    symbol: str = Field(pattern=SYMBOL)
    security_id: str | None = None
    price: float = Field(gt=0)
    prior: float = Field(gt=0)
    currency: str = Field(pattern="^[A-Z]{3}$")
    asof: str
    session: str
    delay_minutes: int = Field(ge=0)


class _Postgres:
    """Adapt FeedStore's small, fixed SQL statements to psycopg."""

    def __init__(self, db):
        self.db = db
        self.row_factory = None

    def execute(self, statement, params=()):
        from psycopg.rows import dict_row

        cursor = self.db.cursor(row_factory=dict_row if self.row_factory else None)
        return cursor.execute(statement.replace("?", "%s"), params)


class FeedStore:
    @contextmanager
    def transaction(self):
        if self.pool:
            with self.pool.connection() as db:
                yield _Postgres(db)
        else:
            with closing(sqlite3.connect(self.path)) as db, db:
                yield db

    def __init__(self, path, pool=None):
        self.path = path
        self.pool = pool
        if pool:
            return
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS quotes(symbol TEXT PRIMARY KEY, ts INTEGER, payload TEXT);
            CREATE TABLE IF NOT EXISTS events(source TEXT, external_id TEXT, symbol TEXT,
               published INTEGER, retrieved INTEGER, payload TEXT, PRIMARY KEY(source,external_id,retrieved));
            CREATE INDEX IF NOT EXISTS event_lookup ON events(symbol,retrieved);
            CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, refreshed INTEGER,
              failure TEXT, count INTEGER, calls INTEGER, cost REAL);
            CREATE TABLE IF NOT EXISTS jobs(name TEXT PRIMARY KEY, started INTEGER DEFAULT 0,
               lease INTEGER DEFAULT 0, success INTEGER DEFAULT 0, due INTEGER DEFAULT 0,
               attempts INTEGER DEFAULT 0, error TEXT, stage TEXT, cost REAL DEFAULT 0);
            """)

    def update_quotes(self, quotes, now, provider="MARKET"):
        parsed = [Quote.model_validate(x) for x in quotes]
        if not parsed:
            raise ValueError("No quotes")
        with self.transaction() as db:
            for q in parsed:
                when = stamp(q.asof)
                if when > now:
                    raise ValueError("Future quote")
                if not q.delay_minutes and os.getenv("REALTIME_RIGHTS") != "1":
                    continue
                if self.pool:
                    previous = db.execute(
                        """SELECT payload FROM quote_versions WHERE symbol=?
                        AND observed=? AND provider=? ORDER BY retrieved DESC LIMIT 1""",
                        (q.symbol, when, provider),
                    ).fetchone()
                    if not previous or previous[0] != q.model_dump():
                        db.execute(
                            "INSERT INTO quote_versions VALUES (?,?,?,?,?::jsonb)",
                            (q.symbol, when, now, provider, q.model_dump_json()),
                        )
                db.execute(
                    """INSERT INTO quotes VALUES (?,?,?) ON CONFLICT(symbol) DO UPDATE SET
                    ts=excluded.ts,payload=excluded.payload WHERE excluded.ts>=quotes.ts""",
                    (q.symbol, when, q.model_dump_json()),
                )

    def quotes(self, now=None):
        asof = now is not None
        now = now if asof else int(time.time())
        with self.transaction() as db:
            out = {}
            rows = (
                db.execute(
                    """SELECT DISTINCT ON (symbol) symbol, observed, payload
                  FROM quote_versions WHERE observed<=? AND retrieved<=?
                  ORDER BY symbol,observed DESC,retrieved DESC""",
                    (now, now),
                )
                if self.pool and asof
                else db.execute("SELECT * FROM quotes WHERE ts<=?", (now,))
            )
            for sym, ts, data in rows:
                q = data if isinstance(data, dict) else json.loads(data)
                stale = now - ts > (q["delay_minutes"] + 20) * 60
                label = (
                    "stale"
                    if stale
                    else f"{q['delay_minutes']} min delayed"
                    if q["delay_minutes"]
                    else "real time"
                )
                out[sym] = dict(q, change=q["price"] / q["prior"] - 1, status=label)
            return out

    def ingest(self, source, items, now):
        changes = 0
        with self.transaction() as db:
            for item in items:
                symbol = item["symbol"]
                published = stamp(item["published"])
                if (
                    not re.fullmatch(SYMBOL, symbol)
                    or item["kind"] not in EVENTS
                    or published > now
                ):
                    continue
                if urlsplit(item["url"]).scheme != "https":
                    continue
                key = str(item["id"]) + "@" + symbol
                if item.get("date"):
                    datetime.fromisoformat(item["date"])
                item = dict(item, summary=event_summary(item))
                body = json.dumps(item, sort_keys=True, allow_nan=False)
                prev = db.execute(
                    """SELECT payload FROM events WHERE source=? AND external_id=?
                    ORDER BY retrieved DESC LIMIT 1""",
                    (source, key),
                ).fetchone()
                if prev and prev[0] == body:
                    continue
                if prev:
                    prior = db.execute(
                        "SELECT max(retrieved) FROM events WHERE source=? AND external_id=?",
                        (source, key),
                    ).fetchone()[0]
                    if prior >= now:
                        raise ValueError("Conflicting simultaneous revisions")
                db.execute(
                    "INSERT INTO events VALUES(?,?,?,?,?,?)",
                    (source, key, symbol, published, now, body),
                )
                changes += 1
        return changes

    def source(self, name, fetch, cost=0):
        error = None
        count = 0
        try:
            count = self.ingest(name, fetch(), int(time.time()))
        except Exception as exc:
            error = type(exc).__name__
        with self.transaction() as db:
            db.execute(
                """INSERT INTO sources VALUES (?,?,?,?,1,?) ON CONFLICT(name)
              DO UPDATE SET refreshed=CASE WHEN excluded.failure IS NULL THEN excluded.refreshed ELSE sources.refreshed END,
              failure=excluded.failure,count=excluded.count,calls=sources.calls+1,cost=sources.cost+excluded.cost""",
                (name, 0 if error else int(time.time()), error, count, cost),
            )
        return error

    def providers(self):
        with self.transaction() as db:
            db.row_factory = sqlite3.Row
            data = [dict(row) for row in db.execute("SELECT * FROM sources")]
            if self.pool:
                data.extend(
                    dict(row)
                    for row in db.execute("""SELECT provider AS name,last_success AS refreshed,
                last_error AS failure,
                CASE WHEN day=floor(extract(epoch from now()) / 86400) THEN calls ELSE 0 END AS calls,
                daily_limit,blocked,cost,failures AS count,last_failure,fallback_reason FROM budgets ORDER BY provider""")
                )
                for item in data:
                    if item.get("daily_limit"):
                        item["remaining"] = max(0, item["daily_limit"] - item["calls"])
            return data

    def history(self, asof=None, symbol=None):
        when = int(time.time()) if asof is None else asof
        with self.transaction() as db:
            result = {}
            for source, key, ts, body in db.execute(
                """SELECT source,external_id,retrieved,payload
                FROM events WHERE retrieved<=? AND published<=? AND (CAST(? AS TEXT) IS NULL OR symbol=?)
                ORDER BY retrieved DESC""",
                (when, when, symbol, symbol),
            ):
                if (source, key) not in result:
                    result[source, key] = dict(json.loads(body), source=source, retrieved=ts)
            return sorted(result.values(), key=lambda x: stamp(x["published"]), reverse=True)

    def recent_runs(self):
        if not self.pool:
            return []
        with self.transaction() as db:
            db.row_factory = sqlite3.Row
            return list(
                db.execute(
                    """SELECT token AS run_id,name,started,finished,outcome, detail,coalesce(finished,extract(epoch from now())::bigint)-started AS duration FROM job_history ORDER BY started DESC LIMIT 50"""
                )
            )

    def jobs(self):
        with self.transaction() as db:
            db.row_factory = sqlite3.Row
            return {r["name"]: dict(r) for r in db.execute("SELECT * FROM jobs")}


def event_summary(item):
    """Source-bound summaries are regenerated on every correction without model calls."""
    data = [item["symbol"], item["kind"], item.get("date", item["published"][:10])]
    for field in (
        "amount",
        "currency",
        "ratio",
        "settlement",
        "successor",
        "transaction",
        "quantity",
        "price",
    ):
        if item.get(field) is not None:
            data.append(f"{field} {item[field]}")
    if item.get("cancelled"):
        data.append("withdrawn")
    return " · ".join(data)


def rss(payload, symbol, kind):
    from email.utils import parsedate_to_datetime

    root = fromstring(payload)
    for item in root.findall(".//item"):
        link = item.findtext("link")
        date = item.findtext("pubDate")
        if link and date:
            yield dict(
                id=item.findtext("guid") or link,
                symbol=symbol,
                kind=kind,
                title=item.findtext("title", "")[:500],
                url=link,
                published=parsedate_to_datetime(date).isoformat(),
            )


def sec_events(submission, symbol):
    cik = int(submission["cik"])
    recent = submission["filings"]["recent"]
    for i, num in enumerate(recent["accessionNumber"][:30]):
        form = recent["form"][i]
        yield dict(
            id=num,
            symbol=symbol,
            kind="insider" if form.split("/")[0] in ("3", "4", "5") else "filing",
            title=f"{form} · {recent['primaryDocDescription'][i]}",
            published=recent["acceptanceDateTime"][i],
            url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{num.replace('-', '')}/{recent['primaryDocument'][i]}",
        )


def ownership(payload, filing):
    root = fromstring(payload)
    issuer = root.findtext("issuer/issuerTradingSymbol", "").upper().replace("-", ".")
    if issuer != filing["symbol"]:
        return
    for i, tx in enumerate(root.findall(".//nonDerivativeTransaction")):
        day = tx.findtext("transactionDate/value")
        code = tx.findtext("transactionCoding/transactionCode")
        shares = tx.findtext("transactionAmounts/transactionShares/value")
        if not day or not code or not shares:
            continue
        yield dict(
            filing,
            id=f"{filing['id']}-{i}",
            date=day,
            transaction=code,
            quantity=shares,
            price=tx.findtext("transactionAmounts/transactionPricePerShare/value"),
        )


def insider_batch(store, client, now):
    """Fetch a bounded batch of newly indexed, non-derivative Form 4 transactions."""
    events = store.history(now)
    known = {e["url"] for e in events if e["source"] == "Ownership"}
    limit = int(os.getenv("OWNERSHIP_BATCH", "5"))
    for e in events:
        if limit <= 0:
            break
        if (
            e["source"] != "EDGAR"
            or e["kind"] != "insider"
            or e["url"] in known
            or not e["title"].startswith("4")
        ):
            continue
        url = re.sub(r"/xsl[^/]+/", "/", e["url"])
        if not re.fullmatch(r"https://www\.sec\.gov/Archives/edgar/data/\d+/\d+/[\w.-]+\.xml", url):
            continue
        limit -= 1
        yield from ownership(client.get(url), e)


def updates(store, report, fetch=provider, client=None):
    now = int(time.time())
    failures = []
    if os.getenv("MARKET_URL"):
        last = store.jobs().get("events", {}).get("success", 0)
        failures.append(
            store.source(
                "licensed",
                lambda: fetch("events", since=max(0, last - 600))["items"],
                float(os.getenv("EVENT_CALL_USD", "0")),
            )
        )
    for source, config in json.loads(os.getenv("RSS_FEEDS", "{}")).items():
        failures.append(
            store.source(
                source,
                lambda: rss(remote(config["url"]), config["symbol"], config["kind"]),
                float(config.get("cost", 0)),
            )
        )
    if report and os.getenv("SEC_EVENTS", "1" if environment() == "development" else "0") == "1":
        from .network import HTTP

        client = client or HTTP()
        rows = [r for r in report["rows"] if str(r["cik"]).isdigit()]
        count = min(len(rows), int(os.getenv("SEC_BATCH", "30")))
        if count:
            start = (now // 900 * count) % len(rows)
            for row in (rows + rows)[start : start + count]:
                cik = str(row["cik"]).zfill(10)
                failures.append(
                    store.source(
                        "EDGAR",
                        lambda: sec_events(
                            json.loads(
                                client.get(f"https://data.sec.gov/submissions/CIK{cik}.json")
                            ),
                            row["symbol"],
                        ),
                    )
                )
            failures.append(
                store.source("Ownership", lambda: insider_batch(store, client, int(time.time())))
            )
    with store.transaction() as db:
        db.execute(
            "DELETE FROM events WHERE retrieved<?",
            (now - int(os.getenv("EVENT_RETENTION_DAYS", "365")) * 86400,),
        )
    if any(failures):
        raise ValueError("Event source outage")


def marks(report, quotes):
    """Refresh comparisons only. The report's classifications remain immutable."""
    if not report:
        return {}
    results = {}
    for r in report["rows"]:
        quote = quotes.get(r["symbol"])
        if (
            not quote
            or quote["currency"] != r.get("currency", "USD")
            or quote.get("security_id")
            and quote["security_id"] != r.get("security_id")
        ):
            continue
        model = r["dcf"]
        fair = model["base"]["fair"] if model else None
        price = quote["price"]
        results[r["symbol"]] = dict(
            quote,
            upside=fair / price - 1 if fair else None,
            margin=1 - price / fair if fair else None,
            valuation_at=report["started"],
        )
    return results
