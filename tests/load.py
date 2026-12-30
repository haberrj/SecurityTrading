"""Local read smoke test against an isolated fixture."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient

from research.app import create_app
from research.archive import Archive
from research.service import Service
from tests.test_models import SESSION, company
from tests.test_service import MONDAY


def run():
    with TemporaryDirectory() as tmp:
        db = Archive(Path(tmp) / "market.sqlite3")
        db.publish([company(symbol=f"F{i}", cik=str(i)) for i in range(503)], SESSION, MONDAY)
        with TestClient(create_app(Service(db, scheduled=False))) as c:

            def read(i):
                start = perf_counter()
                r = c.get("/api/v1/reports/1" if i % 5 == 0 else "/api/v1/reports/1/F1")
                assert r.is_success and r.json()
                return perf_counter() - start

            read(0)
            with ThreadPoolExecutor(4) as pool:
                times = sorted(pool.map(read, range(40)))
            print(f"40 reads, four concurrent clients, p95 {times[37]:.3f}s")
            assert times[37] < 10


if __name__ == "__main__":
    run()
