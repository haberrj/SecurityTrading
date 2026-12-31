"""Integration suite. TEST_DATABASE_URL must point to a disposable PostgreSQL cluster."""

import os
import secrets
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.error import HTTPError

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from research.analysis import analyze_batch
from research.app import create_app
from research.archive import Archive
from research.bootstrap import ROLES, grants
from research.database import Market, migrate
from research.ingestion import ingest
from research.market import snapshot
from research.migration import import_sqlite
from research.network import DirectOnly, snapshot_url
from research.report import build
from research.runs import LostLease, Run
from research.scenarios import calculate
from research.service import Service
from research.valuation import DCFSettings
from research.watchdog import Checkpoints, Paused, Watchdog
from tests.test_models import SESSION, company
from tests.test_service import MONDAY
from tests.test_sources import HEADER, NOW, estimate, filings, quotes


class SourceTests(TestCase):
    def test_direct_finviz(self):
        self.assertEqual(snapshot_url("BRK.B"), "https://finviz.com/quote?t=BRK-B")
        self.assertIsNotNone(snapshot(estimate("AAPL"), "AAPL", NOW)["eps"])
        self.assertIsNone(DirectOnly().redirect_request(None, None, 301, "", {}, "/quote?t=AAPL"))


@skipUnless(os.getenv("TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class Pipeline(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = os.environ["TEST_DATABASE_URL"]
        cls.name = "test_research_" + secrets.token_hex(5)
        with psycopg.connect(cls.root, autocommit=True) as db:
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.name)))
        cls.url = make_conninfo(cls.root, dbname=cls.name)
        cls.urls = {
            role: make_conninfo(
                cls.url,
                user="st_" + role,
                password=os.environ.get("TEST_ROLE_PASSWORD") or secrets.token_hex(24),
            )
            for role in ROLES
        }
        with psycopg.connect(cls.url) as db:
            migrate(db)
            grants(db, cls.urls)
        cls.tmp = TemporaryDirectory()
        path = Path(cls.tmp.name) / "legacy"
        cls.archives = {role: Market(path, url) for role, url in cls.urls.items()}

    @classmethod
    def tearDownClass(cls):
        for archive in cls.archives.values():
            archive.pool.close()
        cls.tmp.cleanup()
        with psycopg.connect(cls.root, autocommit=True) as db:
            db.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(cls.name)))

    def setUp(self):
        self.db = self.enterContext(psycopg.connect(self.url, autocommit=True))
        self.db.execute(
            "TRUNCATE reports,inputs,batches,quote_versions,observations,failures,scenarios,job_history,jobs,budgets,imports,preferences,events,quotes,sources RESTART IDENTITY CASCADE"
        )
        self.enterContext(
            patch.dict(
                os.environ,
                {"APP_ENV": "development", "MARKET_URL": "", "UNIVERSES": "sp500"},
            )
        )
        self.web = self.archives["dashboard"]
        self.worker = self.archives["ingestion"]
        self.analysis = self.archives["analysis"]

    def dispatch(self, archive, name, fn):
        self.db.execute("UPDATE jobs SET due=0 WHERE name=%s", (name,))
        run = Run(archive.pool, name, name)
        run.execute(fn)
        return run

    def publish(self, rows):
        def source(now, progress, client, on_row):
            for r in rows:
                on_row(r, SESSION)
            progress(len(rows), len(rows))
            return rows, SESSION

        with patch("research.ingestion.collect", source):
            self.dispatch(self.worker, "ingestion", lambda job: ingest(self.worker, job, MONDAY))
        return self.dispatch(
            self.analysis,
            "analysis",
            lambda job: analyze_batch(self.analysis, job, MONDAY),
        )

    def test_immutable_publication_and_incremental_equivalence(self):
        rows = [company(), company(symbol="B", cik="2", price=60)]
        self.publish(rows)
        report = self.web.read(1)
        self.assertEqual(report["rows"], build(rows, SESSION)["rows"])
        self.publish(rows)
        self.assertEqual(len(self.web.index()), 1)
        rows[1]["price"] = 82
        job = self.publish(rows)
        self.assertEqual(job.stats["changed"], 1)
        self.assertEqual(self.web.read(2)["rows"], build(rows, SESSION)["rows"])
        self.assertEqual(self.web.read(1), report)
        with self.web.pool.connection() as db:
            with (
                self.assertRaises(psycopg.errors.InsufficientPrivilege),
                db.transaction(),
            ):
                db.execute("DELETE FROM reports")
            with (
                self.assertRaises(psycopg.errors.InsufficientPrivilege),
                db.transaction(),
            ):
                db.execute("UPDATE jobs SET due=0")

    def test_only_calculator_can_fill_cache(self):
        with self.web.pool.connection() as db:
            for stmt in (
                "UPDATE scenarios SET state='ready'",
                "INSERT INTO scenarios(key,data) VALUES ('fake',NULL)",
                "DELETE FROM scenarios",
            ):
                with (
                    self.assertRaises(psycopg.errors.InsufficientPrivilege),
                    db.transaction(),
                ):
                    db.execute(stmt)
        with self.archives["calculation"].pool.connection() as db:
            with (
                self.assertRaises(psycopg.errors.InsufficientPrivilege),
                db.transaction(),
            ):
                db.execute("SELECT * FROM observations")

    def test_no_web_ingestion_and_private_scenarios(self):
        self.publish([company()])
        with (
            patch("research.network.urlopen", side_effect=AssertionError),
            patch("research.feeds.remote", side_effect=AssertionError),
        ):
            a = self.enterContext(TestClient(create_app(Service(self.web))))
            b = self.enterContext(TestClient(create_app(Service(self.web))))
            self.assertEqual(a.get("/api/status").json()["reports"][0]["id"], 1)
            self.assertEqual(
                a.post("/api/refresh", headers={"X-Research": "refresh"}).status_code,
                410,
            )
            self.assertEqual(a.get("/api/v1/market").status_code, 200)
            self.assertEqual(a.get("/api/reports/1").status_code, 200)
            headers = {"X-Research": "web"}
            opts = DCFSettings(years=8).model_dump()
            url = "/api/v1/scenarios/"
            x = a.post(url + "1", headers=headers, json=opts).json()
            y = b.post(url + "1", headers=headers, json=opts).json()
            self.assertEqual(x["state"], "queued", x)
            self.assertNotEqual(x["job"], y["job"])
            self.assertEqual(b.get(url + x["job"]).status_code, 404)
            self.assertEqual(b.delete(url + x["job"], headers=headers).status_code, 404)
            self.assertTrue(calculate(self.archives["calculation"]))
            self.assertFalse(calculate(self.archives["calculation"]))
            self.assertEqual(a.get(url + x["job"]).json()["state"], "ready")
            self.assertEqual(a.delete(url + x["job"], headers=headers).status_code, 200)
            self.assertEqual(b.get(url + y["job"]).json()["state"], "ready")
            self.assertEqual(
                b.get("/api/v1/reports/1/FIX", params=opts).json()["assumptions"], opts
            )
            self.assertEqual(a.get("/api/reports/1").json()["assumptions"]["years"], 5)
            self.assertEqual(self.db.execute("SELECT count(*) FROM batches").fetchone()[0], 1)

    def test_cold_preview_has_no_rankings_and_preserves_partial_batch(self):
        def incomplete(now, progress, client, on_row):
            on_row(company(), SESSION)
            progress(1, 5)
            raise ValueError("coverage")

        with (
            patch("research.ingestion.collect", incomplete),
            self.assertRaises(ValueError),
        ):
            self.dispatch(self.worker, "ingestion", lambda job: ingest(self.worker, job, MONDAY))
        with TestClient(create_app(Service(self.web))) as client:
            info = client.get("/api/status").json()
            self.assertEqual(info["available"], 1)
            self.assertIn("delayed", info["error"])
            preview = client.get("/api/v1/reports/0").json()
            self.assertTrue(preview["provisional"])
            self.assertFalse(preview["picks"])
            self.assertIsNone(preview["rows"][0]["fair"])
            self.assertEqual(
                client.post(
                    "/api/v1/scenarios/0", json={}, headers={"x-research": "web"}
                ).status_code,
                404,
            )
        self.dispatch(
            self.analysis,
            "analysis",
            lambda job: analyze_batch(self.analysis, job, MONDAY),
        )
        self.assertFalse(self.web.index())

    def test_licensed_paging_and_filtering(self):
        import json

        row = company(
            security_id="one",
            instrument="equity",
            currency="USD",
            universes=["sp500"],
            asof="2026-12-24T18:00:00Z",
        )
        source = dict(
            session=SESSION,
            total=2,
            items=[row, dict(row, security_id="two", symbol="OTHER", cik="3")],
        )
        with (
            patch.dict(
                os.environ,
                MARKET_URL="https://feed.example",
                MARKET_TOKEN="mock",
                DISPLAY_RIGHTS="1",
            ),
            patch("research.watchdog.remote", return_value=json.dumps(source).encode()),
        ):
            self.dispatch(self.worker, "ingestion", lambda job: ingest(self.worker, job, MONDAY))
        self.dispatch(
            self.analysis,
            "analysis",
            lambda job: analyze_batch(self.analysis, job, MONDAY),
        )
        with TestClient(create_app(Service(self.web))) as c:
            self.assertEqual(c.get("/api/v1/screener/1?limit=1").json()["next_offset"], 1)
            self.assertEqual(
                c.get("/api/v1/screener/1?symbol=ot").json()["rows"][0]["symbol"],
                "OTHER",
            )
            self.assertEqual(c.get("/api/v1/screener/1?limit=100000").status_code, 422)
            self.assertEqual(c.get("/api/v1/reports/1").json(), c.get("/api/reports/1").json())

    def test_watchdog_and_recovery(self):
        w = Watchdog(self.worker.pool)
        w.reserve("test", 0)
        w.result(
            "test",
            HTTPError("https://example.org", 429, "", {"Retry-After": "60"}, None),
        )
        with self.assertRaises(Paused):
            w.reserve("test", 0)
        with patch.dict(os.environ, PROVIDER_LIMITS='{"quota":{"daily_limit":1}}'):
            w.reserve("quota", 0)
            with self.assertRaises(Paused):
                w.reserve("quota", 0)
        j = Run(self.worker.pool, "ingestion", "ingestion")
        self.assertTrue(j.claim())
        new = Run(self.worker.pool, "ingestion", "ingestion")
        self.assertFalse(new.claim())
        self.db.execute("UPDATE jobs SET lease=0")
        self.assertTrue(new.claim())
        with self.assertRaises(LostLease):
            j.progress(1, 1)
        with (
            patch.dict(
                os.environ,
                MARKET_URL="https://one.example",
                FALLBACK_URL="https://two.example",
                MARKET_TOKEN="mock",
                FALLBACK_TOKEN="mock",
                DISPLAY_RIGHTS="1",
                FALLBACK_APPROVED="1",
                PROVIDER_ROUTES='{"quotes":["MARKET","FALLBACK"]}',
            ),
            patch(
                "research.watchdog.remote",
                side_effect=[TimeoutError(), b'{"items":[]}'],
            ),
        ):
            self.assertEqual(
                w.gateway("quotes", lambda fetch, name: (fetch("quotes"), name))[1],
                "FALLBACK",
            )

    def test_asof_quote_correction_and_report(self):
        from datetime import timedelta

        self.publish([company(security_id="class-A")])
        self.assertIsNone(self.web.as_of("class-A", MONDAY - timedelta(seconds=1)))
        self.assertEqual(self.web.as_of("class-A", MONDAY)["report"], 1)
        data = dict(
            symbol="FIX",
            price=20,
            prior=18,
            currency="USD",
            asof=MONDAY.isoformat(),
            session=SESSION,
            delay_minutes=15,
        )
        writer = Service(self.worker).jobs.store
        reader = Service(self.web).jobs.store
        now = int(MONDAY.timestamp())
        writer.update_quotes([data], now + 1)
        writer.update_quotes([dict(data, price=30)], now + 3)
        self.assertEqual(reader.quotes(now), {})
        self.assertEqual(reader.quotes(now + 2)["FIX"]["price"], 20)
        self.assertEqual(reader.quotes(now + 4)["FIX"]["price"], 30)
        self.assertEqual(self.web.read(1)["rows"][0]["price"], 50)
        self.assertTrue(reader.recent_runs())
        self.assertEqual(reader.providers(), [])

    def test_migration_rollback_then_retry(self):
        with TemporaryDirectory() as tmp:
            old = Archive(Path(tmp) / "prior")
            old.publish([company()], SESSION, MONDAY)
            old.publish([company(price=55)], SESSION, MONDAY)
            import research.migration as migration

            save = migration.save_report

            def interrupt(*args, **kw):
                if kw["legacy_id"] == 2:
                    raise RuntimeError("interrupted import")
                return save(*args, **kw)

            with (
                self.assertRaises(RuntimeError),
                self.db.transaction(),
                patch.object(migration, "save_report", interrupt),
            ):
                import_sqlite(self.db, old.path)
            self.assertFalse(self.web.index())
            self.assertIsNone(self.web.summary())
            with self.db.transaction():
                import_sqlite(self.db, old.path)
            self.assertEqual(self.web.read(2), old.read(2))

    def test_watchdog_circuit_recovery_and_redaction(self):
        watch = Watchdog(self.worker.pool)
        for code in (301, 403, 500, 502, 503, 504):
            failure = HTTPError("https://example.org/secret", code, "private", {}, None)
            with self.assertRaises(HTTPError):
                watch.request("example.org", lambda: (_ for _ in ()).throw(failure), 0)
        with self.assertRaises(Paused):
            watch.reserve("example.org", 0)
        diagnostic = Service(self.web).jobs.store.providers()[0]
        self.assertEqual(diagnostic["failure"], "504")
        self.assertNotIn("secret", str(diagnostic))
        self.db.execute("UPDATE budgets SET blocked=0")
        watch.request("example.org", lambda: True, 0)
        self.assertIsNone(Service(self.web).jobs.store.providers()[0]["failure"])

    def test_atomic_publication_and_duplicate_suppression(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        import research.analysis as analysis

        self.publish([company()])
        inside = Event()
        release = Event()
        save = analysis.save_report

        def pending(*args, **kwargs):
            result = save(*args, **kwargs)
            inside.set()
            if not release.wait(5):
                raise TimeoutError()
            return result

        with patch.object(analysis, "save_report", pending), ThreadPoolExecutor(1) as threads:
            writing = threads.submit(self.publish, [company(price=55)])
            try:
                self.assertTrue(inside.wait(5))
                self.assertFalse(Run(self.analysis.pool, "analysis", "analysis").claim())
                self.assertEqual(self.web.index()[0]["id"], 1)
                self.assertIsNone(self.web.read(2))
            finally:
                release.set()
            writing.result()
        self.assertEqual(self.web.read(2)["rows"][0]["price"], 55)

    def test_upgrade_roundtrip(self):
        with TemporaryDirectory() as tmp:
            old = Archive(Path(tmp) / "archive")
            old.publish([company()], SESSION, MONDAY)
            old.save_defaults(DCFSettings(years=9))
            with self.db.transaction():
                dry = import_sqlite(self.db, old.path, True)
            self.assertFalse(self.web.index())
            with self.db.transaction():
                self.assertEqual(import_sqlite(self.db, old.path), dry)
                self.assertEqual(import_sqlite(self.db, old.path), dry)
            self.assertEqual(self.web.read(1), old.read(1))
            self.assertEqual(self.web.defaults(), old.defaults())

    def test_cold_warm_and_coverage_failure(self):
        calls = []

        def get(client, url):
            calls.append(url)
            if "constituents.csv" in url:
                return (
                    HEADER + "".join(f"T{i},Firm,Energy,Oil,{i % 500 + 1}\n" for i in range(503))
                ).encode()
            if "chart" in url:
                return quotes(url.split("?")[0].split("/")[-1])
            if "finviz" in url:
                return estimate(url.split("=")[-1])
            return filings(int(url.split("CIK")[-1].split(".")[0]))

        def load():
            self.dispatch(self.worker, "ingestion", lambda job: ingest(self.worker, job, NOW))

        with patch.object(Checkpoints, "get", get):
            load()
            self.assertEqual(len(calls), 1508)
            self.dispatch(
                self.analysis,
                "analysis",
                lambda job: analyze_batch(self.analysis, job, NOW),
            )
            self.assertEqual(len(self.web.read(1)["rows"]), 503)
            calls.clear()
            load()
            self.assertEqual(len(calls), 0)
            self.db.execute("UPDATE observations SET expires=0 WHERE kind='estimates'")
            with (
                patch.object(Checkpoints, "get", side_effect=HTTPError("x", 301, "", {}, None)),
                self.assertLogs("research.collect") as logs,
            ):
                with self.assertRaisesRegex(ValueError, "Feed outage"):
                    load()
            self.assertTrue(any("status=301" in msg for msg in logs.output))
            self.assertEqual(self.web.index()[0]["id"], 1)
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM batches WHERE complete").fetchone()[0],
                2,
            )

    @skipUnless(os.getenv("TEST_BROKER_URL"), "requires disposable Redis broker")
    def test_headless_ingest_analysis_and_recovery(self):
        import subprocess
        import sys

        tmp = Path(self.enterContext(TemporaryDirectory()))
        workers = []

        def start(role):
            env = dict(
                os.environ,
                CELERY_BROKER_URL=os.environ["TEST_BROKER_URL"],
                RESEARCH_DATABASE_URL=self.urls.get(role, ""),
                WORKER_ROLE=role,
                WORKER_READY_FILE=str(tmp / (role + str(len(workers)))),
                SCHEDULED="1",
                BACKGROUND="0",
            )
            cmd = [sys.executable, "-m", "tests.headless"]
            if role == "scheduler":
                cmd.extend(["beat", "--schedule=" + str(tmp / "beat")])
            else:
                cmd.extend(
                    [
                        "worker",
                        "-P",
                        "solo",
                        "-Q",
                        role,
                        "-c",
                        "1",
                        "--without-gossip",
                        "--without-mingle",
                    ]
                )
            worker = subprocess.Popen(cmd, env=env)
            workers.append(worker)
            return worker, env

        def wait_until(condition):
            for _ in range(160):
                if condition():
                    return
                time.sleep(0.25)
            self.fail("Timed out waiting for headless worker")

        try:
            # There is no API process. A stalled claim simulates a previous dead worker.
            self.assertTrue(Run(self.worker.pool, "ingestion", "ingestion").claim())
            first, env = start("ingestion")
            start("analysis")
            start("scheduler")
            wait_until(lambda: Path(env["WORKER_READY_FILE"]).exists())
            subprocess.run(
                [sys.executable, "-m", "research.tasks"], env=env, check=True, timeout=12
            )
            first.kill()
            first.wait(timeout=10)
            start("ingestion")
            self.db.execute("UPDATE jobs SET lease=0 WHERE name='ingestion'")
            wait_until(lambda: bool(self.web.index()))
            self.assertEqual(self.web.read(1)["picks"], ["FIX"])
            self.assertEqual(len(self.web.index()), 1)
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM batches WHERE complete").fetchone()[0], 1
            )
            self.assertTrue(
                any(x["outcome"] == "expired" for x in Service(self.web).jobs.store.recent_runs())
            )
        finally:
            for proc in reversed(workers):
                if proc.poll() is None:
                    proc.terminate()
            for proc in workers:
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

    @skipUnless(os.getenv("TEST_BROKER_URL"), "requires disposable Redis broker")
    def test_real_worker_and_beat(self):
        import subprocess
        import sys

        self.publish([company()])
        client = self.enterContext(TestClient(create_app(Service(self.web))))
        with TemporaryDirectory() as tmp:
            env = dict(
                os.environ,
                CELERY_BROKER_URL=os.environ["TEST_BROKER_URL"],
                RESEARCH_DATABASE_URL=self.urls["calculation"],
                SCHEDULED="0",
                BACKGROUND="0",
            )
            cmd = [sys.executable, "-m", "celery", "-A", "research.tasks:app"]
            processes = []
            try:
                for role, opts in [
                    (
                        "calculation",
                        [
                            "worker",
                            "-Q",
                            "calculation",
                            "-c",
                            "1",
                            "--without-gossip",
                            "--without-mingle",
                        ],
                    ),
                    ("scheduler", ["beat", "--schedule=" + tmp + "/beat"]),
                ]:
                    processes.append(subprocess.Popen(cmd + opts, env=dict(env, WORKER_ROLE=role)))
                job = client.post(
                    "/api/v1/scenarios/1",
                    headers={"X-Research": "web"},
                    json={"years": 7},
                ).json()["job"]
                for _ in range(60):
                    if client.get("/api/v1/scenarios/" + job).json()["state"] == "ready":
                        break
                    time.sleep(0.25)
                else:
                    self.fail("Celery did not deliver the scheduled calculation")
                self.assertEqual(
                    client.get("/api/reports/1/FIX?years=7").json()["assumptions"]["years"],
                    7,
                )
            finally:
                for process in reversed(processes):
                    process.terminate()
                    process.wait(timeout=15)

    def test_backup_restore_and_reject_overwrite(self):
        from cryptography.fernet import Fernet

        from research import recovery
        from research.database import pool
        from research.vault import Vault

        with (
            patch.dict(os.environ, BACKUP_KEY=Fernet.generate_key().decode()),
            TemporaryDirectory() as tmp,
        ):
            self.publish([company()])
            target = Path(tmp) / "backup"
            archive = Market(Path(tmp) / "accounts", self.url)
            v = Vault(archive)
            recovery.backup(self.web, v, target)
            with self.assertRaises(ValueError):
                recovery.restore(archive, v, target)
            self.db.execute(
                "TRUNCATE reports,inputs,batches,quote_versions,observations,failures,scenarios,job_history,jobs,budgets,imports,preferences,events,quotes,sources RESTART IDENTITY CASCADE"
            )
            recovery.restore(archive, v, target)
            self.assertEqual(self.web.read(1)["picks"], ["FIX"])
            pool(self.url).close()
