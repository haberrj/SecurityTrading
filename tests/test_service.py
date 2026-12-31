from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient

from research.app import create_app
from research.archive import BERLIN, Archive, monday
from research.service import Service
from tests.test_models import SESSION, company

MONDAY = datetime(2026, 12, 28, 9, tzinfo=BERLIN)


class ArchiveTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Archive(Path(tmp.name) / "test.sqlite3")

    def test_dst_and_monday_boundary(self):
        for month, day, utc in [(3, 23, 8), (3, 30, 7), (10, 19, 7), (10, 26, 8)]:
            due = datetime(2026, month, day, utc, tzinfo=timezone.utc)
            self.assertEqual(monday(due), due)
            self.assertEqual(
                monday(due - timedelta(seconds=1)).date(), (due - timedelta(days=7)).date()
            )
            self.assertEqual(monday(due + timedelta(days=5)), due)

    def test_prior_week_survives_manual_reruns(self):
        a = self.archive
        first = a.publish([company()], SESSION, MONDAY)
        prior = a.publish([company(price=55)], SESSION, MONDAY + timedelta(hours=1))
        next_week = MONDAY + timedelta(days=7)
        for hour in (0, 1):
            second = a.publish(
                [company(price=300, close_date="2026-12-31")],
                "2026-12-31",
                next_week + timedelta(hours=hour),
            )
            current = a.read(second)
            self.assertFalse(current["prior_picks"][0]["retained"])
            self.assertEqual(current["rows"][0]["previous"]["price"], 55)
        self.assertIsNone(a.read(prior)["previous_session"])
        self.assertEqual(a.read(first)["rows"][0]["price"], 50)
        with self.assertRaises(ValueError):
            a.publish([company()], SESSION, next_week)
        self.assertEqual(len(a.index()), 4)

    def test_web_cannot_dispatch_collection(self):
        service = Service(self.archive)
        with TestClient(create_app(service)) as c:
            headers = {"X-Research": "refresh"}
            self.assertEqual(c.get("/health").json(), {"ok": True})
            self.assertIn("Stock screener", c.get("/").text)
            self.assertEqual(c.get("/api/reports/1").status_code, 404)
            self.assertEqual(c.post("/api/refresh").status_code, 403)
            self.assertEqual(
                c.post(
                    "/api/refresh", headers={**headers, "origin": "https://elsewhere.invalid"}
                ).status_code,
                403,
            )
            self.assertEqual(c.post("/api/refresh", headers=headers).status_code, 410)
            self.assertEqual(self.archive.index(), [])
            self.assertEqual(c.get("/api/reports/0").status_code, 404)
            self.archive.publish([company()], SESSION, MONDAY)
            self.assertEqual(c.get("/api/reports/1").json()["picks"], ["FIX"])
            self.assertEqual(c.get("/api/reports/1/UNKNOWN").status_code, 404)
            note = c.get("/api/reports/1/fix").json()
            self.assertEqual(len(note["dcf"]["base"]["years"]), 5)
            self.assertIn("hypothesis", note["note"])
