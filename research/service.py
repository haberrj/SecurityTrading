"""Read-only status and provisional data. Scheduling lives outside the API."""

import time
from datetime import datetime

from .archive import BERLIN
from .jobs import Jobs
from .valuation import DEFAULT


class Service:
    def __init__(self, archive, scheduled=True):
        self.archive = archive
        self.jobs = Jobs(archive)
        self.shared = hasattr(archive, "pool")
        self.scheduled = self.shared and scheduled

    def preview(self):
        return self.archive.preview() if self.shared else None

    def status(self):
        jobs = self.jobs.store.jobs()
        now = time.time()
        stages = [jobs[n] for n in ("ingestion", "analysis") if n in jobs]
        active = next((x for x in stages if x["lease"] > now), None)
        failed = next((x for x in stages if x["error"]), None)
        task = active or failed or (stages[0] if stages else {})
        batch = self.archive.summary() if self.shared else None
        due = task.get("due")
        error = None
        if failed:
            error = f"{failed['name'].capitalize()} {failed['stage']} ({failed['error']}). Last published research is retained."
        elif task.get("lease") and task["lease"] <= now:
            error = "Worker lease expired. Awaiting recovery."
        return dict(
            running=bool(active),
            scheduled=self.scheduled,
            stage=task.get("name", "scheduled") if active else task.get("stage", "waiting"),
            error=error,
            completed=task.get("completed", 0),
            total=task.get("total", 0),
            available=batch[3] if batch else 0,
            coverage=task.get("coverage"),
            batch=batch[0] if batch else None,
            defaults=self.archive.defaults().model_dump(),
            standard=DEFAULT.model_dump(),
            active=None,
            next_run=datetime.fromtimestamp(due, BERLIN).isoformat() if due else "",
            reports=self.archive.index(),
            jobs={
                j["name"]: {
                    k: j[k]
                    for k in (
                        "stage",
                        "started",
                        "success",
                        "due",
                        "heartbeat",
                        "completed",
                        "total",
                        "available",
                        "coverage",
                    )
                }
                for j in stages
            },
        )
