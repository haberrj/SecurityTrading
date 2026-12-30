"""Point-in-time data adapters. Only operators can configure upstream URLs."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, ConfigDict, Field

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


def remote(url, headers=None, params=None, payload=None):
    target = urlsplit(url)
    if target.scheme != "https" or not target.netloc or target.username or target.password:
        raise ValueError("HTTPS provider endpoint required")
    with httpx.stream(
        "POST" if payload is not None else "GET",
        url,
        params=params,
        json=payload,
        headers=headers,
        timeout=float(os.getenv("PROVIDER_TIMEOUT", "20")),
        trust_env=False,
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
        if kind not in {"equity", "etf"}:
            continue
        if not sid or not re.fullmatch(SYMBOL, symbol):
            raise ValueError("Invalid security")
        if not re.fullmatch("[A-Z]{3}", item["currency"]):
            raise ValueError("Invalid currency")
        if symbol in symbols and symbols[symbol] != sid:
            raise ValueError("Use exchange-qualified symbols")
        symbols[symbol] = sid
        old = by_id.get(sid, {})
        row = {**old, **item}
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
            if stamp(r["asof"]) > cutoff or any(d > session for d, _ in r.get("history", [])):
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
    price: float = Field(gt=0)
    prior: float = Field(gt=0)
    currency: str = Field(pattern="^[A-Z]{3}$")
    asof: str
    session: str
    delay_minutes: int = Field(ge=0)


class FeedStore:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS quotes(symbol TEXT PRIMARY KEY, ts INTEGER, payload TEXT);
            CREATE TABLE IF NOT EXISTS events(source TEXT, external_id TEXT, symbol TEXT,
               published INTEGER, retrieved INTEGER, payload TEXT, PRIMARY KEY(source,external_id,retrieved));
            CREATE INDEX IF NOT EXISTS event_lookup ON events(symbol,retrieved);
            CREATE TABLE IF NOT EXISTS jobs(name TEXT PRIMARY KEY, started INTEGER DEFAULT 0,
               lease INTEGER DEFAULT 0, success INTEGER DEFAULT 0, due INTEGER DEFAULT 0,
               attempts INTEGER DEFAULT 0, error TEXT, stage TEXT, cost REAL DEFAULT 0);
            """)

    def update_quotes(self, quotes, now):
        parsed = [Quote.model_validate(x) for x in quotes]
        if not parsed:
            raise ValueError("No quotes")
        with closing(sqlite3.connect(self.path)) as db, db:
            for q in parsed:
                when = stamp(q.asof)
                if when > now:
                    raise ValueError("Future quote")
                if not q.delay_minutes and os.getenv("REALTIME_RIGHTS") != "1":
                    continue
                db.execute(
                    """INSERT INTO quotes VALUES (?,?,?) ON CONFLICT(symbol) DO UPDATE SET
                    ts=excluded.ts,payload=excluded.payload WHERE excluded.ts>=quotes.ts""",
                    (q.symbol, when, q.model_dump_json()),
                )

    def quotes(self, now=None):
        now = now or int(time.time())
        with closing(sqlite3.connect(self.path)) as db:
            out = {}
            for sym, ts, data in db.execute("SELECT * FROM quotes"):
                q = json.loads(data)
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
        with closing(sqlite3.connect(self.path)) as db, db:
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
                body = json.dumps(item, sort_keys=True, allow_nan=False)
                prev = db.execute(
                    """SELECT payload FROM events WHERE source=? AND external_id=?
                    ORDER BY retrieved DESC LIMIT 1""",
                    (source, key),
                ).fetchone()
                if prev and prev[0] == body:
                    continue
                db.execute(
                    "INSERT INTO events VALUES(?,?,?,?,?,?)",
                    (source, key, symbol, published, now, body),
                )
                changes += 1
        return changes

    def history(self, asof=None, symbol=None):
        when = int(time.time()) if asof is None else asof
        with closing(sqlite3.connect(self.path)) as db:
            result = {}
            for source, key, ts, body in db.execute(
                """SELECT source,external_id,retrieved,payload
                FROM events WHERE retrieved<=? AND published<=? AND (? IS NULL OR symbol=?)
                ORDER BY retrieved DESC""",
                (when, when, symbol, symbol),
            ):
                if (source, key) not in result:
                    result[source, key] = dict(json.loads(body), source=source, retrieved=ts)
            return sorted(result.values(), key=lambda x: stamp(x["published"]), reverse=True)

    def jobs(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return {r["name"]: dict(r) for r in db.execute("SELECT * FROM jobs")}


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


def updates(store, report):
    now = int(time.time())
    if os.getenv("MARKET_URL"):
        last = store.jobs().get("events", {}).get("success", 0)
        store.ingest("licensed", provider("events", since=max(0, last - 600))["items"], now)
    for source, config in json.loads(os.getenv("RSS_FEEDS", "{}")).items():
        store.ingest(source, rss(remote(config["url"]), config["symbol"], config["kind"]), now)
    if report and os.getenv("SEC_EVENTS", "1" if environment() == "development" else "0") == "1":
        from .network import HTTP

        client = HTTP()
        rows = [r for r in report["rows"] if str(r["cik"]).isdigit()]
        count = min(len(rows), int(os.getenv("SEC_BATCH", "30")))
        if count:
            start = (now // 900 * count) % len(rows)
            for row in (rows + rows)[start : start + count]:
                cik = str(row["cik"]).zfill(10)
                data = json.loads(client.get(f"https://data.sec.gov/submissions/CIK{cik}.json"))
                store.ingest("EDGAR", sec_events(data, row["symbol"]), int(time.time()))


def marks(report, quotes):
    """Refresh comparisons only. The report's classifications remain immutable."""
    if not report:
        return {}
    results = {}
    for r in report["rows"]:
        quote = quotes.get(r["symbol"])
        if not quote or quote["currency"] != r.get("currency", "USD"):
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
