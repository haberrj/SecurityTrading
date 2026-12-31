"""Reproducible, offline cold/warm measurements against disposable PostgreSQL."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from research.app import create_app
from research.scenarios import calculate, enqueue
from research.service import Service
from research.valuation import DCFSettings
from tests.test_models import company
from tests.test_pipeline import Pipeline as Harness


def run():
    Harness.setUpClass()
    try:
        for size in (503, 2000):
            test = Harness("test_immutable_publication_and_incremental_equivalence")
            test.setUp()
            try:
                rows = [
                    company(
                        symbol="F" + str(i),
                        cik=str(i),
                        cap=500000000,
                        history=[["2026-12-24", 50]] * 66,
                    )
                    for i in range(size)
                ]
                before = time.perf_counter()
                test.publish(rows)
                cold = time.perf_counter() - before
                before = time.perf_counter()
                test.publish(rows)
                warm = time.perf_counter() - before
                custom = DCFSettings(years=8)
                before = time.perf_counter()
                key, state = enqueue(test.web, 1, custom)
                assert state == "queued"
                assert calculate(test.archives["calculation"])
                elapsed = time.perf_counter() - before
                before = time.perf_counter()
                assert enqueue(test.web, 1, custom) == (key, "ready")
                reuse = time.perf_counter() - before
                stored = test.db.execute(
                    "SELECT pg_database_size(current_database()),octet_length(data) FROM scenarios WHERE key=%s",
                    (key,),
                ).fetchone()
                print(
                    json.dumps(
                        dict(
                            size=size,
                            cold=cold,
                            unchanged=warm,
                            scenario=elapsed,
                            reuse=reuse,
                            db_bytes=stored[0],
                            scenario_bytes=stored[1],
                        )
                    ),
                    flush=True,
                )
                with TestClient(create_app(Service(test.web))) as client:
                    for label, path in [
                        ("dashboard", "/api/reports/1"),
                        ("filter", "/api/v1/screener/1?sector=Industrials&limit=25"),
                        ("single_dcf", "/api/reports/1/F1?years=8"),
                    ]:

                        def measure(_):
                            start = time.perf_counter()
                            reply = client.get(path)
                            assert reply.is_success, reply.text[:150]
                            return time.perf_counter() - start

                        measure(0)
                        with ThreadPoolExecutor(4) as threads:
                            times = sorted(threads.map(measure, range(20)))
                        print(
                            json.dumps(
                                dict(
                                    name=label,
                                    clients=4,
                                    errors=0,
                                    p50=times[9],
                                    p95=times[18],
                                    p99=times[-1],
                                )
                            ),
                            flush=True,
                        )
                        deadline = 5 if label == "single_dcf" else 1
                        if times[18] > deadline:
                            raise AssertionError(f"{label} p95 above {deadline} seconds")
            finally:
                test.doCleanups()
    finally:
        Harness.tearDownClass()


if __name__ == "__main__":
    run()
