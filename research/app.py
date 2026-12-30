"""Same-origin research API and dashboard. Run one Uvicorn worker."""

import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .archive import Archive
from .service import Service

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

    def report_for(report_id):
        data = service.preview() if report_id == 0 else service.archive.read(report_id)
        if not data:
            raise HTTPException(404, "Report unavailable")
        return data

    @app.get("/api/reports/{report_id}")
    def report(report_id: int):
        data = report_for(report_id)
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
                    hypothesis=r["note"]["hypothesis"],
                )
            )
        return dict(data, rows=compact)

    @app.get("/api/reports/{report_id}/{symbol}")
    def detail(report_id: int, symbol: str):
        data = report_for(report_id)
        for row in data["rows"]:
            if row["symbol"] == symbol.upper():
                return dict(row, retrieved=data["started"], session=data["session"])
        raise HTTPException(404, "No such constituent in this report")

    @app.post("/api/refresh", status_code=202)
    def refresh(request: Request):
        origin = request.headers.get("origin")
        if request.headers.get("x-research") != "refresh" or (
            origin and urlsplit(origin).netloc != request.headers.get("host")
        ):
            raise HTTPException(403, "Use the same-origin dashboard")
        if not service.start():
            raise HTTPException(409, "A refresh is already running")
        return {"started": True}

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app
