"""SEC Company Facts. Match fiscal windows exactly, including restated comparatives."""

import json
from datetime import date
from math import isfinite

TAGS = {
    "operating": (
        "USD",
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
    "capex": (
        "USD",
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    ),
    "income": ("USD", "NetIncomeLoss", "ProfitLoss"),
    "buybacks": ("USD", "PaymentsForRepurchaseOfCommonStock"),
    "shares": ("shares", "WeightedAverageNumberOfDilutedSharesOutstanding"),
    "eps": ("USD/shares", "EarningsPerShareDiluted"),
}


def days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def windows(facts, spec, cutoff):
    unit, *tags = spec
    by_window = {}
    for tag in reversed(tags):
        for row in facts.get(tag, {}).get("units", {}).get(unit, []):
            if (
                row["form"] not in ("10-K", "10-Q", "10-K/A", "10-Q/A")
                or "start" not in row
                or not isfinite(row["val"])
                or row["filed"] > cutoff
                or row["end"] > cutoff
            ):
                continue
            key = row["start"], row["end"]
            if key not in by_window or row["filed"] >= by_window[key]["filed"]:
                by_window[key] = row
    return by_window


def filing(row, cik):
    accession = row["accn"]
    url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{accession}-index.html"
    return dict(form=row["form"], filed=row["filed"], url=url, period=row["end"])


def results_filing(payload, cik, cutoff):
    """Direct link to the latest Item 2.02 8-K and its earnings exhibits."""
    data = json.loads(payload)
    if int(data["cik"]) != int(cik):
        raise ValueError("Unexpected SEC submissions issuer")
    recent = data["filings"]["recent"]
    for i, form in enumerate(recent["form"]):
        filed = recent["filingDate"][i]
        if form == "8-K" and filed <= cutoff and "2.02" in recent["items"][i].split(","):
            result = filing(
                dict(
                    accn=recent["accessionNumber"][i],
                    form=form,
                    filed=filed,
                    end=recent["reportDate"][i],
                ),
                cik,
            )
            return {"results_filing": result}
    return {}


def balance_sheet(facts, end, cutoff):
    """Keep instant facts separate from duration facts. Never add a total to its components."""

    def amount(*tags):
        for tag in tags:
            rows = facts.get(tag, {}).get("units", {}).get("USD", [])
            matches = [
                r
                for r in rows
                if r["end"] == end
                and r["filed"] <= cutoff
                and r["form"] in ("10-K", "10-Q", "10-K/A", "10-Q/A")
                and "start" not in r
                and isfinite(r["val"])
            ]
            if matches:
                return max(matches, key=lambda r: r["filed"])["val"]
        return None

    debt = amount(
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "LongTermDebt"
    )
    if debt is None:
        for current, other in [
            ("LongTermDebtCurrent", "LongTermDebtNoncurrent"),
            (
                "LongTermDebtAndCapitalLeaseObligationsCurrent",
                "LongTermDebtAndCapitalLeaseObligations",
            ),
        ]:
            a, b = amount(current), amount(other)
            if None not in (a, b):
                debt = a + b
                break
    return dict(
        book_equity=amount("StockholdersEquity"),
        long_debt=debt,
        cash_balance=amount("CashAndCashEquivalentsAtCarryingValue"),
    )


def extract(payload, cik, cutoff):
    company = json.loads(payload)
    if int(company["cik"]) != int(cik):
        raise ValueError("Unexpected SEC issuer")
    facts = company["facts"]["us-gaap"]
    series = {key: windows(facts, spec, cutoff) for key, spec in TAGS.items()}
    cfo = series["operating"]
    fiscal = sorted(
        (k for k, row in cfo.items() if row["form"].startswith("10-K") and 345 <= days(*k) <= 380),
        key=lambda k: k[1],
    )
    if not fiscal:
        raise ValueError("No matching annual filing")
    annual = fiscal[-1]
    # Some filers use 52/53-week years. Match YTD to the start of that fiscal year.
    interim = [k for k in cfo if 0 < days(annual[1], k[0]) <= 3 and 70 <= days(*k) <= 290]
    recent = max(interim, key=lambda k: k[1], default=annual)
    previous = next(
        (k for k in cfo if k[0] == annual[0] and abs(days(*k) - days(*recent)) <= 9), None
    )

    def value(key, period):
        return series[key].get(period, {}).get("val")

    def trailing(key):
        full = value(key, annual)
        if recent == annual:
            return full
        ytd, prior = value(key, recent), value(key, previous)
        if None not in (full, ytd, prior):
            return full + ytd - prior
        return None

    history = []
    for period in fiscal[-3:]:
        data = {field: value(field, period) for field in TAGS}
        data["end"] = period[1]
        data["fcf"] = data["operating"] - data["capex"] if data["capex"] is not None else None
        history.append(data)
    # Use the most recent diluted weighted average, not basic shares outstanding.
    latest = max((k for k in series["shares"] if k[1] == recent[1]), default=recent)
    shares = value("shares", latest)
    op, capex = trailing("operating"), trailing("capex")
    cash = op - capex if None not in (op, capex) else None
    periods = [recent] + fiscal[-3:][::-1]
    links = {cfo[p]["accn"]: filing(cfo[p], cik) for p in reversed(periods)}
    newer = max((k[1] for k in series["eps"]), default=recent[1]) > recent[1]
    return dict(
        **balance_sheet(facts, recent[1], cutoff),
        financials=history,
        financial_date=recent[1],
        shares=shares,
        filing_eps=trailing("eps"),
        ttm_income=trailing("income"),
        ttm_fcf=cash,
        ttm_operating=op,
        ttm_capex=capex,
        newer_eps=newer,
        ttm_buybacks=trailing("buybacks"),
        filings=list(links.values())[::-1],
    )
