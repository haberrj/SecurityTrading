from math import nan
from unittest import TestCase

from research.report import build
from research.valuation import analyze, forecast, implied_growth
from Stocks.intrinsic_value import CalculateIntrinsicValue, legacy

SESSION = "2026-12-24"


def company(**overrides):
    data = dict(
        symbol="FIX",
        name="Example",
        sector="Industrials",
        industry="Equipment",
        cik="0000012345",
        price=50,
        close_date=SESSION,
        eps=5,
        growth=0.15,
        filing_eps=5.01,
        revenue_growth=0.06,
        dividend=1.5,
        shares=10_000_000,
        debt_equity=0.6,
        drawdown=-0.2,
        ttm_fcf=95_000_000,
        ttm_income=80_000_000,
        financial_date="2026-09-30",
        financials=[
            dict(
                end=f"{y}-12-31",
                fcf=n * 1e6,
                operating=(n + 10) * 1e6,
                capex=10e6,
                shares=10_000_000,
            )
            for y, n in zip([2023, 2024, 2025], [81, 90, 100])
        ],
    )
    return dict(data, **overrides)


class OriginalTests(TestCase):
    def test_exact_operational_parity(self):
        for gr in (2, 8, 12.5, 65):
            for pe in (1, 10, 60):
                eps = 3.25
                for _ in range(1, 5):
                    eps = eps * (1 + gr / 100.0)
                value = eps * min(2 * gr, pe)
                for _ in range(1, 5):
                    value = value / 1.10
                self.assertEqual(value * 0.95, CalculateIntrinsicValue(3.25, gr, 0.10, 0.95, pe, 5))

    def test_intermediate_values_and_strict_threshold(self):
        result = legacy(200, 8, 32, 0.12)
        self.assertEqual(result["multiple"], 24)
        self.assertAlmostEqual(result["projected"], 8 * 1.12**4)
        limit = result["threshold"]
        self.assertEqual(legacy(limit, 8, 32, 0.12)["signal"], "Hold")
        self.assertEqual(legacy(limit - 0.001, 8, 32, 0.12)["signal"], "Buy")
        self.assertEqual(legacy(limit + 0.001, 8, 32, 0.12)["signal"], "Sell")

    def test_bad_inputs(self):
        for v in [0, -5, None, nan]:
            for i in range(4):
                args = [12, 3, 4, 0.2]
                args[i] = v
                self.assertIsNone(legacy(*args))


class CashFlowTests(TestCase):
    def test_zero_growth_and_no_second_debt_deduction(self):
        model = forecast(5, 0, 0.105, 0)
        self.assertAlmostEqual(model["fair"], 5 / 0.105)
        self.assertAlmostEqual(model["threshold"], 0.75 * model["fair"])
        self.assertEqual(len(model["years"]), 5)
        self.assertAlmostEqual(model["years"][4]["factor"], 1 / 1.105**5)
        with self.assertRaises(ValueError):
            forecast(5, 0.04, 0.05, 0.05)

    def test_evidence_and_sensitivity(self):
        row = analyze(company(), SESSION)
        x = row["dcf"]
        self.assertEqual(x["cash"], 9)
        self.assertEqual(x["sensitivity"][1]["values"][1], x["base"]["fair"])
        self.assertLess(x["bear"]["fair"], x["base"]["fair"])
        self.assertLess(x["base"]["fair"], x["bull"]["fair"])
        self.assertAlmostEqual(row["mos"], 1 - 50 / x["base"]["fair"])
        self.assertAlmostEqual(row["upside"], x["base"]["fair"] / 50 - 1)
        self.assertAlmostEqual((1 + row["annualized"]) ** 5, 1 + row["upside"])
        self.assertAlmostEqual(implied_growth(9, x["base"]["fair"]), x["base"]["growth"])
        self.assertEqual(analyze(company(growth=0.04), SESSION)["dcf"], x)

    def test_combined_signal_not_a_legacy_label(self):
        x = analyze(company(), SESSION)["dcf"]
        for price, expected in [
            (50, "Buy"),
            (x["base"]["fair"] * 0.82, "Watch"),
            (x["base"]["fair"] * 0.98, "Hold"),
            (x["base"]["fair"] * 1.02, "Don't buy"),
            (x["bull"]["fair"] * 1.5, "Sell"),
        ]:
            self.assertEqual(analyze(company(price=price), SESSION)["action"], expected)
        caution = analyze(company(debt_equity=4), SESSION)
        self.assertEqual(caution["legacy"]["signal"], "Buy")
        self.assertEqual(caution["action"], "Watch")

    def test_data_gates_do_not_confuse_absence_with_sell(self):
        for changes in [
            dict(sector="Real Estate"),
            dict(sector="Financials"),
            dict(shares=0),
            dict(close_date="2026-12-23"),
            dict(growth=-0.17),
            dict(filing_eps=1),
            dict(financial_date="2025-12-30"),
            dict(ttm_income=None),
            dict(financials=[]),
            dict(vendor_price=120),
            dict(price=None),
        ]:
            row = analyze(company(**changes), SESSION)
            self.assertEqual(row["action"], "Review", changes)
            self.assertIsNone(row["entry"])
            self.assertFalse(row["sleeper"] or row["income_pick"])

    def test_special_lists(self):
        row = analyze(company(), SESSION)
        self.assertTrue(row["income_pick"] and row["sleeper"])
        self.assertFalse(analyze(company(dividend=5), SESSION)["income_pick"])
        self.assertFalse(analyze(company(drawdown=-0.05), SESSION)["sleeper"])

    def test_diversification_and_empty_list(self):
        rows = [company(symbol=str(i), cik=str(i // 2), sector=str(i % 3)) for i in range(16)]
        report = build(rows, SESSION)
        chosen = [r for r in report["rows"] if r["symbol"] in report["picks"]]
        self.assertEqual(len(chosen), 5)
        self.assertEqual(len(set(r["cik"] for r in chosen)), 5)
        self.assertEqual(len(set(r["sector"] for r in chosen)), 3)
        self.assertEqual(build([company(price=500)], SESSION)["picks"], [])

    def test_unreliable_debt_equity_needs_filing_support(self):
        for debt in [None, 500e6]:
            row = analyze(company(book_equity=-1, debt_equity=None, long_debt=debt), SESSION)
            self.assertEqual(row["action"], "Watch")
            self.assertTrue(row["cautions"])
        low = analyze(company(book_equity=-1, debt_equity=None, long_debt=100e6), SESSION)
        self.assertEqual(low["action"], "Buy")
        self.assertAlmostEqual(low["long_debt_to_cash"], 100 / 95)
        self.assertEqual(analyze(company(ttm_income=25e6), SESSION)["action"], "Watch")

    def test_price_alone_cannot_clear_low_growth(self):
        for price in (10, 20, 30):
            row = build([company(growth=0.10, price=price)], SESSION)["rows"][0]
            self.assertEqual(row["legacy"]["signal"], "Sell")
            self.assertIn("price decline alone", row["note"]["plan"])

    def test_share_unit_mismatch_suppresses_cash_valuation(self):
        for changes in (dict(shares=10.0, cap=500e6), dict(shares=10.0), dict(cap=800e6)):
            row = analyze(company(**changes), SESSION)
            self.assertEqual(row["action"], "Review")
            self.assertIsNone(row["dcf"])
            self.assertIsNone(row["cash_payout"])
            self.assertIsNone(row["entry"])
            self.assertIsNotNone(row["legacy"])
            self.assertFalse(row["income_pick"])
        self.assertEqual(analyze(company(cap=500e6), SESSION)["action"], "Buy")
