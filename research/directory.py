"""Private US directory adapter. Preserve share classes and issuer coverage explicitly."""

import csv
import io
import json
import re
from collections import Counter

NASDAQ = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
EXCHANGE = "https://www.sec.gov/files/company_tickers_exchange.json"
COMMON = re.compile(r"\b(common (stocks?|shares?)|ordinary shares?|capital stock)\b", re.I)
EXCLUDE = re.compile(
    r"\b(warrants?|rights?|units?|depositary|depository|fund|preferred|debentures?|notes?|bonds?|trust certificates?|etf|etn)\b",
    re.I,
)


def combined(sp500, directory, mapping, universes):
    exchange = json.loads(mapping)
    ids = {}
    for values in exchange["data"]:
        issuer = dict(zip(exchange["fields"], values, strict=True))
        if issuer.get("exchange") == "Nasdaq" and issuer.get("ticker"):
            symbol = issuer["ticker"].replace("-", ".")
            cik = str(int(issuer["cik"])).zfill(10)
            if not re.fullmatch(r"\d{10}", cik) or ids.setdefault(symbol, cik) != cik:
                raise ValueError("Invalid or conflicting SEC mapping")
    if not ids:
        raise ValueError("Empty SEC listing directory")
    existing = {r["symbol"]: dict(r, universes=["sp500"]) for r in sp500}
    selected = {}
    for listing in csv.DictReader(io.StringIO(directory.decode("utf-8-sig")), delimiter="|"):
        if (
            listing.get("Test Issue") != "N"
            or listing.get("ETF") != "N"
            or listing.get("NextShares") == "Y"
        ):
            continue
        symbol = listing["Symbol"].replace("-", ".")
        name, _, description = listing["Security Name"].rpartition(" - ")
        if (
            not re.fullmatch(r"[A-Z0-9.]{1,12}", symbol)
            or not COMMON.search(description)
            or EXCLUDE.search(description)
        ):
            continue
        if symbol in selected:
            raise ValueError("Duplicate Nasdaq listing")
        cik = ids.get(symbol)
        row = existing.get(symbol)
        if row and cik and row["cik"] != cik:
            raise ValueError("Conflicting issuer across directories")
        if not row:
            row = dict(
                symbol=symbol,
                cik=cik or "",
                sector="Unclassified",
                name=name or symbol,
                industry=description,
                universes=[],
            )
        row["universes"].append("nasdaq")
        row["exchange"] = "NASDAQ"
        share_class = re.search(r"\bClass ([A-Z0-9-]+)\b", description, re.I)
        row["share_class"] = share_class[1].upper() if share_class else "common"
        selected[symbol] = row
    if not selected:
        raise ValueError("Missing Nasdaq common equity directory")
    if "sp500" in universes:
        selected.update(existing)
    identities = Counter((r["cik"], r.get("share_class")) for r in selected.values())
    for r in selected.values():
        identity = r["cik"], r.get("share_class")
        if r["cik"] and identity[1] and identities[identity] == 1 and "sp500" not in r["universes"]:
            r["security_id"] = ":class:".join(identity)
        else:
            r["security_id"] = r["cik"] + ":" + r["symbol"]
    return list(selected.values())
