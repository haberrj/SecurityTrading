"""Single-process refresh coordinator for the standalone app."""

import logging
import os
import threading
import time
from datetime import datetime, timedelta

from .archive import BERLIN, monday
from .collect import collect
from .jobs import Jobs, next_analysis
from .report import build
from .valuation import DEFAULT

log = logging.getLogger(__name__)


class Service:
    def __init__(self, archive, fetch=collect, scheduled=True):
        self.archive = archive
        self.jobs = Jobs(archive)
        self.recurring = fetch is collect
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
            jobs = self.jobs.store.jobs()
            due = jobs.get("analysis", {}).get("due")
            return dict(
                stage=jobs.get("analysis", {}).get("stage", "idle"),
                running=self.running,
                error=self.error,
                completed=self.completed,
                total=self.total,
                available=len(self.partial),
                scheduled=self.scheduled,
                defaults=self.archive.defaults().model_dump(),
                standard=DEFAULT.model_dump(),
                active=self.active_settings.model_dump() if self.running else None,
                next_run=datetime.fromtimestamp(due, BERLIN).isoformat()
                if due
                else (monday(datetime.now(BERLIN)) + timedelta(days=7)).isoformat(),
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
            if self.recurring and completed % 50 == 0:
                self.jobs.stage("analysis", "ingestion")

    def on_row(self, row, session):
        with self.lock:
            self.partial.append(row)
            self.session = session

    def run(self, now, settings, automatic):
        try:
            extra = {}
            if (
                self.recurring
                and automatic
                and not os.getenv("MARKET_URL")
                and os.getenv("APP_ENV", "development") == "development"
            ):
                from .network import CachedHTTP

                extra["client"] = CachedHTTP(self.archive.path)
            rows, session = self.fetch(
                now, self.progress, on_row=self.on_row, settings=settings, **extra
            )
            if self.recurring:
                self.jobs.stage("analysis", "valuation")
            self.archive.publish(rows, session, now, settings)
            if self.recurring:
                self.jobs.finish("analysis", next_analysis(datetime.now(BERLIN)).timestamp())
            with self.lock:
                self.partial.clear()
        except Exception as exc:
            log.error("Unable to publish research %s", type(exc).__name__)
            if self.recurring:
                self.jobs.finish("analysis", 0, type(exc).__name__)
            with self.lock:
                self.error = (
                    str(exc)
                    if isinstance(exc, ValueError) and not self.recurring
                    else (
                        f"Refresh failed ({type(exc).__name__}). Check data access and server logs."
                    )
                )
                self.retry_after = 0 if self.recurring else time.monotonic() + 3600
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
                if (
                    not self.recurring
                    and reports
                    and reports[0]["week"] >= monday(now).date().isoformat()
                ):
                    return False
            if self.recurring and not self.jobs.claim(
                "analysis", int(now.timestamp()), 600, manual=not automatic
            ):
                return False
            self.active_settings = settings or self.archive.defaults()
            self.running, self.error = True, None
            self.completed = self.total = 0
            self.started = now.isoformat(timespec="seconds")
            self.worker = threading.Thread(
                target=self.run, args=(now, self.active_settings, automatic), daemon=True
            )
            self.worker.start()
            return True

    def schedule(self):
        while not self.stop.is_set():
            try:
                self.start(automatic=True)
            except Exception as exc:
                log.error("Analysis scheduler %s", type(exc).__name__)
            self.stop.wait(30)
