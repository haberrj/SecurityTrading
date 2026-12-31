"""Same-origin research API and dashboard."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import (
    accounts,
    billing,
    delivery,
    intelligence,
    operations,
    scenarios,
    workspace,
)
from .contracts import Detail, Report, Status
from .database import open_archive
from .security import BoundedBody
from .service import Service
from .valuation import DCFSettings
from .vault import Vault, environment

WEB = Path(__file__).resolve().parent.parent / "web"


def create_app(service=None):
    if service is None:
        service = Service(
            open_archive(),
            scheduled=os.getenv("SCHEDULED", "1") != "0",
        )

    if environment() == "production":
        from .release import check

        check(web=True)
    app = FastAPI(
        title="Securities Analysis",
        version="1.0.0",
        openapi_url="/api/v1/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.state.vault = Vault(service.archive)
    app.state.service = service
    app.add_middleware(BoundedBody)
    app.middleware("http")(operations.middleware)
    for module in (accounts, delivery, workspace, billing, intelligence, operations, scenarios):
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
    def status(request: Request):
        data = service.status()
        if request.cookies.get("research_session") or request.cookies.get("research_guest"):
            with accounts.vault(request).tx() as t:
                user = accounts.current(t, request, False)
                identity = (
                    user["id"]
                    if user
                    else scenarios.owner(t, request)
                    if environment() == "development"
                    else None
                )
                if identity:
                    data["personal"] = t.get("dcf", identity, identity)
        return data

    # Published report IDs are immutable. Reuse scenarios when opening research
    # notes, keeping working memory bounded and incomplete screens uncached.
    archived = lru_cache(maxsize=3)(service.archive.view)

    def report_for(report_id, request, settings):
        if report_id == 0:
            if request.query_params:
                raise HTTPException(409, "Wait until the current screen is complete.")
            data = service.preview()
        else:
            data = archived(report_id, None)
            if data and request.query_params and data["assumptions"] != settings.model_dump():
                if hasattr(service.archive, "pool"):
                    with accounts.vault(request).tx() as t:
                        scenarios.owner(t, request)
                    data = scenarios.cached(service.archive, report_id, settings)
                    if data is None:
                        raise HTTPException(409, "Submit a calculation for this snapshot first.")
                else:
                    data = archived(report_id, settings)
        if not data:
            # A requested future ID could subsequently be published.
            archived.cache_clear()
            raise HTTPException(404, "Report unavailable")
        return data

    @lru_cache(maxsize=3)
    def summaries(report_id):
        # IDs are immutable and failed lookups are never cached.
        data = service.archive.read(report_id)
        if not data:
            raise HTTPException(404, "Report unavailable")
        return (
            Report.model_validate(compact_report(data)).model_dump_json(exclude_unset=True).encode()
        )

    @app.get("/api/v1/screener/{report_id}")
    def screen(
        report_id: int,
        sector: Annotated[str | None, Query(max_length=100)] = None,
        action: Annotated[str | None, Query(max_length=30)] = None,
        symbol: Annotated[str | None, Query(max_length=20)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        if not service.shared:
            raise HTTPException(404, "Indexed screening requires the shared archive.")
        with service.archive.pool.connection() as db:
            meta = db.execute("SELECT session FROM reports WHERE id=%s", (report_id,)).fetchone()
            if not meta:
                raise HTTPException(404, "Report unavailable")
            rows = db.execute(
                """SELECT payload FROM valuations WHERE report=%s
               AND (%s::text IS NULL OR sector=%s)
               AND (%s::text IS NULL OR action=%s)
               AND (%s::text IS NULL OR starts_with(symbol,upper(%s)))
               ORDER BY score DESC NULLS LAST,symbol LIMIT %s OFFSET %s""",
                (report_id, sector, sector, action, action, symbol, symbol, limit + 1, offset),
            ).fetchall()
        return compact_report(
            dict(
                id=report_id,
                session=meta[0],
                rows=[r[0] for r in rows[:limit]],
                next_offset=offset + limit if len(rows) > limit else None,
            )
        )

    @app.get("/api/v1/reports/{report_id}", response_model=Report)
    @app.get("/api/reports/{report_id}")
    def report(report_id: int, request: Request, settings: Annotated[DCFSettings, Query()]):
        if report_id > 0 and not request.query_params:
            return Response(summaries(report_id), media_type="application/json")
        return compact_report(report_for(report_id, request, settings))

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
        if service.shared and report_id > 0:
            if request.query_params:
                with accounts.vault(request).tx() as t:
                    scenarios.owner(t, request)
            single = service.archive.detail(
                report_id, symbol.upper(), settings if request.query_params else None
            )
            if not single:
                raise HTTPException(404, "No such constituent in this report")
            return single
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
    def update_defaults(request: Request, response: Response, settings: DCFSettings):
        check_origin(request, "settings")
        with accounts.vault(request).tx() as t:
            identity = scenarios.owner(t, request, response)
            t.put(
                "dcf",
                identity,
                settings.model_dump(),
                identity,
                86400 if identity.startswith("guest-") else 0,
            )
        return settings

    @app.post("/api/refresh", deprecated=True)
    def refresh(request: Request, settings: DCFSettings | None = None):
        check_origin(request, "refresh")
        raise HTTPException(
            410, "Market refresh is scheduled. Calculate against a saved report instead."
        )

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app


def compact_report(data):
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
