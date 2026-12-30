"""Ron Haber's original earnings multiple screen, with explicit intermediates."""

import json
from math import isfinite
from pathlib import Path


def legacy_steps(eps, gr, min_rr=0.10, safety_margin=0.95, pe_ratio=None, timeframe=5):
    """gr is in percentage points, e.g. 12 for 12%, as in the 2020 CLI."""
    multiple = min(pe_ratio, 2 * gr)
    # Retain range(1, timeframe) and original operation order for exact CLI parity.
    projected = eps
    for _ in range(1, timeframe):
        projected *= 1 + gr / 100
    terminal = projected * multiple
    present = terminal
    for _ in range(1, timeframe):
        present /= 1 + min_rr
    return dict(
        years=timeframe - 1,
        multiple=multiple,
        projected=projected,
        terminal=terminal,
        present=present,
        threshold=present * safety_margin,
    )


def CalculateIntrinsicValue(eps, gr, min_rr, safety_margin, pe_ratio, timeframe):
    return legacy_steps(eps, gr, min_rr, safety_margin, pe_ratio, timeframe)["threshold"]


def legacy(price, eps, pe, growth):
    """Website boundary uses decimal growth. None means the screen is inapplicable."""
    if any(v is None or not isfinite(v) or v <= 0 for v in (price, eps, pe, growth)):
        return None
    result = legacy_steps(eps, growth * 100, pe_ratio=pe)
    target = result["threshold"]
    result["signal"] = "Buy" if price < target else "Sell" if price > target else "Hold"
    return result


def GetRelevantIntrinsicValueData(direc, symbol, safety_margin, rate_of_return, timeframe):
    # The old CSV runner installs stock_info as a sibling script.
    import stock_info

    path = Path(direc) / symbol / f"{symbol}_quote_table.json"
    data = json.loads(path.read_text())
    price = float(data["Quote Price"])
    threshold = CalculateIntrinsicValue(
        float(data["EPS (TTM)"]),
        float(stock_info.Get5YearGrowthRate(symbol)),
        rate_of_return,
        safety_margin,
        float(data["PE Ratio (TTM)"]),
        timeframe,
    )
    return {
        "symbol": symbol,
        "current_price": price,
        "intrinsic_price": threshold,
        "output": 2 if price > threshold else 1 if price < threshold else 0,
    }
