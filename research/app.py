"""Same-origin research API and dashboard. Run one Uvicorn worker."""

import os
import threading
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .archive import Archive
from .service import Service
from .valuation import DCFSettings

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
        if service.scheduled:
            timer.start()
        yield
        service.stop.set()
        if timer.is_alive():
            timer.join(timeout=2)

    app = FastAPI(title="SecurityTrading", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def dashboard():
        return FileResponse(WEB / "index.html")

    @app.get("/health")
    def health():
        return {"ok": True}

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

    @app.get("/api/reports/{report_id}")
    def report(report_id: int, request: Request, settings: Annotated[DCFSettings, Query()]):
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

    @app.get("/api/reports/{report_id}/{symbol}")
    def detail(
        report_id: int, symbol: str, request: Request, settings: Annotated[DCFSettings, Query()]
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
        origin = request.headers.get("origin")
        if request.headers.get("x-research") != action or (
            origin and urlsplit(origin).netloc != request.headers.get("host")
        ):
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
