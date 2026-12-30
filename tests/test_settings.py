from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient

from research.app import create_app
from research.archive import Archive
from research.service import Service
from research.valuation import DEFAULT, DCFSettings, analyze, implied_growth
from tests.test_models import SESSION, company
from tests.test_service import MONDAY


class SettingsTests(TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.db = Archive(Path(tmp) / "market.sqlite3")
        self.opts = DCFSettings(years=8, required_return=0.0975, margin_of_safety=0.1865)
        self.service = Service(self.db, scheduled=False)
        self.client = self.enterContext(TestClient(create_app(self.service)))

    def test_present_value_and_horizon(self):
        row = analyze(company(), SESSION, self.opts)
        d = row["dcf"]
        for key in ("bear", "base", "bull"):
            case = d[key]
            self.assertEqual(len(case["years"]), 8)
            g = case["terminal_growth"]
            ratio = (1 + case["growth"]) / 1.0975
            expect = 9 * (sum(ratio**y for y in range(1, 9)) + ratio**8 * (1 + g) / (0.0975 - g))
            self.assertAlmostEqual(case["fair"], expect)
            self.assertAlmostEqual(case["threshold"], expect * 0.8135)
        self.assertAlmostEqual(implied_growth(9, d["base"]["fair"], self.opts), d["base"]["growth"])
        self.assertAlmostEqual((1 + row["annualized"]) ** 8, 1 + row["upside"])
        self.assertEqual(d["base"]["fair"], d["sensitivity"][1]["values"][1])
        self.assertEqual(analyze(company(), SESSION)["legacy"], row["legacy"])

    def test_scenario_recomputes_both_weeks(self):
        a = self.db.publish([company()], SESSION, MONDAY)
        b = self.db.publish([company()], SESSION, MONDAY + timedelta(days=7), self.opts)
        data = self.db.read(b)
        s = DCFSettings(margin_of_safety=0.90)
        view = self.db.view(b, s)
        row = view["rows"][0]
        self.assertNotEqual(row["action"], "Buy")
        self.assertNotIn("score", row)
        self.assertEqual(row["previous"]["entry"], row["entry"])
        self.assertEqual(view["prior_picks"], [])
        self.assertEqual(
            row["dcf"]["base"]["fair"], self.db.read(a)["rows"][0]["dcf"]["base"]["fair"]
        )
        self.assertEqual(self.db.read(b), data)
        self.assertEqual(self.db.defaults(), DEFAULT)

    def test_screener_detail_and_validation(self):
        self.db.publish(
            [
                company(),
                company(symbol="OLD", close_date="2026-01-01"),
                company(symbol="FAIL", growth=None),
            ],
            SESSION,
            MONDAY,
        )
        c = self.client
        self.assertIn("Securities Analysis", c.get("/").text)
        q = self.opts.model_dump()
        rows = c.get("/api/reports/1", params=q).json()["rows"]
        self.assertEqual([x["below_dcf_limit"] for x in rows], [True, False, True])
        self.assertEqual(rows[2]["action"], "Review")
        note = c.get("/api/reports/1/FIX", params=q).json()
        self.assertEqual(rows[0]["threshold"], note["dcf"]["base"]["threshold"])
        self.assertIn("8 years", note["note"]["plan"])
        self.assertEqual(c.get("/api/reports/1").json()["assumptions"], DEFAULT.model_dump())
        for field in [
            dict(years=0),
            dict(years=2.2),
            dict(years=31),
            dict(required_return=0.025),
            dict(required_return="nan"),
            dict(required_return=0.10001),
            dict(margin_of_safety=1),
            dict(other=0),
        ]:
            self.assertEqual(c.get("/api/reports/1", params=field).status_code, 422, field)
        self.assertEqual(
            c.get(
                "/api/reports/1", params=dict(years=30, required_return=0.0251, margin_of_safety=0)
            ).status_code,
            200,
        )

    def test_opt_in_and_restart(self):
        c = self.client
        opts = self.opts.model_dump()
        self.assertEqual(c.put("/api/settings/dcf", json=opts).status_code, 403)
        self.assertEqual(
            c.put("/api/settings/dcf", json=opts, headers={"X-Research": "settings"}).status_code,
            200,
        )
        saved = []

        def fetch(now, progress, on_row, settings):
            saved.append(settings)
            return [company()], SESSION

        service = Service(Archive(self.db.path), fetch=fetch)
        self.assertTrue(service.start(MONDAY, automatic=True))
        service.worker.join(timeout=3)
        self.assertEqual(saved, [self.opts])
        self.assertEqual(self.db.read(1)["assumptions"], opts)
        self.service.fetch = fetch
        self.assertEqual(
            c.post(
                "/api/refresh", headers={"X-Research": "refresh"}, json=DEFAULT.model_dump()
            ).status_code,
            202,
        )
        self.service.worker.join(timeout=3)
        self.assertEqual(self.db.read(2)["assumptions"], DEFAULT.model_dump())
        self.assertEqual(self.db.defaults(), self.opts)
