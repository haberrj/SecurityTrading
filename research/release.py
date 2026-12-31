"""Fail closed at public startup. Evidence references are supplied by the operator."""

import os

from .security import canonical_origin
from .vault import secret

REQUIRED = (
    "LEGAL_REVIEW",
    "SECURITY_REVIEW",
    "PENTEST_REVIEW",
    "DATA_LICENSE_REVIEW",
    "RESTORE_DRILL",
    "PRIVACY_REVIEW",
    "RESEARCH_DISCLOSURES",
    "LEGAL_NOTICE",
    "MARKET_URL",
    "PUBLIC_ORIGIN",
    "SMTP_HOST",
    "MAIL_FROM",
    "SMTP_USER",
    "INCIDENT_EMAIL",
)


def check(*, web=False):
    missing = [k for k in REQUIRED if not os.getenv(k)]
    missing.extend(
        k
        for k in (
            "ACCOUNT_DATABASE_URL",
            "ACCOUNT_KEYS",
            "ACCOUNT_INDEX_KEY",
            "RESEARCH_DATABASE_URL",
            *(("MARKET_TOKEN",) if not web else ()),
            "SMTP_PASSWORD",
        )
        if not secret(k)
    )
    for k in ("MARKET_URL", "PUBLIC_ORIGIN"):
        if not os.getenv(k, "").startswith("https://"):
            missing.append(k)
    origin = canonical_origin(os.getenv("PUBLIC_ORIGIN", ""))
    if origin is None or origin[0] != "https":
        missing.append("PUBLIC_ORIGIN must be an exact HTTPS origin")
    if os.getenv("DISPLAY_RIGHTS") != "1":
        missing.append("DISPLAY_RIGHTS")
    for mode in ("AI", "BILLING", "ADS", "PREDICTION", "EVENTS"):
        if os.getenv("ENABLE_" + mode) == "1" and os.getenv(mode + "_APPROVED") != "1":
            missing.append(mode + "_APPROVED")
    if os.getenv("MIGRATE") == "1":
        missing.append("runtime role must not migrate")
    if missing:
        raise RuntimeError("Missing release prerequisites " + ", ".join(sorted(set(missing))))
