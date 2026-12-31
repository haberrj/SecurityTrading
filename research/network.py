"""Public data endpoints, bounded downloads and host-wide pacing."""

import csv
import gzip
import io
import os
import re
import sqlite3
import threading
import time
import zlib
from contextlib import closing
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

UNIVERSE = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
)
AGENT = "SecurityTradingResearch/1.0 (https://github.com/haberrj/SecurityTrading)"


def members(payload):
    rows = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))
    companies = []
    for row in rows:
        symbol = row["Symbol"].strip().upper()
        cik = str(int(row["CIK"])).zfill(10)
        if not re.fullmatch(r"[A-Z0-9.-]{1,12}", symbol) or not re.fullmatch(r"\d{10}", cik):
            raise ValueError("Invalid security identifier")
        companies.append(
            dict(
                symbol=symbol,
                name=row["Security"],
                sector=row["GICS Sector"],
                industry=row["GICS Sub-Industry"],
                cik=cik,
            )
        )
    if len({c["symbol"] for c in companies}) != len(companies):
        raise ValueError("Duplicate constituent")
    return companies


def chart_url(symbol):
    return f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol.replace('.', '-')}?interval=1d&range=1y"


def snapshot_url(symbol):
    return f"https://finviz.com/quote?t={symbol.replace('.', '-')}"


def facts_url(cik):
    return f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urlopen(request, timeout):
    """Only direct requests to the configured public data hosts."""
    parsed = urlparse(request.full_url)
    if parsed.scheme != "https" or parsed.netloc not in {
        "finviz.com",
        "data.sec.gov",
        "www.sec.gov",
        "www.nasdaqtrader.com",
        "query1.finance.yahoo.com",
        "raw.githubusercontent.com",
    }:
        raise ValueError("Unexpected provider")
    return build_opener(DirectOnly()).open(request, timeout=timeout)


class HTTP:
    """Share one instance across a refresh. Back off the whole origin on 429."""

    spacing = {"finviz.com": 1.15, "data.sec.gov": 0.35, "query1.finance.yahoo.com": 0.6}

    def __init__(self):
        self.lock = threading.Lock()
        self.next_at = {}
        self.failures = {}
        default = "15000" if "nasdaq" in os.getenv("UNIVERSES", "").lower() else "2200"
        self.budget = int(os.getenv("REQUEST_LIMIT", default))

    def pace(self, host):
        while True:
            with self.lock:
                if self.failures.get(host, 0) >= 6:
                    raise ConnectionError("Paused this provider after repeated failures")
                now = time.monotonic()
                delay = self.next_at.get(host, 0) - now
                if delay <= 0:
                    if self.budget <= 0:
                        raise ConnectionError("Request budget reached")
                    self.budget -= 1
                    self.next_at[host] = now + self.spacing.get(host, 1)
                    return
            time.sleep(min(delay, 2))

    def failed(self, host, delay=0):
        # Stop requesting more tickers on a provider-wide outage. The next
        # scheduled attempt starts with a new HTTP instance.
        with self.lock:
            self.failures[host] = self.failures.get(host, 0) + 1
            if delay > 120:
                self.failures[host] = 6
            self.next_at[host] = max(self.next_at[host], time.monotonic() + delay)

    def rate_limited(self, host, error):
        """May be extended to share backoff across processes."""

    def get(self, url):
        host = urlparse(url).hostname
        agent = (
            (os.getenv("SEC_USER_AGENT") or AGENT)
            if host in {"www.sec.gov", "data.sec.gov"}
            else AGENT
        )
        request = Request(url, headers={"User-Agent": agent, "Accept-Encoding": "gzip"})
        for attempt in range(3):
            self.pace(host)
            try:
                with urlopen(request, timeout=25) as response:
                    response_file = (
                        gzip.GzipFile(fileobj=response)
                        if response.headers.get("Content-Encoding") == "gzip"
                        else response
                    )
                    data = response_file.read(32_000_001)
                    if len(data) > 32_000_000:
                        raise ValueError("Oversized response")
                    with self.lock:
                        # An in-flight success must not undo an origin-wide pause.
                        if self.failures.get(host, 0) < 6:
                            self.failures[host] = 0
                    return data
            except HTTPError as exc:
                if exc.code == 403:
                    self.failed(host)
                if exc.code not in (429, 500, 502, 503, 504):
                    raise
                if exc.code == 429:
                    self.rate_limited(host, exc)
                    wait = exc.headers.get("Retry-After", "")
                    retry = int(wait) if wait.isdigit() else 15 * (attempt + 1)
                    self.failed(host, retry)
                else:
                    self.failed(host)
                if attempt == 2:
                    raise
            except (URLError, OSError, EOFError):
                self.failed(host)
                if attempt == 2:
                    raise
            time.sleep(2 ** (attempt + 1))


class CachedHTTP(HTTP):
    """Cache only completed raw responses for scheduled private screens."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.times = {}
        with closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS inputs(url TEXT PRIMARY KEY, ts INTEGER, data BLOB)"
            )

    def get(self, url):
        host = urlparse(url).hostname
        # Always check the common session and the close. Estimates and filings
        # have longer refresh intervals. A manual screen bypasses this cache.
        ttl = {
            "data.sec.gov": 21600,
            "www.sec.gov": 21600,
            "www.nasdaqtrader.com": 21600,
            "finviz.com": 10800,
            "raw.githubusercontent.com": 21600,
        }.get(host)
        if not ttl:
            return super().get(url)
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            old = db.execute(
                "SELECT ts,data FROM inputs WHERE url=? AND ts BETWEEN ? AND ?",
                (url, now - ttl, now),
            ).fetchone()
            if old:
                self.times[url] = old[0]
                return zlib.decompress(old[1])
            data = super().get(url)
            self.times[url] = now
            db.execute(
                "INSERT OR REPLACE INTO inputs VALUES(?,?,?)", (url, now, zlib.compress(data, 2))
            )
            return data
