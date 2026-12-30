"""Point-in-time research and hypothetical accounting. No execution adapter."""

from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache

from .market import NY


def security(r):
    return r.get("security_id") or str(r.get("cik", "")) + ":" + r["symbol"]


def valuation(r):
    d = r.get("dcf")
    return dict(
        symbol=r["symbol"],
        id=security(r),
        price=r.get("price"),
        date=r.get("close_date"),
        currency=r.get("currency", "USD"),
        sector=r["sector"],
        action=r["action"],
        legacy=(r.get("legacy") or {}).get("signal"),
        entry=r.get("entry"),
        fair=d["base"]["fair"] if d else None,
        bear=d["bear"]["fair"] if d else None,
        bull=d["bull"]["fair"] if d else None,
    )


@lru_cache(maxsize=256)
def snapshot(archive, report_id):
    report = archive.read(report_id)
    return dict(
        id=report_id,
        date=report["session"],
        published=report.get("published", report["started"]),
        assumptions=report["assumptions"],
        benchmark=report.get("benchmark") or {},
        rows={security(r): valuation(r) for r in report["rows"]},
    )


def history(archive, through=None):
    distinct = {}
    for item in archive.index():
        if through and item["id"] > through:
            continue
        if item["session"] not in distinct:
            distinct[item["session"]] = item["id"]
    return [snapshot(archive, distinct[d]) for d in sorted(distinct)]


def actions(events, symbol, start, end):
    return sorted(
        (
            e
            for e in events
            if e["symbol"] == symbol
            and e.get("date")
            and start < e["date"] <= end
            and e["kind"] in {"dividend", "split", "merger", "delisting"}
            and not e.get("cancelled")
        ),
        key=lambda x: x["date"],
    )


def mark(qty, events):
    cash = 0
    for e in events:
        if e["kind"] == "split" and e.get("ratio", 0) > 0:
            qty *= e["ratio"]
        elif e["kind"] == "dividend" and e.get("amount") is not None:
            cash += qty * e["amount"]
        elif (
            e["kind"] in ("merger", "delisting")
            and e.get("settlement") is not None
            and not e.get("ratio")
        ):
            cash += qty * e["settlement"]
            qty = 0
        else:
            return None, None
    return qty, cash


def adjusted(r, events):
    values = []
    for day, price in r.get("history", []):
        factor = 1
        for e in actions(events, r["symbol"], day, r["close_date"]):
            if e["kind"] == "split" and e.get("ratio") and r.get("price_basis") == "raw":
                factor *= e["ratio"]
        values.append([day, price / factor])
    return values


def drawdown(values):
    peak = 0
    worst = 0
    for value in values:
        peak = max(peak, value)
        if peak:
            worst = min(worst, value / peak - 1)
    return worst


def benchmark(start, end):
    a, b = start.get("benchmark") or {}, end.get("benchmark") or {}
    if a.get("symbol") == b.get("symbol") and a.get("price") and b.get("price"):
        return b["price"] / a["price"] - 1


def performance(series, events, cost_bps):
    result = []
    for i, origin in enumerate(series):
        # The first eligible price must have closed strictly after publication.
        date = datetime.fromisoformat(origin["published"]).astimezone(NY).date().isoformat()
        future = [p for p in series[i + 1 :] if p["date"] > date]
        for method in ("legacy", "action"):
            cohort = [
                (sid, r)
                for sid, r in origin["rows"].items()
                if r[method] == "Buy" and r["currency"] == "USD"
            ]
            if not cohort:
                continue
            path = []
            missing = set()
            for at in future:
                first = future[0]
                results = []
                for sid, r in cohort:
                    buy = first["rows"].get(sid)
                    last = at["rows"].get(sid)
                    qty, cash = mark(1, actions(events, r["symbol"], first["date"], at["date"]))
                    if (
                        not buy
                        or not buy["price"]
                        or buy["date"] != first["date"]
                        or qty is None
                        or (qty and (not last or not last["price"] or last["date"] != at["date"]))
                    ):
                        missing.add(r["symbol"])
                        continue
                    gross = cash + (qty * last["price"] if qty else 0)
                    results.append(gross / buy["price"] - 2 * cost_bps / 10000)
                if len(results) == len(cohort):
                    path.append(sum(results) / len(results))
            valid = len(path) > 1 and not missing
            result.append(
                dict(
                    date=origin["date"],
                    published=origin["published"],
                    method="Combined" if method == "action" else "Earnings",
                    count=len(cohort),
                    missing=sorted(missing),
                    entry=future[0]["date"] if future else None,
                    net=path[-1] - 1 if valid else None,
                    drawdown=drawdown([1, *path]) if valid else None,
                    benchmark=benchmark(future[0], future[-1]) if len(future) > 1 else None,
                )
            )
    return result[::-1]


def portfolio(transactions, series, events):
    """Match hypothetical purchases and sales in the same currency. Never sum unlike units."""
    ledger = defaultdict(list)
    for tx in transactions:
        ledger[tx["security"]].append(tx)
    latest = series[-1] if series else None
    positions = []
    totals = Counter()
    sectors = Counter()
    for sid, items in ledger.items():
        items.sort(key=lambda t: (t["date"], t["at"]))
        first = items[0]
        qty = cost = income = fees = 0
        prev = first["date"]
        for tx in items:
            qty, paid = mark(qty, actions(events, first["symbol"], prev, tx["date"]))
            if qty is None:
                break
            income += paid
            qty += tx["quantity"]
            cost += tx["quantity"] * tx["price"]
            fees += tx["fee"]
            prev = tx["date"]
            if qty < -1e-8:
                raise ValueError("This would create a short position.")
        if qty is not None and latest:
            qty, paid = mark(qty, actions(events, first["symbol"], prev, latest["date"]))
            if paid is not None:
                income += paid
        quote = latest["rows"].get(sid) if latest else None
        value = pnl = None
        currency = first["currency"]
        if qty == 0 or (
            qty
            and quote
            and quote["date"] == latest["date"]
            and quote["currency"] == currency
            and quote["price"]
        ):
            value = qty * quote["price"] if qty else 0
            pnl = value + income - cost - fees
            totals[currency] += value
            sectors[currency + " · " + first["sector"]] += value
        positions.append(
            dict(
                symbol=quote["symbol"] if quote else first["symbol"],
                quantity=qty,
                currency=currency,
                sector=first["sector"],
                value=value,
                pnl=pnl,
                income=income,
                fees=fees,
            )
        )
    for p in positions:
        total = totals[p["currency"]]
        p["weight"] = p["value"] / total if total and p["value"] is not None else None
    base = next(
        (x for x in series if transactions and x["date"] == min(t["date"] for t in transactions)),
        None,
    )
    return dict(
        positions=positions,
        exposure=dict(totals),
        sectors=dict(sectors),
        benchmark=benchmark(base, latest) if base and latest else None,
        transactions=transactions,
    )
