"""Independent cash-flow confirmation and the original earnings test."""

from itertools import pairwise
from statistics import median

from pydantic import BaseModel, ConfigDict, Field, field_validator

from Stocks.intrinsic_value import legacy

from .filings import days

REQUIRED_RETURN = 0.105
DISCOUNT_TO_VALUE = 0.25
TERMINAL_GROWTH = 0.02
BULL_TERMINAL_GROWTH = 0.025
# If current P/E is the binding multiple, the original limit is a multiple of
# price itself. Below this growth rate no price alone can produce a Buy.
GROWTH_FLOOR = 1.10 / 0.95**0.25 - 1


class DCFSettings(BaseModel):
    """Rates are decimal fractions, with precision to one basis point."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    years: int = Field(default=5, ge=1, le=30)
    # The required return must exceed perpetual growth in all three cases.
    required_return: float = Field(
        default=REQUIRED_RETURN, gt=BULL_TERMINAL_GROWTH, le=1, multiple_of=0.0001
    )
    margin_of_safety: float = Field(default=DISCOUNT_TO_VALUE, ge=0, lt=1, multiple_of=0.0001)

    @field_validator("*", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("Expected a number")
        return value

    @property
    def period(self):
        return f"{self.years} year" + ("s" if self.years != 1 else "")


DEFAULT = DCFSettings()


def forecast(
    cash,
    growth,
    rate=REQUIRED_RETURN,
    terminal_growth=TERMINAL_GROWTH,
    *,
    horizon=DEFAULT.years,
    margin=DISCOUNT_TO_VALUE,
):
    """Annual FCFE/share flows followed by a perpetuity at the forecast horizon."""
    if (
        cash <= 0
        or growth <= -1
        or rate <= terminal_growth
        or terminal_growth <= -1
        or horizon < 1
        or not 0 <= margin < 1
    ):
        raise ValueError("Invalid cash-flow assumptions")
    years = []
    for year in range(1, horizon + 1):
        flow = cash * (1 + growth) ** year
        factor = (1 + rate) ** -year
        years.append(dict(year=year, cash=flow, factor=factor, pv=flow * factor))
    terminal = years[-1]["cash"] * (1 + terminal_growth) / (rate - terminal_growth)
    terminal_pv = terminal * years[-1]["factor"]
    fair = sum(y["pv"] for y in years) + terminal_pv
    return dict(
        growth=growth,
        rate=rate,
        terminal_growth=terminal_growth,
        years=years,
        terminal=terminal,
        terminal_pv=terminal_pv,
        fair=fair,
        threshold=(1 - margin) * fair,
    )


def implied_growth(cash, price, settings=DEFAULT):
    def value(growth):
        return forecast(cash, growth, settings.required_return, horizon=settings.years)["fair"]

    low, high = -0.90, 1.0
    if not value(low) <= price <= value(high):
        return None
    for _ in range(45):
        mid = (low + high) / 2
        if value(mid) < price:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def check_share_units(row):
    """Sanity-check share units without silently rescaling or guessing a split."""
    shares, cap, price = (row.get(k) for k in ("shares", "cap", "price"))
    if not shares or shares < 0:
        return "No valid diluted share count."
    if cap and price and abs(cap / price / shares - 1) > 0.25:
        return "Market cap divided by price differs from diluted shares by over 25%. Check share units, classes and splits."
    income, eps = row.get("ttm_income"), row.get("filing_eps")
    if income and eps and income > 0 and eps > 0 and not 0.1 <= income / eps / shares <= 10:
        return "Net income and reported EPS suggest incompatible share units."
    years = row.get("financials") or []
    if years and (previous := years[-1].get("shares")) and abs(shares / previous - 1) > 0.20:
        return "Large change in diluted shares. Check issuance, acquisition or a split."
    return None


def dcf(row, settings=DEFAULT):
    years = row.get("financials", [])
    shares = row.get("shares")
    if row["sector"] == "Unclassified":
        return None, "A sector classification is required to select the cash-flow model."
    if row["sector"] in ("Financials", "Real Estate"):
        return None, "A bank, insurer or property company needs a sector-specific cash-flow model."
    if (
        len(years) != 3
        or not shares
        or shares < 0
        or any(y["fcf"] is None or y["capex"] < 0 for y in years)
        or any(not 345 <= days(a["end"], b["end"]) <= 380 for a, b in pairwise(years))
    ):
        return (
            None,
            "Three consecutive fiscal years of cash flow and current diluted shares are required.",
        )
    normalized = median(y["fcf"] for y in years)
    if normalized <= 0:
        return None, "Median cash flow after capital spending is not positive."
    cash = normalized / shares
    first, last = years[0], years[-1]
    trend = None
    if first["fcf"] > 0 and last["fcf"] > 0 and min(first["shares"] or 0, last["shares"] or 0) > 0:
        trend = ((last["fcf"] / last["shares"]) / (first["fcf"] / first["shares"])) ** 0.5 - 1
    # Keep this forecast independent from the legacy analyst EPS estimate.
    drivers = [
        max(-0.10, min(0.12, v)) for v in (trend, row.get("revenue_growth")) if v is not None
    ]
    if not drivers:
        return None, "No usable operating growth evidence."
    growth = min(0.10, max(-0.05, sum(drivers) / len(drivers)))
    return project(cash, growth, normalized, trend, row.get("price"), settings), None


def project(cash, growth, normalized, trend, price, settings):
    rate = settings.required_return

    def scenario(g, discount=rate, terminal=TERMINAL_GROWTH):
        return forecast(
            cash, g, discount, terminal, horizon=settings.years, margin=settings.margin_of_safety
        )

    base = scenario(growth)
    # At low required returns a full point down can invalidate the perpetuity.
    lower = rate - 0.01 if rate > 0.03 else (rate + TERMINAL_GROWTH) / 2
    sensitivity = [
        dict(rate=r, values=[scenario(growth + delta, r)["fair"] for delta in (-0.02, 0, 0.02)])
        for r in (lower, rate, rate + 0.01)
    ]
    return dict(
        normalized=normalized,
        cash=cash,
        trend=trend,
        implied=implied_growth(cash, price, settings) if price else None,
        sensitivity=sensitivity,
        bear=scenario(growth - 0.04, terminal=0.01),
        base=base,
        bull=scenario(growth + 0.04, terminal=BULL_TERMINAL_GROWTH),
    )


def analyze(raw, session, settings=DEFAULT):
    row = raw.copy()
    issues = list(row.get("issues", []))
    cautions = []
    price, eps, growth = (row.get(k) for k in ("price", "eps", "growth"))
    # Align trailing P/E to the exact completed close used in both tests.
    pe = price / eps if price and eps and eps > 0 else None
    earnings = legacy(price, eps, pe, growth)
    if not price or row.get("close_date") != session:
        issues.append("Missing or stale completed close.")
    if not earnings:
        issues.append(
            "The earnings screen needs positive TTM EPS, P/E and forward five-year growth."
        )
    vendor_eps = row.get("filing_eps")
    if vendor_eps is None:
        issues.append("No matching diluted EPS in the filings.")
    elif eps and abs(vendor_eps - eps) > max(0.10, 0.05 * abs(eps)):
        issues.append("Vendor EPS differs materially from the filing-based TTM approximation.")
    if row.get("vendor_price") and price and abs(row["vendor_price"] / price - 1) > 0.05:
        issues.append("Quote sources differ by more than 5%. Check timing and corporate actions.")
    if pe and row.get("quoted_pe") and abs(row["quoted_pe"] / pe - 1) > 0.08:
        issues.append("Reported P/E differs from the close-based P/E by more than 8%.")
    statement = row.get("financial_date")
    if not statement or days(statement, session) > 155 or row.get("newer_eps"):
        issues.append("Cash-flow data may be out of date.")
    share_issue = check_share_units(row)
    if row.get("instrument") == "etf":
        earnings = None
        model, issue = (
            None,
            "Fund analysis uses NAV, costs and tracking difference. Equity signals are withheld.",
        )
        nav = row.get("nav")
        row["fund"] = {
            "premium": price / nav - 1 if price and nav and nav > 0 else None,
            "expense_ratio": row.get("expense_ratio"),
            "tracking_difference": row.get("tracking_difference"),
            "nav": nav,
        }
    else:
        model, issue = (None, share_issue) if share_issue else dcf(row, settings)
    if issue:
        issues.append(issue)
    ttm, income, shares = (row.get(k) for k in ("ttm_fcf", "ttm_income", "shares"))
    conversion = ttm / income if ttm is not None and income and income > 0 else None
    if model:
        flows = [y["fcf"] for y in row["financials"]]
        if conversion is None or not shares:
            issues.append("Unverified trailing cash conversion.")
        elif conversion < 0.60 or ttm < model["normalized"] * 0.65:
            cautions.append(
                "Recent cash generation is weak relative to earnings or normal cash flow."
            )
        elif conversion > 3:
            cautions.append(
                "Cash after capex exceeds three times earnings. Check one-off charges and working capital."
            )
        if min(flows) <= 0 or max(flows) > 3 * min(flows):
            cautions.append("Cyclical or one-off cash flows may distort the median.")
        if growth and growth > 0.35:
            cautions.append(
                "The analyst forecast exceeds 35% a year. Check for a temporary earnings base."
            )
    leverage, equity, debt = (row.get(k) for k in ("debt_equity", "book_equity", "long_debt"))
    long_debt_to_cash = debt / ttm if debt is not None and ttm and ttm > 0 else None
    if leverage is None or (equity is not None and equity <= 0):
        # Negative book equity can make the headline debt/equity ratio disappear.
        if long_debt_to_cash is None or long_debt_to_cash > 3:
            cautions.append(
                "Debt to equity is unreliable and long-term debt cannot be verified below 3× trailing cash flow."
            )
    elif leverage > 2.5 or leverage < 0:
        cautions.append("Review leverage and the book equity denominator.")
    dividend = row.get("dividend")
    payout = dividend / eps if dividend is not None and eps and eps > 0 else None
    cash_payout = (
        dividend * shares / ttm
        if dividend is not None and not share_issue and ttm and ttm > 0
        else None
    )
    row.update(
        pe=pe,
        legacy=earnings,
        dcf=model,
        conversion=conversion,
        issues=issues,
        long_debt_to_cash=long_debt_to_cash,
        growth_floor=GROWTH_FLOOR,
        cautions=cautions,
        payout=payout,
        cash_payout=cash_payout,
        yield_rate=dividend / price if dividend is not None and price else None,
    )
    return classify(row, settings)


def revalue(stored, settings):
    """Use only the original snapshot's normalized inputs and data-quality checks."""
    row = {k: v for k, v in stored.items() if k not in ("previous", "score", "note")}
    x = row["dcf"]
    if (
        x
        and x["base"]["rate"] == settings.required_return
        and len(x["base"]["years"]) == settings.years
    ):
        row["dcf"] = {
            **x,
            **{
                case: dict(x[case], threshold=x[case]["fair"] * (1 - settings.margin_of_safety))
                for case in ("bear", "base", "bull")
            },
        }
    elif x:
        row["dcf"] = project(
            x["cash"], x["base"]["growth"], x["normalized"], x["trend"], row.get("price"), settings
        )
    return classify(row, settings)


def classify(row, settings):
    model, earnings, price = row["dcf"], row["legacy"], row.get("price")
    issues, cautions = row["issues"], row["cautions"]
    conversion, payout, cash_payout = row["conversion"], row["payout"], row["cash_payout"]
    row.update(action="Review", entry=None, mos=None, upside=None, annualized=None)
    if model and price:
        fair = model["base"]["fair"]
        row.update(
            mos=1 - price / fair,
            upside=fair / price - 1,
            annualized=(fair / price) ** (1 / settings.years) - 1,
        )
    if not issues:
        row["entry"] = min(earnings["threshold"], model["base"]["threshold"])
        if price < row["entry"] and not cautions:
            row["action"] = "Buy"
        elif price > model["bull"]["fair"] and earnings["signal"] == "Sell":
            row["action"] = "Sell"
        elif price > fair:
            row["action"] = "Don't buy"
        elif row["mos"] >= 0.15:
            row["action"] = "Watch"
        else:
            row["action"] = "Hold"
    row["sleeper"] = (
        row["action"] in ("Buy", "Watch")
        and not cautions
        and row.get("drawdown", 0) <= -0.15
        and conversion >= 0.8
    )
    row["income_pick"] = bool(
        not issues
        and not cautions
        and row["action"] != "Sell"
        and (row["yield_rate"] or 0) >= 0.02
        and payout is not None
        and 0 < payout <= 0.75
        and cash_payout is not None
        and 0 < cash_payout <= 0.75
    )
    return row
