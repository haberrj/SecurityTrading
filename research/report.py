"""Turn complete or partial observations into reproducible, dated research briefs."""

from collections import Counter

from .analytics import security
from .valuation import DEFAULT, analyze, revalue

# Prompts for reading the linked filings, not assertions about individual issuers.
CHECKS = {
    "Information Technology": (
        "renewals or unit demand",
        "rising R&D and stock compensation costs",
    ),
    "Internet Services & Infrastructure": (
        "renewal rates and revenue per customer",
        "cheaper competitors and rising acquisition costs",
    ),
    "Health Care Services": (
        "patient volumes and reimbursement per treatment",
        "labor costs and reimbursement cuts",
    ),
    "Automobile Manufacturers": (
        "dealer inventories and margins after incentives",
        "loan losses and the cost of new models",
    ),
    "Application Software": (
        "recurring revenue and retention",
        "lower switching costs and stock-based dilution",
    ),
    "Semiconductors": ("inventory days and gross margins", "a downcycle or customer concentration"),
    "Oil & Gas Exploration & Production": (
        "production volumes and sustaining costs",
        "lower realized commodity prices",
    ),
    "Health Care": (
        "product uptake and reimbursement",
        "patent expiries and trial or regulatory setbacks",
    ),
    "Consumer Discretionary": (
        "unit volumes and promotions",
        "demand sensitivity and inventory markdowns",
    ),
    "Consumer Staples": (
        "volume growth after price increases",
        "private-label substitution and input costs",
    ),
    "Industrials": (
        "order conversion and backlog quality",
        "working-capital demand and peak-cycle margins",
    ),
    "Energy": ("production costs and sustaining investment", "a lower mid-cycle commodity price"),
    "Materials": (
        "utilization and realized prices",
        "a supply glut or higher replacement spending",
    ),
    "Utilities": ("allowed returns on new projects", "funding costs and equity issuance"),
    "Communication Services": (
        "customer retention and revenue per user",
        "competition and content or network costs",
    ),
}


def note(row, settings=DEFAULT):
    """State the evidence and what would disprove the screen, even for empty results."""
    name, industry = row["name"], row["industry"]
    unit = "$" if row.get("currency", "USD") == "USD" else row["currency"] + " "
    if row["issues"]:
        return dict(
            hypothesis=f"{name} cannot be classified with both models.",
            evidence=" ".join(row["issues"]),
            test="Reconcile the marked inputs with the latest filing before relying on any remaining estimate.",
            plan="No combined entry or exit signal until the checks pass.",
        )
    model, earnings = row["dcf"], row["legacy"]
    base, implied = model["base"], model["implied"]
    catalyst, risk = CHECKS.get(
        industry,
        CHECKS.get(row["sector"], ("organic revenue and margins", "falling cash conversion")),
    )
    if implied is not None:
        direction = (
            "below"
            if implied < base["growth"]
            else "above"
            if implied > base["growth"]
            else "equal to"
        )
        hypothesis = (
            f"At {unit}{row['price']:.2f}, {row['symbol']} needs {implied:.1%} annual cash-flow growth "
            f"for {settings.period}, {direction} the {base['growth']:.1%} base case. "
        )
    else:
        hypothesis = f"{row['symbol']} is outside the implied-growth search range. "
    if row["price"] < model["bear"]["fair"]:
        hypothesis += (
            f"Even the bear case has {model['bear']['fair'] / row['price'] - 1:.1%} upside. "
            "The risk is that past cash generation overstates what the business can sustain."
        )
    elif row["mos"] > 0:
        hypothesis += (
            f"The discount disappears in the bear case, which implies "
            f"{1 - model['bear']['fair'] / row['price']:.1%} downside."
        )
    else:
        hypothesis += "The current valuation leaves little room for weaker results."
    conversion = row["conversion"]
    evidence = (
        f"Trailing cash after capital spending was {conversion:.0%} of net income. "
        f"The three-year median supports {unit}{model['cash']:.2f} per diluted share before growth."
    )
    if row.get("margin") is not None:
        evidence += f" Net margin was {row['margin']:.1%}."
    if row.get("roic") is not None:
        evidence += f" Reported return on invested capital was {row['roic']:.1%}."
    if row.get("debt_equity") is not None:
        evidence += f" Debt to equity was {row['debt_equity']:.2f}×."
    if row.get("book_equity") is not None and row["book_equity"] <= 0:
        evidence += " Book equity is non-positive, so debt to equity is unreliable."
    if row["long_debt_to_cash"] is not None:
        evidence += (
            f" Long-term debt was {row['long_debt_to_cash']:.2f}× trailing cash after capex."
        )
    if row.get("ttm_buybacks") is not None:
        evidence += f" Repurchases totaled {unit}{row['ttm_buybacks'] / 1e6:,.0f}m over the last four quarters."
    start = row["financials"][0]["shares"]
    if start:
        evidence += f" Diluted shares changed {row['shares'] / start - 1:+.1%} since FY {row['financials'][0]['end'][:4]}."
    agree = earnings["signal"] == "Buy"
    cheap = row["price"] < base["threshold"]
    if agree != cheap:
        conflict = (
            f"Only the earnings test clears. The price must be below the DCF limit of {unit}{base['threshold']:.2f} "
            f"with the selected {settings.margin_of_safety:.2%} margin."
            if agree
            else "Only cash flow clears. The growth-capped earnings multiple limits the entry price."
        )
    else:
        conflict = "Both entry tests clear." if cheap else "Neither entry test clears."
    test = (
        f"Check {catalyst} in the next earnings release. Test whether any competitive advantage can withstand "
        f"{risk}. Rebuild the thesis if annual cash per share falls below the year-one bear case "
        f"({unit}{model['bear']['years'][0]['cash']:.2f}) or the share count rises materially."
    )
    plan = {
        "Buy": "Verify the business drivers before considering a staged entry. Recheck after the next filing.",
        "Watch": "Wait for both price tests and cash quality to clear. Revisit at the next filing.",
        "Hold": "For an existing position, monitor cash conversion. There is little margin for a new entry.",
        "Don't buy": "Avoid a new entry above base value. Revisit if the price falls or the cash outlook improves.",
        "Sell": "Above the bull value and the earnings limit. If held, reassess the exit case and check for understated growth.",
    }[row["action"]]
    if row["growth"] <= row["growth_floor"]:
        plan += (
            f" A price decline alone cannot clear the original test. P/E falls with price. "
            f"Growth must exceed {row['growth_floor']:.2%} before rechecking the limits."
        )
    else:
        plan += f" Recheck both tests below the current {unit}{row['entry']:.2f} limit."
    plan += f" Over {settings.period}, reassess at {unit}{base['fair']:.2f} or sooner if the thesis breaks."
    return dict(hypothesis=hypothesis, evidence=evidence, test=test, plan=plan, agreement=conflict)


def rank(rows):
    # Favor downside resilience and minimize repeat exposure to one sector or issuer.
    buys = [r for r in rows if r["action"] == "Buy"]
    for row in buys:
        row["score"] = 0.6 * row["mos"] + 0.4 * (1 - row["price"] / row["dcf"]["bear"]["fair"])
    ordered = sorted(buys, key=lambda r: (-r["score"], r["symbol"]))
    picks, issuers = [], set()
    counts = Counter()
    for cap in (1, 2):
        for row in ordered:
            if len(picks) == 5:
                return picks
            if row["cik"] in issuers or counts[row["sector"]] >= cap:
                continue
            counts[row["sector"]] += 1
            issuers.add(row["cik"])
            picks.append(row["symbol"])
    return picks


def build(observations, session, previous=None, settings=DEFAULT, *, replay=False, prepared=False):
    # Compare both periods with the same assumptions, without changing either archive.
    if previous and previous.get("assumptions", DEFAULT.model_dump()) != settings.model_dump():
        previous = build(previous["rows"], previous["session"], settings=settings, replay=True)
    if prepared:
        rows = observations
    elif replay:
        rows = [revalue(row, settings) for row in observations]
    else:
        rows = [analyze(raw, session, settings) for raw in observations]
    picks = rank(rows)
    before = {security(r): r for r in previous["rows"]} if previous else {}
    prior_by_symbol = {r["symbol"]: r for r in before.values()}
    for row in rows:
        row["note"] = note(row, settings)
        old = before.get(security(row))
        if old:
            row["previous"] = dict(
                symbol=old["symbol"],
                currency=old.get("currency", "USD"),
                session=previous["session"],
                action=old["action"],
                price=old.get("price"),
                entry=old["entry"],
                fair=old["dcf"]["base"]["fair"] if old["dcf"] else None,
                was_pick=old["symbol"] in previous["picks"],
                hypothesis=old["note"]["hypothesis"],
            )
    current = {security(r): r for r in rows}
    previous_picks = []
    for symbol in previous["picks"] if previous else []:
        old = prior_by_symbol[symbol]
        latest = current.get(security(old), {})
        previous_picks.append(
            dict(
                symbol=latest.get("symbol", symbol),
                old_symbol=symbol,
                action=latest.get("action", "Left universe"),
                retained=latest.get("symbol") in picks,
                old_currency=old.get("currency", "USD"),
                currency=latest.get("currency", "USD"),
                old_price=old.get("price"),
                price=latest.get("price"),
            )
        )
    return dict(
        session=session,
        assumptions=settings.model_dump(),
        rows=rows,
        picks=picks,
        prior_picks=previous_picks,
        previous_session=previous["session"] if previous else None,
        counts=dict(Counter(r["action"] for r in rows)),
        priced=sum(r.get("close_date") == session for r in rows),
        modeled=sum(not r["issues"] for r in rows),
        issuers=len({r["cik"] for r in rows if r.get("cik")}),
    )
