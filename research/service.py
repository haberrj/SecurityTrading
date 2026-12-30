"""Single-process refresh coordinator for the standalone app."""

import logging
import threading
import time
from datetime import datetime, timedelta

from .archive import BERLIN, monday
from .collect import collect
from .report import build
from .valuation import DEFAULT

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
        self.active_settings = None

    def status(self):
        with self.lock:
            return dict(
                running=self.running,
                error=self.error,
                completed=self.completed,
                total=self.total,
                available=len(self.partial),
                scheduled=self.scheduled,
                defaults=self.archive.defaults().model_dump(),
                standard=DEFAULT.model_dump(),
                active=self.active_settings.model_dump() if self.running else None,
                next_run=(monday(datetime.now(BERLIN)) + timedelta(days=7)).isoformat(),
                reports=self.archive.index(),
            )

    def preview(self):
        with self.lock:
            data, session, started = self.partial.copy(), self.session, self.started
            settings = self.active_settings
        if data:
            # No shortlist until all constituents have been attempted.
            return dict(
                build(data, session, settings=settings),
                id=0,
                provisional=True,
                picks=[],
                started=started,
            )
        return None

    def progress(self, completed, total):
        with self.lock:
            self.completed, self.total = completed, total

    def on_row(self, row, session):
        with self.lock:
            self.partial.append(row)
            self.session = session

    def run(self, now, settings):
        try:
            rows, session = self.fetch(now, self.progress, on_row=self.on_row, settings=settings)
            self.archive.publish(rows, session, now, settings)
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

    def start(self, now=None, automatic=False, settings=None):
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
            self.active_settings = settings or self.archive.defaults()
            self.running, self.error = True, None
            self.completed = self.total = 0
            self.started = now.isoformat(timespec="seconds")
            self.worker = threading.Thread(
                target=self.run, args=(now, self.active_settings), daemon=True
            )
            self.worker.start()
            return True

    def schedule(self):
        while not self.stop.is_set():
            self.start(automatic=True)
            self.stop.wait(30)
