"""Fixed Celery wakeups. The dashboard has neither a broker URL nor a producer."""

import os
import time
from functools import lru_cache
from pathlib import Path

from celery import Celery
from celery.signals import beat_init, worker_ready

from .database import open_archive
from .platformkit import environment, secret
from .runs import Run
from .service import Service

ROLE = os.getenv("WORKER_ROLE")
SCHEDULED = os.getenv("SCHEDULED", "1") == "1"
BACKGROUND = os.getenv("BACKGROUND") or str(int(SCHEDULED))
schedule = {"calculate": ("calculation", 2)}
if SCHEDULED:
    schedule.update(ingestion=("ingestion", 30), analysis=("analysis", 15))
if BACKGROUND == "1":
    schedule.update(
        alerts=("operations", 300),
        delivery=("operations", 30),
        monitor=("operations", 300),
    )
    if os.getenv("MARKET_URL"):
        schedule["quotes"] = ("ingestion", 60)
    if os.getenv("ENABLE_EVENTS") == "1":
        schedule["events"] = ("ingestion", 60)

broker = secret("CELERY_BROKER_URL")
if not broker:
    raise RuntimeError("A private Redis broker is required")
if environment() != "development":
    from urllib.parse import parse_qs, urlsplit

    parts = urlsplit(broker)
    if parts.scheme != "rediss" or parse_qs(parts.query).get("ssl_cert_reqs") != [
        "required"
    ]:
        raise RuntimeError("Deployed brokers require verified TLS")
    if ROLE == "ingestion" and (
        not os.getenv("MARKET_URL")
        or not secret("MARKET_TOKEN")
        or os.getenv("DISPLAY_RIGHTS") != "1"
    ):
        raise RuntimeError("Authorized market data credentials required")
app = Celery("research", broker=broker)
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    worker_enable_remote_control=False,
    worker_send_task_events=False,
    task_reject_on_worker_lost=False,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 21600},
    task_time_limit=18000,
    task_soft_time_limit=17970,
    timezone="UTC",
    beat_schedule={
        name: dict(
            task="research." + name,
            schedule=period,
            options={"queue": queue, "expires": period},
        )
        for name, (queue, period) in schedule.items()
    },
)


@worker_ready.connect
def ready(**kwargs):
    if os.getenv("WORKER_READY_FILE"):
        with Path(os.environ["WORKER_READY_FILE"]).open("x") as marker:
            marker.write(str(os.getpid()))


@beat_init.connect
def bootstrap(**kwargs):
    ready()
    if ROLE == "scheduler" and SCHEDULED:
        for name in ("ingestion", "analysis"):
            queue, period = schedule[name]
            app.send_task("research." + name, queue=queue, expires=period)


@lru_cache(maxsize=1)
def runtime():
    archive = open_archive()
    if not hasattr(archive, "pool"):
        raise RuntimeError("Workers require PostgreSQL")
    return Service(archive, scheduled=SCHEDULED)


def execute(name):
    service = runtime()
    archive = service.archive
    queue, _ = schedule[name]
    if ROLE != queue:
        raise PermissionError("Wrong task role")
    if name == "calculate":
        from .scenarios import calculate

        calculate(archive)
        return

    def run(job):
        if name == "ingestion":
            from .ingestion import ingest

            return ingest(archive, job)
        if name == "analysis":
            from .analysis import analyze_batch

            return analyze_batch(archive, job)
        if name in ("quotes", "events"):
            from .ingestion import events, quotes

            return (quotes if name == "quotes" else events)(service, job)
        from .delivery import alerts, deliver
        from .operations import incidents
        from .vault import Vault

        store = Vault(archive)
        if name == "delivery":
            deliver(store)
        elif name == "alerts":
            alerts(store, service.jobs.latest(), service.jobs.store)
        elif name == "monitor":
            incidents(service, store)
        return time.time() + schedule[name][1] - 1

    Run(archive.pool, name, queue).execute(run)


def register(name):
    @app.task(name="research." + name)
    def wake():
        try:
            execute(name)
        except Exception as exc:
            # Celery logs the exception including the message and traceback.
            # Never propagate provider URLs, response bodies or SQL details.
            raise RuntimeError(f"{name} failed ({type(exc).__name__})") from None


for name, (queue, _) in schedule.items():
    if ROLE == queue:
        register(name)


if __name__ == "__main__":
    os.kill(int(Path(os.environ["WORKER_READY_FILE"]).read_text()), 0)
    with app.connection_for_read(connect_timeout=3) as connection:
        connection.connect()
    if ROLE != "scheduler":
        runtime()
