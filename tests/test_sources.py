import json
import os
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from research.collect import collect
from research.directory import EXCHANGE, NASDAQ, combined
from research.filings import extract
from research.market import NY, history, snapshot
from research.network import UNIVERSE, chart_url, members, snapshot_url
from research.report import build

NOW = datetime(2026, 12, 24, 17, 0, tzinfo=NY)
HEADER = "Symbol,Security,GICS Sector,GICS Sub-Industry,CIK\n"
NASDAQ_SAMPLE = b"""Symbol|Security Name|Test Issue|ETF|NextShares
T0|First - Common Stock|N|N|N
AB|Parent - Class A Ordinary Shares|N|N|N
AC|Parent - Class B Ordinary Shares|N|N|N
NEW|Listing - Common Shares|N|N|N
WRT|Parent - Warrant to buy Common Stock|N|N|N
ADR|Company - Depositary shares representing ordinary shares|N|N|N
FND|Fund - Common Stock|N|Y|N
TEST|Sample - Common Stock|Y|N|N
NXT|Next - Common Stock|N|N|Y
File Creation Time: 1224202614:01||||
"""
EXCHANGE_SAMPLE = json.dumps(
    dict(
        fields=["cik", "name", "ticker", "exchange"],
        data=[
            [1, "First", "T0", "Nasdaq"],
            [501, "Parent", "AB", "Nasdaq"],
            [501, "Parent", "AC", "Nasdaq"],
            [2, "Other", "NEW", "NYSE"],
        ],
    )
).encode()


def quotes(symbol="FIX"):
    stamps = [datetime(2026, 12, d, 9, 30, tzinfo=NY).timestamp() for d in (22, 23, 24)]
    return json.dumps(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"symbol": symbol, "currency": "USD"},
                        "timestamp": stamps,
                        "indicators": {"quote": [{"close": [49, 50, 51]}]},
                    }
                ]
            }
        }
    ).encode()


def estimate(symbol="FIX"):
    return f"""<html><title>{symbol} - Company</title><body>
      <table class="snapshot-table2">
      <tr><td>EPS next Y</td><td>80%</td><td>EPS (ttm)</td><td>3.1</td></tr>
      <tr><td>EPS next 5Y</td><td><b>15.30%</b></td></tr>
      <tr><td>Market Cap</td><td>48.2B</td><td>Dividend TTM</td><td>2.00 (4%)</td></tr>
      </table></body></html>""".encode()


def filings(cik=1):
    series = {}
    for tag, unit, values in [
        ("NetCashProvidedByUsedInOperatingActivities", "USD", [90, 96, 100, 60, 80]),
        ("PaymentsToAcquireProductiveAssets", "USD", [10, 12, 13, 8, 11]),
        ("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", [25, 24, 23, 22, 21]),
        ("EarningsPerShareDiluted", "USD/shares", [1, 2, 3, 2, 2.1]),
    ]:
        rows = []
        for i, (year, value) in enumerate(zip((2023, 2024, 2025, 2025, 2026), values)):
            end = f"{year}-12-31" if i < 3 else f"{year}-09-30"
            rows.append(
                dict(
                    start=f"{year}-01-01",
                    end=end,
                    form="10-K" if i < 3 else "10-Q",
                    filed=f"{year + 1}-02-01" if i < 3 else f"{year}-11-01",
                    val=value,
                    accn=f"0000-26-{i:06}",
                )
            )
        rows.append(dict(rows[-1], val=9999, filed="2027-01-02"))
        series[tag] = {"units": {unit: rows}}
    return json.dumps({"cik": cik, "facts": {"us-gaap": series}}).encode()


class Sources(TestCase):
    def test_nasdaq_membership_and_class_matching(self):
        sp = members((HEADER + "T0,First,Energy,Oil,1\nT1,Other,Energy,Oil,2\n").encode())
        rows = combined(sp, NASDAQ_SAMPLE, EXCHANGE_SAMPLE, ["sp500", "nasdaq"])
        by_symbol = {r["symbol"]: r for r in rows}
        self.assertEqual(set(by_symbol), {"T0", "T1", "AB", "AC", "NEW"})
        self.assertEqual(by_symbol["T0"]["universes"], ["sp500", "nasdaq"])
        self.assertEqual(by_symbol["T1"]["universes"], ["sp500"])
        self.assertEqual(by_symbol["NEW"]["cik"], "")
        self.assertEqual(len({r["security_id"] for r in rows}), 5)
        renamed = combined(
            sp,
            NASDAQ_SAMPLE.replace(b"AB|", b"NEWAB|"),
            EXCHANGE_SAMPLE.replace(b'"AB"', b'"NEWAB"'),
            ["nasdaq"],
        )
        self.assertEqual(len(renamed), 4)
        self.assertEqual(
            next(r for r in renamed if r["symbol"] == "NEWAB")["security_id"],
            by_symbol["AB"]["security_id"],
        )
        with self.assertRaisesRegex(ValueError, "Conflicting issuer"):
            combined([dict(sp[0], cik="0000000009")], NASDAQ_SAMPLE, EXCHANGE_SAMPLE, ["nasdaq"])

    def test_share_classes_and_symbol_mapping(self):
        rows = members((HEADER + "A.B,Example,Energy,Oil,1\nA.C,Example,Energy,Oil,1\n").encode())
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["cik"], "0000000001")
        self.assertIn("A-B", chart_url("A.B"))
        self.assertIn("A-B", snapshot_url("A.B"))
        with self.assertRaises(ValueError):
            members((HEADER + "A,C,D,E,1\nA,C,D,E,1\n").encode())

    def test_incomplete_bar_and_currency(self):
        self.assertEqual(history(quotes(), "FIX", NOW.replace(hour=12))["price"], 50)
        self.assertEqual(history(quotes(), "FIX", NOW)["price"], 51)
        with self.assertRaises(ValueError):
            history(quotes().replace(b"USD", b"EUR"), "FIX", NOW)

    def test_growth_field_does_not_fall_back_to_one_year(self):
        quote = snapshot(estimate(), "FIX", NOW)
        self.assertEqual(quote["dividend"], 2)
        self.assertAlmostEqual(quote["growth"], 0.153)
        self.assertEqual(quote["cap"], 48.2e9)
        self.assertIsNone(snapshot(estimate().replace(b"15.30%", b"-"), "FIX", NOW)["growth"])
        with self.assertRaises(ValueError):
            snapshot(estimate(), "WRONG", NOW)

    def test_ytd_bridge_and_no_lookahead(self):
        x = extract(filings(), "0000000001", "2026-12-24")
        self.assertAlmostEqual(x["filing_eps"], 3.1)
        self.assertEqual(x["ttm_fcf"], 104)
        self.assertEqual(x["shares"], 21)
        self.assertEqual(len(x["financials"]), 3)
        self.assertIn("2026-11-01", [r["filed"] for r in x["filings"]])
        self.assertEqual(extract(filings(), "1", "2026-03-01")["ttm_fcf"], 87)
        with self.assertRaises(ValueError):
            extract(filings(), "2", "2026-12-24")

    def test_index_size_rejection(self):
        class Broken:
            def get(self, url):
                return (HEADER + "FIX,Example,Energy,Oil,1\n").encode()

        with self.assertRaisesRegex(ValueError, "index size"):
            collect(NOW, lambda *_: None, Broken())

    def test_complete_pipeline_with_one_bad_quote_and_duplicate_issuer(self):
        class Feed:
            failed = False

            def get(self, url):
                if url == UNIVERSE:
                    return (
                        HEADER
                        + "".join(f"T{i},Firm,Energy,Oil,{i % 500 + 1}\n" for i in range(503))
                    ).encode()
                if url == NASDAQ:
                    return NASDAQ_SAMPLE
                if url == EXCHANGE:
                    return EXCHANGE_SAMPLE
                if "chart" in url:
                    return quotes(url.split("?")[0].split("/")[-1])
                if "finviz" in url:
                    name = url.split("=")[-1]
                    return estimate("ERROR" if self.failed or name == "T1" else name).replace(
                        b"<body>",
                        b'<body><a class="quote-header_category" href="?f=sec_financial" title="Financial"></a>',
                    )
                return filings(int(url.split("CIK")[-1].split(".")[0]))

        emitted = []
        progress = []
        feed = Feed()
        with patch("research.collect.log.warning"):
            rows, session = collect(
                NOW, lambda i, n: progress.append((i, n)), feed, lambda r, _: emitted.append(r)
            )
            self.assertEqual(session, "2026-12-24")
            self.assertEqual(len(rows), 503)
            self.assertEqual(len(emitted), 503)
            self.assertTrue(rows[1]["issues"])
            self.assertEqual(progress[-1], (1506, 1506))
            with patch.dict(os.environ, UNIVERSES="sp500,nasdaq"):
                emitted.clear()
                both, day = collect(
                    NOW, lambda i, n: progress.append((i, n)), feed, lambda r, _: emitted.append(r)
                )
                self.assertEqual(len(emitted), 506)
                self.assertEqual(progress[-1], (1513, 1513))
                report = build(both, day)
                self.assertEqual(report["issuers"], 501)
                listings = {r["symbol"]: r for r in report["rows"]}
                self.assertEqual(listings["T0"]["sector"], "Energy")
                self.assertEqual(listings["AB"]["sector"], "Financials")
                self.assertIsNone(listings["AB"]["dcf"])
                self.assertEqual(listings["NEW"]["action"], "Review")
                self.assertIn("No issuer mapping", listings["NEW"]["issues"][0])
            feed.failed = True
            with self.assertRaisesRegex(ValueError, "Feed outage"):
                collect(NOW, lambda *_: None, feed)

    def test_leverage_and_release_links_match_report_period(self):
        from research.filings import balance_sheet, results_filing

        def instant(n):
            return {
                "units": {
                    "USD": [{"filed": "2026-10-25", "end": "2026-09-30", "val": n, "form": "10-Q"}]
                }
            }

        facts = {
            "LongTermDebtCurrent": instant(20),
            "LongTermDebtNoncurrent": instant(100),
            "StockholdersEquity": instant(-1),
        }
        self.assertEqual(balance_sheet(facts, "2026-09-30", "2026-12-29")["long_debt"], 120)
        facts["LongTermDebt"] = instant(121)
        self.assertEqual(balance_sheet(facts, "2026-09-30", "2026-12-29")["long_debt"], 121)
        self.assertIsNone(balance_sheet(facts, "2026-09-30", "2026-10-01")["long_debt"])
        payload = json.dumps(
            {
                "cik": 1,
                "filings": {
                    "recent": {
                        "form": ["8-K", "8-K"],
                        "filingDate": ["2027-01-30", "2026-10-28"],
                        "items": ["2.02", "2.02,9.01"],
                        "reportDate": ["2027-01-30", "2026-10-28"],
                        "accessionNumber": ["0000000001-27-000012", "0000000001-26-000040"],
                    }
                },
            }
        )
        link = results_filing(payload, "0000000001", "2026-12-30")["results_filing"]
        self.assertTrue(link["url"].endswith("0000000001-26-000040-index.html"))

    def test_persistent_rate_limit_stops_new_downloads(self):
        from urllib.error import HTTPError

        from research.network import HTTP

        client = HTTP()
        url = snapshot_url("FIX")
        rejection = HTTPError(url, 429, "Slow down", {"Retry-After": "900"}, None)
        with (
            patch("research.network.urlopen", side_effect=rejection) as opening,
            patch("research.network.time.sleep"),
        ):
            with self.assertRaises(ConnectionError):
                client.get(url)
            with self.assertRaises(ConnectionError):
                client.get(snapshot_url("OTHER"))
            self.assertEqual(opening.call_count, 1)
            client.pace("data.sec.gov")
