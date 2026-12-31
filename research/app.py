"""Same-origin research API and dashboard. Run one Uvicorn worker."""

import os
import threading
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import accounts, billing, delivery, intelligence, operations, workspace
from .archive import Archive
from .contracts import Detail, Report, Status
from .security import BoundedBody
from .service import Service
from .valuation import DCFSettings
from .vault import Vault, environment

WEB = Path(__file__).resolve().parent.parent / "web"


def create_app(service=None):
    if service is None:
        service = Service(
            Archive(os.getenv("RESEARCH_DB", "data/research.sqlite3")),
            scheduled=os.getenv("SCHEDULED", "1") != "0",
        )

    @asynccontextmanager
    async def lifespan(app):
        service.stop.clear()
        timer = threading.Thread(target=service.schedule, daemon=True)
        threads = []
        if service.scheduled:
            threads.append(timer)
        if os.getenv("BACKGROUND", "1" if service.scheduled else "0") == "1":
            threads.append(
                threading.Thread(
                    target=service.jobs.work,
                    args=(
                        "monitor",
                        lambda: operations.incidents(service, app.state.vault),
                        service.stop,
                        300,
                    ),
                    daemon=True,
                    name="monitor",
                )
            )
            for name, task, period in service.jobs.tasks(app.state.vault):
                threads.append(
                    threading.Thread(
                        target=service.jobs.work,
                        args=(name, task, service.stop, period),
                        daemon=True,
                        name=name,
                    )
                )
        for thread in threads:
            thread.start()
        yield
        service.stop.set()
        for thread in threads:
            thread.join(timeout=2)

    if environment() == "production":
        from .release import check

        check()
    app = FastAPI(
        title="Securities Analysis",
        version="1.0.0",
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.vault = Vault(service.archive)
    app.state.service = service
    app.add_middleware(BoundedBody)
    app.middleware("http")(operations.middleware)
    for module in (accounts, delivery, workspace, billing, intelligence, operations):
        app.include_router(module.router)
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'"
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def dashboard():
        return FileResponse(WEB / "index.html")

    @app.get("/about")
    def about():
        return FileResponse(WEB / "about.html")

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/api/v1/status", response_model=Status)
    @app.get("/api/status")
    def status():
        return service.status()

    # Published report IDs are immutable. Reuse scenarios when opening research
    # notes, keeping working memory bounded and incomplete screens uncached.
    archived = lru_cache(maxsize=3)(service.archive.view)

    def report_for(report_id, request, settings):
        if report_id == 0:
            if request.query_params:
                raise HTTPException(409, "Wait until the current screen is complete.")
            data = service.preview()
        else:
            data = archived(report_id, settings if request.query_params else None)
        if not data:
            # A requested future ID could subsequently be published.
            archived.cache_clear()
            raise HTTPException(404, "Report unavailable")
        return data

    @app.get("/api/v1/reports/{report_id}", response_model=Report)
    @app.get("/api/reports/{report_id}")
    def report(
        report_id: int, request: Request, settings: Annotated[DCFSettings, Query()]
    ):
        data = report_for(report_id, request, settings)
        compact = []
        fields = (
            "symbol",
            "name",
            "sector",
            "industry",
            "action",
            "price",
            "close_date",
            "week_change",
            "mos",
            "upside",
            "annualized",
            "entry",
            "yield_rate",
            "payout",
            "cash_payout",
            "drawdown",
            "sleeper",
            "income_pick",
            "score",
            "cap",
            "eps",
            "pe",
            "growth",
            "conversion",
            "financial_date",
            "currency",
            "exchange",
            "security_id",
            "universes",
            "instrument",
            "fund",
            "debt_equity",
            "roic",
            "margin",
            "revenue_growth",
            "eps_change",
            "long_debt_to_cash",
            "high",
            "low",
            "cautions",
            "issues",
            "previous",
        )
        for r in data["rows"]:
            model = r["dcf"]
            compact.append(
                dict(
                    {k: r.get(k) for k in fields},
                    trend=[v for _, v in r.get("history", [])],
                    legacy=r["legacy"],
                    fair=model["base"]["fair"] if model else None,
                    threshold=model["base"]["threshold"] if model else None,
                    below_dcf_limit=bool(
                        model
                        and r.get("close_date") == data["session"]
                        and r.get("price")
                        and r["price"] < model["base"]["threshold"]
                    ),
                    hypothesis=r["note"]["hypothesis"],
                )
            )
        return dict(data, rows=compact)

    @app.get(
        "/api/v1/reports/{report_id}/{symbol}",
        response_model=Detail,
        response_model_exclude_unset=True,
    )
    @app.get("/api/reports/{report_id}/{symbol}")
    def detail(
        report_id: int,
        symbol: str,
        request: Request,
        settings: Annotated[DCFSettings, Query()],
    ):
        data = report_for(report_id, request, settings)
        for row in data["rows"]:
            if row["symbol"] == symbol.upper():
                return dict(
                    row,
                    retrieved=data["started"],
                    session=data["session"],
                    assumptions=data["assumptions"],
                )
        raise HTTPException(404, "No such constituent in this report")

    def check_origin(request, action):
        if request.headers.get("x-research") != action:
            raise HTTPException(403, "Use the same-origin dashboard")

    @app.put("/api/settings/dcf")
    def update_defaults(request: Request, settings: DCFSettings):
        check_origin(request, "settings")
        service.archive.save_defaults(settings)
        return settings

    @app.post("/api/refresh", status_code=202)
    def refresh(request: Request, settings: DCFSettings | None = None):
        check_origin(request, "refresh")
        if not service.start(settings=settings):
            raise HTTPException(409, "A refresh is already running")
        return {"started": True}

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app
