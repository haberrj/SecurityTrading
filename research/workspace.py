"""Personal research tools and public snapshot queries."""

import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field

from .accounts import WARNING, Input, current, vault
from .analytics import adjusted, history, performance, portfolio, security, snapshot
from .contracts import Workspace
from .feeds import SYMBOL, marks
from .valuation import DCFSettings

router = APIRouter(prefix="/api/v1")
Symbol = Annotated[str, Field(pattern=SYMBOL)]
Title = Annotated[str, Field(min_length=1, max_length=80)]


class Watch(Input):
    symbol: Symbol
    list: Title = "Saved"


class Alert(Input):
    symbol: Symbol
    kind: Literal["below", "above", "valuation", "earnings", "dividend", "insider"]
    threshold: float = Field(default=0, ge=0, le=1e10)


class Journal(Input):
    symbol: Symbol
    hypothesis: str = Field(min_length=1, max_length=3000)
    catalysts: str = Field(default="", max_length=2000)
    outcome: str = Field(default="", max_length=2000)
    revises: str = Field(default="", max_length=64)


class Trade(Input):
    symbol: Symbol
    quantity: float = Field(ge=-1e7, le=1e7)
    fee: float = Field(default=0, ge=0, le=1e6)


class Filters(Input):
    name: Title
    sector: str = Field(default="", max_length=100)
    universe: str = Field(default="", max_length=24)
    query: str = Field(default="", max_length=100)
    tab: str = Field(default="All", max_length=24)
    below: bool = False
    cap: float | None = None
    pe: float | None = None
    yield_rate: float | None = None
    debt_equity: float | None = None
    growth: float | None = None
    margin: float | None = None
    mos: float | None = None
    event: str = Field(default="", max_length=32)
    dcf: DCFSettings | None = None


class Ticket(Input):
    category: Literal["bug", "support", "idea"]
    title: Title
    body: str = Field(min_length=1, max_length=4000)


def items(t, kind, owner):
    return [dict(v, id=key) for _, key, v in t.items(kind, owner)]


def add(request, kind, body):
    with vault(request).tx() as t:
        user = current(t, request)
        owner = user["id"]
        existing = items(t, kind, owner)
        if len(existing) >= 1000:
            raise HTTPException(409, "Collection limit reached.")
        if kind == "watch":
            for entry in existing:
                if entry["symbol"] == body.symbol and entry["list"] == body.list:
                    return entry
        if kind == "journal" and body.revises:
            prior = t.get(kind, body.revises, owner)
            if not prior or prior["symbol"] != body.symbol:
                raise HTTPException(404, "Unknown revision.")
        value = dict(body.model_dump(), at=time.time())
        key = t.put(kind, owner, value)
        return dict(value, id=key)


@router.post("/watch")
def watch(body: Watch, request: Request):
    return add(request, "watch", body)


@router.post("/alert")
def alert(body: Alert, request: Request):
    if body.kind in ("below", "above") and not body.threshold:
        raise HTTPException(422, "Enter a price.")
    return add(request, "alert", body)


@router.post("/journal")
def journal(body: Journal, request: Request):
    return add(request, "journal", body)


@router.post("/ticket")
def ticket(body: Ticket, request: Request):
    return add(request, "ticket", body)


@router.post("/filters")
def filters(body: Filters, request: Request):
    return add(request, "filters", body)


@router.post("/vote/{post}")
def vote(post: str, request: Request):
    with vault(request).tx() as t:
        owner = current(t, request)["id"]
        item = t.get("post", post)
        if not item or item["kind"] != "idea":
            raise HTTPException(404, "Unknown idea.")
        key = owner + "." + post
        if not t.delete(owner, "vote", key):
            t.put("vote", owner, {"post": post}, key)
    return {"ok": True}


@router.get("/posts")
def posts(request: Request):
    from collections import Counter

    with vault(request).tx() as t:
        totals = Counter(x["post"] for _, _, x in t.items("vote"))
        return [dict(x, votes=totals[x["id"]]) for x in items(t, "post", "-")][::-1]


@router.get("/workspace", response_model=Workspace)
def workspace(request: Request):
    with vault(request).tx() as t:
        owner = current(t, request)["id"]
        return {
            kind: items(t, kind, owner)
            for kind in (
                "watch",
                "journal",
                "filters",
                "ticket",
                "alert",
                "notice",
                "vote",
            )
        }


@router.delete("/workspace/{kind}/{key}")
def remove(
    kind: Literal["watch", "filters", "ticket", "alert", "notice"],
    key: str,
    request: Request,
):
    with vault(request).tx() as t:
        u = current(t, request)
        if not t.delete(u["id"], kind, key):
            raise HTTPException(404, "Record unavailable.")
        return {"ok": True}


@router.post("/portfolio")
def trade(body: Trade, request: Request):
    service = request.app.state.service
    report = service.jobs.latest()
    r = (
        next((x for x in report["rows"] if x["symbol"] == body.symbol), None)
        if report
        else None
    )
    if (
        not body.quantity
        or not r
        or not r.get("price")
        or r["close_date"] != report["session"]
    ):
        raise HTTPException(
            422, "A nonzero quantity and a current archived close are required."
        )
    tx = dict(
        body.model_dump(),
        security=security(r),
        sector=r["sector"],
        currency=r.get("currency", "USD"),
        at=time.time(),
        date=report["session"],
        report=report["id"],
        price=r["price"],
    )
    events = service.jobs.store.history()
    latest = snapshot(service.archive, report["id"])
    with vault(request).tx() as t:
        owner = current(t, request)["id"]
        entries = items(t, "portfolio", owner)
        try:
            portfolio([*entries, tx], [latest], events)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        t.put("portfolio", owner, tx)
        return tx


@router.get("/portfolio")
def positions(request: Request):
    with vault(request).tx() as t:
        entries = items(t, "portfolio", current(t, request)["id"])
    service = request.app.state.service
    return portfolio(entries, history(service.archive), service.jobs.store.history())


@router.get("/performance")
def returns(request: Request, cost_bps: int = Query(default=10, ge=0, le=500)):
    service = request.app.state.service
    series = history(service.archive)
    return {
        "cohorts": performance(series, service.jobs.store.history(), cost_bps),
        "benchmark": (series[-1]["benchmark"].get("symbol") if series else None),
        "notice": WARNING,
    }


def public_events(events):
    fields = {
        "date",
        "kind",
        "symbol",
        "published",
        "source",
        "retrieved",
        "title",
        "url",
        "summary",
        "cancelled",
    }
    return [{k: e[k] for k in fields if k in e} for e in events]


@router.get("/history/{symbol}")
def timeline(symbol: str, request: Request, report_id: int):
    service = request.app.state.service
    report = service.archive.read(report_id)
    row = (
        next((r for r in report["rows"] if r["symbol"] == symbol), None)
        if report
        else None
    )
    if not row:
        raise HTTPException(404, "Unknown security.")
    events = service.jobs.store.history(symbol=symbol)
    return dict(
        events=public_events(events),
        adjusted=adjusted(row, events),
        basis=row.get("price_basis", "provider"),
        valuations=[
            dict(
                x["rows"][security(row)],
                asof=x["published"],
                assumptions=x["assumptions"],
            )
            for x in history(service.archive, report_id)
            if x["id"] <= report_id and security(row) in x["rows"]
        ],
    )


@router.get("/market")
def market(request: Request):
    jobs = request.app.state.service.jobs
    quotes = jobs.store.quotes()
    if not quotes:
        index = jobs.archive.index()
        return dict(
            quotes={},
            marks={},
            events=public_events(jobs.store.history()[:2000]),
            valuation=index[0]["id"] if index else None,
        )
    report = jobs.latest()
    return dict(
        quotes=quotes,
        marks=marks(report, quotes),
        events=public_events(jobs.store.history()[:2000]),
        valuation=report["id"] if report else None,
    )
