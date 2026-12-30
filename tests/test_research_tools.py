from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from research.analytics import adjusted, mark, performance, portfolio
from research.archive import BERLIN, Archive
from research.feeds import licensed_screen, marks, rss, sec_events
from research.jobs import Jobs, next_market, session_bounds
from research.report import build
from tests.test_models import SESSION, company
from tests.test_service import MONDAY


class ToolsTests(TestCase):
    def test_form_four_and_revision(self):
        from research.feeds import ownership

        form = b"""<ownershipDocument><issuer><issuerTradingSymbol>FIX</issuerTradingSymbol></issuer>
            <nonDerivativeTable><nonDerivativeTransaction><transactionDate><value>2026-12-22</value></transactionDate>
            <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
            <transactionAmounts><transactionShares><value>100</value></transactionShares>
            <transactionPricePerShare><value>51</value></transactionPricePerShare></transactionAmounts>
            </nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>"""
        filing = dict(
            symbol="FIX",
            id="123",
            published="2026-12-23T12:00:00Z",
            url="https://www.sec.gov/item",
            kind="insider",
        )
        event = next(ownership(form, filing))
        self.assertEqual(
            (event["transaction"], event["quantity"], event["price"]), ("P", "100", "51")
        )
        self.assertFalse(list(ownership(form, dict(filing, symbol="XYZ"))))
        now = int(MONDAY.timestamp())
        self.store.ingest("Ownership", [event], now)
        self.assertIn("price 51", self.store.history(now)[0]["summary"])

    def test_web_adapter_rejects_nonprovider_hosts(self):
        from research.network import HTTP

        for url in ["file:///test", "https://example.org/a", "http://data.sec.gov/a"]:
            with self.assertRaises(ValueError):
                HTTP().get(url)

    def test_experimental_scores_use_only_held_out_examples(self):
        from research.intelligence import evaluate

        sample = dict(
            issued="2026-03-15",
            trained_through="2025-12-01",
            asof="2026-03-14",
            entry="2026-03-16",
            exit="2026-04-15",
            prediction=0.8,
            combined=0.3,
            legacy=0.4,
        )
        sample["return"] = 0.1
        x = evaluate(
            [
                sample,
                dict(sample, trained_through="2026-05-01"),
                dict(sample, asof="2026-04-01"),
                dict(sample, exit="2026-04-14"),
                dict(sample, issued="2026-03-15T20:00:00-05:00"),
                dict(sample, **{"return": None}),
            ],
            "2026-01-01",
        )
        self.assertEqual(x["count"], 1)
        self.assertEqual(x["missing_outcomes"], 1)
        self.assertAlmostEqual(x["increment"], 0.098)
        self.assertAlmostEqual(x["prediction"]["brier"], 0.04)

    def setUp(self):
        self.db = Archive(Path(self.enterContext(TemporaryDirectory())) / "m.db")
        self.jobs = Jobs(self.db)
        self.store = self.jobs.store

    def test_calendar_leases_backoff_and_restart(self):
        self.assertIsNone(session_bounds(datetime(2026, 12, 25).date()))
        self.assertEqual(
            next_market(datetime(2026, 12, 24, 20, tzinfo=BERLIN), 60).date(), MONDAY.date()
        )
        self.assertTrue(self.jobs.claim("analysis", 100, 600))
        restarted = Jobs(self.db)
        self.assertFalse(restarted.claim("analysis", 101, 600, True))
        self.assertTrue(restarted.claim("analysis", 701, 600))
        restarted.finish("analysis", 0, "Timeout")
        status = self.store.jobs()["analysis"]
        self.assertGreater(status["due"], 701)
        self.assertFalse(self.jobs.claim("analysis", 702, 600))
        self.assertTrue(self.jobs.claim("analysis", 702, 600, True))
        self.jobs.finish("analysis", 800)
        self.assertEqual(self.store.jobs()["analysis"]["attempts"], 0)

    def test_combined_universe_and_funds(self):
        first = company(
            security_id="A",
            universes=["sp500"],
            currency="USD",
            instrument="equity",
            asof="2026-12-24T18:00:00Z",
        )
        data = [
            first,
            dict(first, universes=["nasdaq"]),
            dict(first, security_id="B", symbol="FIX.B", universes=["nasdaq"]),
            dict(
                first,
                symbol="ETF",
                security_id="C",
                instrument="etf",
                nav=40,
                universes=["canada"],
                currency="CAD",
            ),
            dict(first, symbol="W", security_id="D", instrument="warrant"),
        ]

        def fetch(*args, **params):
            return {"session": SESSION, "total": 5, "items": data}

        rows, day = licensed_screen(MONDAY, lambda *_: None, None, fetch)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["universes"], ["nasdaq", "sp500"])
        etf = build(rows, day)["rows"][2]
        self.assertEqual(etf["fund"]["premium"], 0.25)
        self.assertIsNone(etf["legacy"])
        self.assertIsNone(etf["dcf"])
        first["asof"] = "2027-01-01T10:00:00Z"
        with self.assertRaises(ValueError):
            licensed_screen(MONDAY, lambda *_: None, None, fetch)

    def test_weekly_comparison_tracks_security_through_rename_and_ticker_reuse(self):
        old = build([company(security_id="one")], SESSION)
        new = build(
            [
                company(security_id="one", symbol="RENAMED", price=51),
                company(security_id="two", cik="0000000034", price=65),
            ],
            SESSION,
            old,
        )
        self.assertTrue(new["rows"][0]["previous"]["was_pick"])
        self.assertNotIn("previous", new["rows"][1])
        self.assertEqual(new["prior_picks"][0]["symbol"], "RENAMED")
        self.assertEqual(new["prior_picks"][0]["price"], 51)
        left = build([company(security_id="two")], SESSION, old)
        self.assertEqual(left["prior_picks"][0]["action"], "Left universe")
        self.assertFalse(left["prior_picks"][0]["retained"])

    def test_quotes_independent_and_stale(self):
        quote = dict(
            symbol="FIX",
            price=60,
            prior=50,
            session="regular",
            asof="2026-12-24T16:00:00Z",
            currency="USD",
            delay_minutes=15,
        )
        now = int(datetime.fromisoformat(quote["asof"]).timestamp())
        self.store.update_quotes([quote], now)
        self.assertEqual(self.store.quotes(now + 900)["FIX"]["status"], "15 min delayed")
        self.assertEqual(self.store.quotes(now + 3600)["FIX"]["status"], "stale")
        report = dict(build([company()], SESSION), started=SESSION)
        x = marks(report, self.store.quotes(now))["FIX"]
        self.assertAlmostEqual(x["margin"], 1 - 60 / report["rows"][0]["dcf"]["base"]["fair"])
        self.assertEqual(report["rows"][0]["price"], 50)
        self.assertFalse(marks(report, {}))
        self.assertFalse(marks(report, {"FIX": dict(quote, security_id="different")}))
        with self.assertRaises(ValueError):
            self.store.update_quotes([dict(quote, asof="2027-02-01T00:00:00Z")], now)
        self.assertEqual(self.store.quotes(now)["FIX"]["price"], 60)

    def test_rss_and_corrections_asof(self):
        payload = b"<rss><channel><item><link>https://example.org/item</link><title>Results</title><pubDate>Mon, 28 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"
        now = int(MONDAY.timestamp()) + 10000
        event = next(rss(payload, "FIX", "release"))
        self.assertEqual(self.store.ingest("company", [event], now), 1)
        self.assertEqual(self.store.ingest("company", [event], now + 1), 0)
        self.store.ingest("company", [dict(event, title="Updated")], now + 2)
        self.assertEqual(self.store.history(now)[0]["title"], "Results")
        self.assertEqual(self.store.history(now + 2)[0]["title"], "Updated")
        self.assertFalse(self.store.history(now - 1))
        sec = dict(
            cik="1",
            filings=dict(
                recent=dict(
                    accessionNumber=["1-2"],
                    form=["4"],
                    primaryDocDescription=["trade"],
                    primaryDocument=["trade.xml"],
                    acceptanceDateTime=[event["published"]],
                )
            ),
        )
        self.assertEqual(next(sec_events(sec, "FIX"))["kind"], "insider")

    def test_no_lookahead_and_unavailable_exits(self):
        def snap(day, price, bench):
            stamp = f"2026-12-{day}"
            return dict(
                date=stamp,
                published=stamp + "T23:00:00Z",
                benchmark=dict(price=bench, symbol="SPY"),
                rows={
                    "fix": dict(
                        symbol="FIX",
                        action="Buy",
                        legacy="Hold",
                        price=price,
                        date=stamp,
                        currency="USD",
                    )
                },
            )

        series = [snap(18, 10, 100), snap(21, 100, 200), snap(22, 45, 210), snap(23, 55, 220)]
        events = [
            dict(kind="split", symbol="FIX", date="2026-12-22", ratio=2),
            dict(kind="dividend", symbol="FIX", date="2026-12-23", amount=1),
        ]
        x = performance(series, events, 10)[-1]
        self.assertAlmostEqual(x["net"], 0.118)
        self.assertAlmostEqual(x["benchmark"], 0.10)
        self.assertAlmostEqual(x["drawdown"], -0.102)
        tx = dict(
            symbol="FIX",
            currency="USD",
            security="fix",
            quantity=2,
            fee=1,
            at=0,
            date=series[1]["date"],
            price=100,
            sector="Technology",
        )
        result = portfolio([tx], series, events)
        self.assertEqual(result["positions"][0]["pnl"], 23)
        self.assertEqual(result["exposure"]["USD"], 220)
        self.assertEqual(mark(1, [dict(kind="merger")]), (None, None))
        self.assertEqual(
            adjusted(
                dict(
                    symbol="FIX",
                    close_date="2026-12-23",
                    history=[["2026-12-21", 100]],
                    price_basis="raw",
                ),
                events,
            )[0][1],
            50,
        )
        series[-1]["rows"].clear()
        x = performance(series, events, 0)[-1]
        self.assertIsNone(x["net"])
        self.assertEqual(x["missing"], ["FIX"])
