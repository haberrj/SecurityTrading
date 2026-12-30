"""Single-process refresh coordinator for the standalone app."""

import logging
import threading
import time
from datetime import datetime, timedelta

from .archive import BERLIN, monday
from .collect import collect
from .report import build

log = logging.getLogger(__name__)


class Service:
    def __init__(self, archive, fetch=collect, scheduled=True):
        self.archive = archive
        self.fetch = fetch
        self.scheduled = scheduled
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.running = False
        self.retry_after = 0
        self.error = None
        self.completed = self.total = 0
        self.partial = []
        self.session = self.started = None

    def status(self):
        with self.lock:
            return dict(
                running=self.running,
                error=self.error,
                completed=self.completed,
                total=self.total,
                available=len(self.partial),
                scheduled=self.scheduled,
                next_run=(monday(datetime.now(BERLIN)) + timedelta(days=7)).isoformat(),
                reports=self.archive.index(),
            )

    def preview(self):
        with self.lock:
            data, session, started = self.partial.copy(), self.session, self.started
        if data:
            # No shortlist until all constituents have been attempted.
            return dict(build(data, session), id=0, provisional=True, picks=[], started=started)
        return None

    def progress(self, completed, total):
        with self.lock:
            self.completed, self.total = completed, total

    def on_row(self, row, session):
        with self.lock:
            self.partial.append(row)
            self.session = session

    def run(self, now):
        try:
            rows, session = self.fetch(now, self.progress, on_row=self.on_row)
            self.archive.publish(rows, session, now)
            with self.lock:
                self.partial.clear()
        except Exception as exc:
            log.exception("Unable to publish research")
            with self.lock:
                self.error = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else (
                        f"Refresh failed ({type(exc).__name__}). Check data access and server logs."
                    )
                )
                self.retry_after = time.monotonic() + 3600
                self.partial.clear()
        finally:
            with self.lock:
                self.running = False

    def start(self, now=None, automatic=False):
        now = now or datetime.now(BERLIN)
        with self.lock:
            if self.running:
                return False
            if automatic:
                if not self.scheduled or self.retry_after > time.monotonic():
                    return False
                reports = self.archive.index()
                if reports and reports[0]["week"] >= monday(now).date().isoformat():
                    return False
            self.running, self.error = True, None
            self.completed = self.total = 0
            self.started = now.isoformat(timespec="seconds")
            self.worker = threading.Thread(target=self.run, args=(now,), daemon=True)
            self.worker.start()
            return True

    def schedule(self):
        while not self.stop.is_set():
            self.start(automatic=True)
            self.stop.wait(30)
