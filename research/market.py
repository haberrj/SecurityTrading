"""Convert vendor responses to plain numbers. Absent values stay absent."""

import json
import math
import re
from datetime import datetime, time
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from lxml import html

NY = ZoneInfo("America/New_York")


def number(text):
    if not text:
        return None
    match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)([%KMBT]?)", text.strip().replace(",", ""))
    if not match:
        return None
    value = float(match[1]) * {"": 1, "%": 0.01, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}[match[2]]
    return value if math.isfinite(value) else None


def external(href):
    url = urljoin("https://finviz.com/", href)
    return url if urlsplit(url).scheme in {"http", "https"} and urlsplit(url).hostname else None


def snapshot(payload, symbol, now):
    doc = html.fromstring(payload, parser=html.HTMLParser(encoding="utf-8"))
    title = doc.findtext(".//title", "").strip().split(" ")[0]
    if title.replace("-", ".").upper() != symbol:
        raise ValueError("Estimate page ticker mismatch")
    fields = {}
    for tr in doc.xpath('//table[contains(@class, "snapshot-table")]//tr'):
        cells = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
        fields.update(zip(cells[::2], cells[1::2]))
    if "EPS (ttm)" not in fields:
        raise ValueError("Missing quote table")
    # Keep only five-year per-annum growth. Never substitute next year's EPS.
    growth = fields.get("EPS next 5Y", "")
    dividend = fields.get("Dividend TTM", "-").split()
    info = dict(
        eps=number(fields.get("EPS (ttm)")),
        quoted_pe=number(fields.get("P/E")),
        vendor_price=number(fields.get("Price")),
        cap=number(fields.get("Market Cap")),
        growth=number(growth) if growth.endswith("%") else None,
        dividend=number(dividend[0]) if dividend else None,
        debt_equity=number(fields.get("Debt/Eq")),
        margin=number(fields.get("Profit Margin")),
        roic=number(fields.get("ROIC")),
        revenue_growth=number(fields.get("Sales Y/Y TTM")),
        eps_change=number(fields.get("EPS Y/Y TTM")),
        news=[],
    )
    # Use these only when the membership data has no sector classification.
    for key, prefix in (("vendor_sector", "sec_"), ("vendor_industry", "industry_")):
        labels = doc.xpath(
            '//a[contains(@class,"quote-header_category") and contains(@href,$prefix)]/@title',
            prefix="f=" + prefix,
        )
        if labels:
            info[key] = labels[0].strip()
    links = doc.xpath('//a[contains(@class,"tab-link") and starts-with(@href,"http")]/@href')
    if links:
        info["website"] = external(links[0])
    # Store only dated links for further reading. Headlines are not evidence of a moat.
    day = None
    for tr in doc.xpath('//*[@id="news-table"]//tr[td]')[:15]:
        anchors = tr.xpath('.//a[contains(@class,"tab-link-news")]')
        if not anchors:
            continue
        stamp = tr.xpath("./td")[0].text_content().strip().split()
        if len(stamp) == 2:
            try:
                day = (
                    now.astimezone(NY).date()
                    if stamp[0] == "Today"
                    else datetime.strptime(stamp[0], "%b-%d-%y").date()
                )
            except ValueError:
                day = None
        link = external(anchors[0].get("href", ""))
        if day and link and 0 <= (now.astimezone(NY).date() - day).days <= 30:
            info["news"].append(
                dict(
                    date=day.isoformat(),
                    url=link,
                    title=" ".join(anchors[0].text_content().split())[:180],
                )
            )
        if len(info["news"]) == 3:
            break
    return info


def history(payload, symbol, now):
    chart = json.loads(payload)["chart"]["result"][0]
    meta = chart["meta"]
    if meta["currency"] != "USD" or meta["symbol"].replace("-", ".") != symbol:
        raise ValueError("Unexpected market or currency")
    local = now.astimezone(NY)
    regular_end = meta.get("currentTradingPeriod", {}).get("regular", {}).get("end")
    end = datetime.fromtimestamp(regular_end, NY) if regular_end else None
    # Ignore the current bar until the regular session (including short days) is over.
    close = (
        end if end and end.date() == local.date() else datetime.combine(local.date(), time(16), NY)
    )
    prices = {}
    for ts, val in zip(chart["timestamp"], chart["indicators"]["quote"][0]["close"], strict=True):
        day = datetime.fromtimestamp(ts, NY).date()
        if day > local.date() or (
            day == local.date() and local.timestamp() < close.timestamp() + 900
        ):
            continue
        if val and math.isfinite(val) and val > 0:
            prices[day.isoformat()] = round(val, 4)
    if not prices:
        raise ValueError("No completed session")
    points = sorted(prices.items())
    date, price = points[-1]
    return dict(
        price=price,
        close_date=date,
        high=max(prices.values()),
        low=min(prices.values()),
        drawdown=price / max(prices.values()) - 1,
        week_change=price / points[-6][1] - 1 if len(points) > 5 else None,
        history=points[-66:],
    )
