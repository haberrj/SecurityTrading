"""Stable v1 response minima. Additive fields can be introduced between minor releases."""

from pydantic import BaseModel, ConfigDict

from .valuation import DCFSettings


class Document(BaseModel):
    model_config = ConfigDict(extra="allow")


class Status(Document):
    running: bool
    scheduled: bool
    stage: str
    completed: int
    total: int
    next_run: str
    defaults: DCFSettings
    reports: list[dict]


class Security(Document):
    symbol: str
    action: str
    price: float | None
    issues: list[str]
    cautions: list[str]


class Summary(Security):
    fair: float | None
    threshold: float | None
    below_dcf_limit: bool


class Report(Document):
    id: int
    started: str
    session: str
    assumptions: DCFSettings
    rows: list[Summary]
    picks: list[str]
    counts: dict[str, int]


class Detail(Security):
    price: float | None = None
    session: str
    assumptions: DCFSettings
    note: dict
    dcf: dict | None
    legacy: dict | None


class Account(Document):
    user: dict | None
    flags: dict[str, bool]
    may_refresh: bool
    risk_version: str


class Workspace(Document):
    journal: list[dict]
    watch: list[dict]
    alert: list[dict]
    filters: list[dict]
    ticket: list[dict]
    vote: list[dict]
    notice: list[dict]
