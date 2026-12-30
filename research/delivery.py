"""Transactional email, consent-aware reminders and durable retry handling."""

import os
import smtplib
import ssl
import time
from datetime import datetime, timezone
from email.message import EmailMessage

from fastapi import APIRouter, Request

from .accounts import WARNING, Code, mail, save, vault
from .platformkit import retry_delay
from .vault import digest, secret, uid

router = APIRouter(prefix="/api/v1")


def send(address, subject, body):
    message = EmailMessage()
    message["From"] = os.environ["MAIL_FROM"]
    message["To"] = address
    message["Subject"] = "Securities Analysis · " + subject
    message.set_content(body)
    with smtplib.SMTP_SSL(
        os.environ["SMTP_HOST"],
        int(os.getenv("SMTP_PORT", "465")),
        context=ssl.create_default_context(),
        timeout=15,
    ) as smtp:
        smtp.login(os.environ["SMTP_USER"], secret("SMTP_PASSWORD"))
        smtp.send_message(message)


def notify(t, user, key, subject, body, category="research"):
    owner = user["id"]
    marker = digest(owner + "." + key)
    if t.get("sent", marker):
        return
    if not user.get("in_app") and not user.get("email_alerts"):
        return
    if category == "announcement" and not user.get("announcements"):
        return
    body += "\n\n" + WARNING
    if user.get("in_app"):
        t.put("notice", owner, dict(subject=subject, body=body, at=time.time()), ttl=90 * 86400)
    if user.get("email_alerts"):
        token = uid()
        t.put("unsubscribe", owner, owner, digest(token), ttl=180 * 86400)
        url = os.getenv("PUBLIC_ORIGIN", "http://localhost:8000") + "/#unsubscribe=" + token
        mail(t, user, subject, body + "\n\nUnsubscribe " + url, category)
    t.put("sent", owner, True, marker, ttl=90 * 86400)


@router.post("/unsubscribe")
def unsubscribe(body: Code, request: Request):
    with vault(request).tx() as t:
        owner = t.get("unsubscribe", digest(body.token))
        if owner:
            user = t.get("user", owner)
            user.update(email_alerts=False, announcements=False)
            save(t, user)
            t.delete(owner, "unsubscribe")
            t.audit(owner, "unsubscribe")
    return {"ok": True}


def deliver(v, dispatch=send):
    now = int(time.time())
    with v.tx() as t:
        t.sql("DELETE FROM private_v1 WHERE expires>0 AND expires<=?", (now,))
        for owner, _, user in t.items("user"):
            if not user["verified"] and user["created"] < now - 86400:
                t.delete(owner)
        pending = t.items("mail")
    if not os.getenv("SMTP_HOST") and dispatch is send:
        return
    count = 0
    for owner, key, message in pending:
        if message["next"] > now or message["attempts"] >= 6:
            continue
        with v.tx() as t:
            user = t.get("user", owner)
            if (
                not user
                or user.get("suspended")
                or (message["category"] != "account" and not user.get("email_alerts"))
                or (message["category"] == "announcement" and not user.get("announcements"))
            ):
                t.delete(owner, "mail", key)
                continue
            limit = owner + "." + str(now // 3600)
            n = t.get("sent_count", limit, owner) or 0
            if n >= 10 and message["category"] != "account":
                continue
            t.put("sent_count", owner, n + 1, limit, 7200)
        try:
            dispatch(user["email"], message["subject"], message["body"])
        except Exception:
            message["attempts"] += 1
            message["next"] = now + retry_delay(message["attempts"], 30)
            with v.tx() as t:
                if t.get("mail", key, owner):
                    t.put("mail", owner, message, key, 86400)
                t.audit(owner, "mail_failed")
        else:
            with v.tx() as t:
                t.delete(owner, "mail", key)
                t.audit(owner, "delivered")
        count += 1
        if count >= int(os.getenv("MAIL_BATCH", "20")):
            break


def alerts(v, report, store):
    if not report:
        return
    by_symbol = {r["symbol"]: r for r in report["rows"]}
    quotes = store.quotes()
    events = store.history()
    today = datetime.now(timezone.utc).date().isoformat()
    with v.tx() as t:
        for owner, key, rule in t.items("alert"):
            user = t.get("user", owner)
            symbol = rule["symbol"]
            r = by_symbol.get(symbol)
            if not user or user.get("suspended") or not r:
                continue
            kind = rule["kind"]
            if kind in {"earnings", "dividend", "insider"}:
                for e in events:
                    if (
                        e["symbol"] == symbol
                        and e["kind"] == kind
                        and not e.get("cancelled")
                        and (e.get("date", "") >= today or e["retrieved"] > rule["at"])
                    ):
                        notify(
                            t,
                            user,
                            key + e["url"] + str(e["retrieved"]),
                            symbol + " " + kind,
                            f"{e.get('date', e['published'])} · {e['title']}\n{e['url']}",
                        )
                continue
            quote = quotes.get(symbol)
            if (
                quote
                and quote["status"] != "stale"
                and quote["currency"] == r.get("currency", "USD")
            ):
                price, when = quote["price"], quote["asof"]
            elif (
                r.get("close_date") == report["session"]
                and (
                    datetime.now(timezone.utc).date()
                    - datetime.fromisoformat(report["session"]).date()
                ).days
                <= 5
            ):
                price, when = r.get("price"), report["session"]
            else:
                continue
            target = r.get("entry") if kind == "valuation" else rule["threshold"]
            if price and target and (price > target if kind == "above" else price < target):
                notify(
                    t,
                    user,
                    key + today,
                    symbol + " price alert",
                    f"{when} · {price:.2f} {r.get('currency', 'USD')} · {kind} threshold {target:.2f}",
                )
