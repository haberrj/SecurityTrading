"""Redacted operations endpoints. Aggregate integration returns no customer identifiers."""

import json
import logging
import os
import time
from collections import Counter
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from .accounts import Input, current, save, vault
from .delivery import notify
from .security import origin_allowed
from .vault import environment, uid

router = APIRouter()
logger = logging.getLogger("uvicorn.error")
requests = Counter()


def health(service):
    jobs = service.jobs.store.jobs()
    latest = service.archive.index()[:1]
    stale = bool(
        latest
        and time.time() - datetime.fromisoformat(latest[0]["started"]).timestamp() > 86400 * 4
    )
    failures = [
        name
        for name, j in jobs.items()
        if j["error"]
        or j["lease"]
        and j["lease"] < time.time()
        or j["lease"]
        and (j.get("progressed") or j["started"]) < time.time() - 900
        or not j["lease"]
        and j["due"]
        and j["due"] < time.time() - 900
    ]
    if service.scheduled:
        failures.extend(key for key in ("ingestion", "analysis") if key not in jobs)
    return dict(
        status="degraded" if failures or stale else "operational" if latest else "initializing",
        asof=latest[0]["session"] if latest else None,
        stale=stale,
        failed_jobs=len(failures),
    )


@router.get("/api/v1/health")
def status(request: Request):
    return health(request.app.state.service)


@router.get("/status", response_class=HTMLResponse)
def page(request: Request):
    from html import escape

    result = status(request)
    return f"""<!doctype html><html lang="en"><head><title>Service status · Securities Analysis</title>
      <meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/static/styles.css"></head>
      <body><main class="wrap"><h1>Securities Analysis</h1><h2>{result["status"].capitalize()}</h2>
      <p>Latest available session · {escape(result["asof"] or "Pending")}</p><a href="/">Return to research</a></main></body></html>"""


def incidents(service, store):
    from .delivery import send

    with store.tx() as t:
        issues = metrics(t, service)["alerts"]
        if not issues or t.get("incident", "last") == issues:
            return
    logger.error(json.dumps(dict(incident=issues)))
    if os.getenv("INCIDENT_EMAIL"):
        send(os.environ["INCIDENT_EMAIL"], "Service alert", "\n".join(issues))
    with store.tx() as t:
        t.put("incident", "-", issues, "last", 3600)


def metrics(t, service):
    users = [x for _, _, x in t.items("user") if x["verified"]]
    revenue = Counter()
    for _, _, invoice in t.items("billing"):
        if invoice["paid"]:
            revenue[invoice["currency"]] += invoice["amount"]
    now = time.time()
    active = [u for u in users if u.get("seen", 0) > now - 30 * 86400]
    retained = [u for u in active if u["created"] < now - 30 * 86400]
    usage = [d for _, _, d in t.items("usage") if d["at"] >= now - 86400]
    costs = sum(d["cost"] for d in usage)
    alerts = []
    state = health(service)
    if state["status"] == "degraded":
        alerts.append("Check jobs and source freshness")
    providers = service.jobs.store.providers()
    if any(
        p.get("daily_limit") and p["calls"] >= p["daily_limit"] or p.get("blocked", 0) > now
        for p in providers
    ):
        alerts.append("Market provider paused or quota exhausted")
    if costs >= float(os.getenv("DAILY_COST_ALERT", "10")):
        alerts.append("Provider budget")
    queue = t.items("mail")
    if any(m["attempts"] >= 3 for _, _, m in queue):
        alerts.append("Email failures")
    for kind, n in Counter(x["task"] for x in usage).items():
        if n >= 0.8 * int(os.getenv("AI_" + kind.upper() + "_DAILY_CALLS", "0")):
            alerts.append(kind + " quota")
    return dict(
        **state,
        accounts=len(users),
        active_30d=len(active),
        returning_30d=len(retained),
        subscriptions=sum(u["tier"] == "premium" for u in users),
        paid_minor_units=dict(revenue),
        ai_calls_24h=len(usage),
        estimated_ai_usd=costs,
        estimated_feed_usd=sum(r["cost"] for r in providers),
        email_pending=len(queue),
        alerts=alerts,
        http=dict(requests),
    )


@router.get("/api/v1/admin/metrics")
def aggregate(request: Request):
    with vault(request).tx() as t:
        user = current(t, request, admin=True)
        t.audit(user["id"], "metrics_read")
        return metrics(t, request.app.state.service)


@router.get("/api/v1/admin")
def dashboard(request: Request):
    with vault(request).tx() as t:
        admin = current(t, request, admin=True)
        t.audit(admin["id"], "admin_read")
        service = request.app.state.service
        users = [
            dict(
                id=k,
                tier=u["tier"],
                verified=u["verified"],
                suspended=u.get("suspended", False),
            )
            for _, k, u in t.items("user")
        ]
        return dict(
            metrics=metrics(t, service),
            jobs=service.jobs.store.jobs(),
            providers=service.jobs.store.providers(),
            recent_runs=service.jobs.store.recent_runs(),
            users=users,
            tickets=[dict(v, id=k) for _, k, v in t.items("ticket")],
            flags={k: v for _, k, v in t.items("flag")},
            audit=[v for _, _, v in t.items("audit")][-30:],
        )


class Change(Input):
    action: Literal["suspend", "restore", "flag", "reply", "announcement", "changelog", "idea"]
    key: str = Field(max_length=100)
    text: str = Field(default="", max_length=2000)
    percent: int = Field(default=0, ge=0, le=100)


@router.post("/api/v1/admin")
def change(body: Change, request: Request):
    with vault(request).tx() as t:
        admin = current(t, request, admin=True)
        key = body.key
        if body.action in ("suspend", "restore"):
            target = t.get("user", key)
            if not target or target["admin"]:
                raise HTTPException(403, "Ineligible account.")
            target["suspended"] = body.action == "suspend"
            t.delete(key, "session")
            save(t, target)
        elif body.action == "flag":
            if key not in ("ai", "billing", "ads", "events", "prediction"):
                raise HTTPException(422, "Unknown feature.")
            t.put("flag", "-", body.percent, key)
        elif body.action == "reply":
            entry = next((x for x in t.items("ticket") if x[1] == key), None)
            if not entry:
                raise HTTPException(404, "Unknown ticket.")
            owner, _, ticket = entry
            t.put("ticket", owner, dict(ticket, reply=body.text), key)
            notify(
                t,
                t.get("user", owner),
                uid(),
                "Support reply",
                "View the response in your private support inbox.",
            )
        else:
            post = t.put(
                "post",
                "-",
                dict(kind=body.action, title=key, body=body.text, at=time.time()),
            )
            if body.action == "announcement":
                for _, _, user in t.items("user"):
                    if user["verified"]:
                        notify(t, user, post, key, body.text, "announcement")
        t.audit(admin["id"], "admin_" + body.action)
        return {"ok": True}


def guard(request):
    path = request.url.path
    if not path.startswith("/api/") or path == "/api/v1/billing/webhook":
        return
    write = request.method not in ("GET", "HEAD", "OPTIONS")
    if write:
        if path.startswith("/api/v1/") and request.headers.get("x-research") != "web":
            raise HTTPException(403, "Missing dashboard header.")
        origin = request.headers.get("origin")
        expected = os.getenv("PUBLIC_ORIGIN")
        if not expected and environment() == "development":
            expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if (
            not expected
            or (origin is not None and not origin_allowed(origin, expected))
            or request.headers.get("sec-fetch-site") == "cross-site"
        ):
            raise HTTPException(403, "Cross-site request blocked.")
    if write or request.query_params:
        with vault(request).tx() as t:
            host = request.client.host if request.client else "local"
            auth = path.split("/")[-1] in (
                "register",
                "login",
                "verify",
                "reset",
                "recover",
                "delete",
                "enable",
                "disable",
            )
            t.limit(
                host + ("auth" if auth else "writes" if write else "search"),
                12 if auth else 90,
                60,
            )
            if path == "/api/refresh" and (
                environment() != "development" or os.getenv("ADMIN_REFRESH") == "1"
            ):
                current(t, request, admin=True)


async def middleware(request, call_next):
    trace = uid()
    start = time.monotonic()
    try:
        await run_in_threadpool(guard, request)
        response = await call_next(request)
    except HTTPException as e:
        response = JSONResponse({"detail": e.detail}, status_code=e.status_code)
    except Exception as e:
        logger.error(json.dumps(dict(trace=trace, error=type(e).__name__)))
        response = JSONResponse({"detail": "Internal service error."}, status_code=500)
    response.headers["X-Request-ID"] = trace
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if environment() != "development":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    requests[str(response.status_code)] += 1
    if request.url.path.startswith("/api/"):
        logger.info(
            json.dumps(
                dict(
                    trace=trace,
                    route=getattr(request.scope.get("route"), "path", "unknown"),
                    status=response.status_code,
                    ms=round(1000 * (time.monotonic() - start)),
                )
            )
        )
    return response
