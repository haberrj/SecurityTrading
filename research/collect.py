"""Download the whole index, retaining failed rows and a common session cutoff."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

from .directory import EXCHANGE, NASDAQ, combined
from .filings import days, extract, results_filing
from .market import NY, history, snapshot
from .network import HTTP, UNIVERSE, chart_url, facts_url, members, snapshot_url
from .valuation import DEFAULT
from .watchdog import status_code

log = logging.getLogger(__name__)


def collect(now, progress, client=None, on_row=None, settings=DEFAULT):
    if client is None and os.getenv("MARKET_URL"):
        from .feeds import licensed_screen

        return licensed_screen(now, progress, on_row)
    if client is None and os.getenv("APP_ENV", "development") != "development":
        raise ValueError("Configure an authorized market provider for this environment.")
    client = client or HTTP()
    universes = {key.strip().lower() for key in os.getenv("UNIVERSES", "sp500").split(",")}

    def directory_rows(payload):
        companies = members(payload)
        if not 490 <= len({r["cik"] for r in companies}) <= 510 or len(companies) > 540:
            raise ValueError("Unexpected index size. The previous report is unchanged.")
        if universes - {"sp500", "nasdaq"}:
            raise ValueError("Additional markets require an authorized provider.")
        if "nasdaq" in universes:
            directory = client.get(NASDAQ)
            if not directory.rstrip().split(b"\n")[-1].startswith(b"File Creation Time:"):
                raise ValueError("Incomplete Nasdaq directory")
            companies = combined(companies, directory, client.get(EXCHANGE), universes)
        return companies

    def read(kind, entity, url, fn, *args):
        if hasattr(client, "read"):
            return client.read(kind, entity, url, fn, *args)
        return fn(client.get(url), *args)

    companies = read("directory", ",".join(sorted(universes)), UNIVERSE, directory_rows)
    groups = {}
    for row in companies:
        if row["cik"]:
            groups.setdefault(row["cik"], []).append(row)
        row.setdefault("universes", ["sp500"])
        row["currency"] = "USD"
        row.setdefault("security_id", row["cik"] + ":" + row["symbol"])
    today = now.astimezone(NY).date().isoformat()
    reference = read("reference", "SPY", chart_url("SPY"), history, "SPY", now)
    session = reference["close_date"]
    if hasattr(client, "session"):
        client.session = session
    if days(session, today) > 4:
        raise ValueError("The reference session is stale.")

    identities = {r["symbol"]: r["security_id"] + "|" + r["symbol"] for r in companies}

    def download(label, url, fn, *args):
        try:
            kind = {
                "Daily closes": "prices",
                "Analyst data": "estimates",
                "SEC facts": "filings",
                "Results filing": "exhibits",
            }[label]
            identity = args[0]
            if kind in ("prices", "estimates"):
                identity = identities[identity]
            return read(kind, identity, url, fn, *args), None
        except Exception as exc:
            # One vendor or one atypical issuer must not drop a constituent.
            log.warning(
                "Source failure provider=%s entity=%s status=%s error=%s",
                label,
                args[0],
                status_code(exc),
                type(exc).__name__,
            )
            return {}, f"{label} unavailable ({type(exc).__name__})."

    def enrich(row):
        if getattr(client, "times", None):
            row["source_times"] = {
                k: client.times.get(url)
                for k, url in (
                    ("Close", chart_url(row["symbol"])),
                    ("Estimates", snapshot_url(row["symbol"])),
                    ("SEC", facts_url(row["cik"])),
                    ("S&P membership", UNIVERSE if "sp500" in row["universes"] else None),
                    ("Nasdaq membership", NASDAQ if "nasdaq" in row["universes"] else None),
                    ("Issuer mapping", EXCHANGE if "nasdaq" in row["universes"] else None),
                )
                if url
            }
            if hasattr(client, "versions"):
                row["source_versions"] = {
                    key: client.versions[url]
                    for key, url in (
                        ("prices", chart_url(row["symbol"])),
                        ("estimates", snapshot_url(row["symbol"])),
                        ("filings", facts_url(row["cik"])),
                        ("directory", UNIVERSE),
                    )
                    if url in client.versions
                }
        if row["symbol"] in getattr(client, "picks", ()) and row["cik"]:
            cik = row["cik"]
            extra, _ = download(
                "Results filing",
                f"https://data.sec.gov/submissions/CIK{cik}.json",
                results_filing,
                cik,
                today,
            )
            row.update(extra)

    companies[0]["benchmark"] = {
        "symbol": "SPY",
        "price": reference["price"],
        "history": reference["history"],
    }
    with (
        ThreadPoolExecutor(6) as prices,
        ThreadPoolExecutor(4) as estimates,
        ThreadPoolExecutor(5) as filings,
    ):
        jobs = {}
        for company in companies:
            symbol = company["symbol"]
            company["issues"] = (
                [] if company["cik"] else ["No issuer mapping in the SEC directory."]
            )
            jobs[
                prices.submit(download, "Daily closes", chart_url(symbol), history, symbol, now)
            ] = [company]
            jobs[
                estimates.submit(
                    download, "Analyst data", snapshot_url(symbol), snapshot, symbol, now
                )
            ] = [company]
        for cik, group in groups.items():
            jobs[filings.submit(download, "SEC facts", facts_url(cik), extract, cik, today)] = group
        remaining = {c["symbol"]: 3 if c["cik"] else 2 for c in companies}
        progress(0, len(jobs))
        for i, job in enumerate(as_completed(jobs), start=1):
            values, problem = job.result()
            for row in jobs[job]:
                row.update(values)
                if row["sector"] == "Unclassified" and values.get("vendor_sector"):
                    sector = values["vendor_sector"]
                    row["sector"] = {
                        "Financial": "Financials",
                        "Technology": "Information Technology",
                        "Healthcare": "Health Care",
                    }.get(sector, sector)
                    row["industry"] = values.get("vendor_industry") or row["industry"]
                if problem:
                    row["issues"].append(problem)
                remaining[row["symbol"]] -= 1
                if not remaining[row["symbol"]]:
                    enrich(row)
                    if on_row:
                        on_row(row, session)
            progress(i, len(jobs))
    coverage = [
        sum(r.get("close_date") == session for r in companies),
        sum("eps" in r for r in companies),
        sum("financials" in r for r in companies),
    ]
    if any(n / len(companies) < floor for n, floor in zip(coverage, (0.8, 0.65, 0.60))):
        log.error(
            "Coverage failed prices=%s quotes=%s filings=%s total=%s", *coverage, len(companies)
        )
        raise ValueError(
            f"Feed outage. Received {coverage[0]} prices, {coverage[1]} quotes, {coverage[2]} filings."
        )
    return companies, session
