"""Opt-in hosted checkout and customer portal. Card data never enters the app."""

import json
import os
import time

import httpx
import stripe
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .accounts import current, enabled, save, vault
from .vault import secret, uid

router = APIRouter(prefix="/api/v1/billing")


def hosted(path, params, key):
    with httpx.Client(timeout=12, trust_env=False) as client:
        response = client.post(
            "https://api.stripe.com/v1/" + path,
            headers={"Authorization": "Bearer " + secret("STRIPE_KEY"), "Idempotency-Key": key},
            data=params,
        )
    if response.status_code != 200:
        raise HTTPException(503, "Checkout unavailable.")
    return response.json()["url"]


@router.post("/checkout")
def checkout(request: Request):
    origin = os.getenv("PUBLIC_ORIGIN", "")
    with vault(request).tx() as t:
        user = current(t, request)
        owner = user["id"]
        if not (
            enabled(t, "billing", user)
            and os.getenv("BILLING_APPROVED") == "1"
            and secret("STRIPE_KEY")
            and secret("STRIPE_WEBHOOK")
            and origin.startswith("https://")
            and os.getenv("STRIPE_PRICE")
        ):
            raise HTTPException(403, "Hosted checkout disabled.")
        t.limit("checkout:" + owner, 5, 3600)
        t.audit(owner, "billing_portal")
        if user.get("customer"):
            target = "billing_portal/sessions"
            params = {"customer": user["customer"], "return_url": origin}
            key = uid()
        else:
            target = "checkout/sessions"
            key = owner + "-" + str(int(time.time()) // 1800)
            params = {
                "client_reference_id": owner,
                "mode": "subscription",
                "line_items[0][price]": os.environ["STRIPE_PRICE"],
                "line_items[0][quantity]": "1",
                "allow_promotion_codes": "true",
                "success_url": origin,
                "cancel_url": origin,
                "subscription_data[metadata][owner]": owner,
            }
            if user.get("referred_by"):
                params["metadata[referrer]"] = user["referred_by"]
    return {"url": hosted(target, params, key)}


def reconcile(v, event):
    obj = event["data"]["object"]
    typ = event["type"]
    customer = obj.get("customer")
    if not customer:
        return
    with v.tx() as t:
        if t.get("event", event["id"]):
            return
        owner = t.get("customer", customer)
        if typ.startswith("customer.subscription."):
            claimed = obj.get("metadata", {}).get("owner")
            if not claimed or owner and owner != claimed:
                return
            owner = claimed
        if not owner:
            if typ in ("invoice.paid", "invoice.payment_failed"):
                raise HTTPException(409, "Subscription pending.")
            return
        user = t.get("user", owner)
        if not user or user.get("customer", customer) != customer:
            return
        if typ.startswith("customer.subscription."):
            if event["created"] < user.get("stripe_at", 0):
                return
            if (
                user.get("subscription")
                and user["subscription"] != obj["id"]
                and user["tier"] == "premium"
            ):
                t.audit(owner, "duplicate_subscription")
                return
            eligible = any(
                line["price"]["id"] == os.getenv("STRIPE_PRICE") for line in obj["items"]["data"]
            )
            if not eligible:
                return
            user.update(
                customer=customer,
                subscription=obj["id"],
                stripe_at=event["created"],
                tier="premium" if obj["status"] in ("active", "trialing") else "free",
            )
            t.put("customer", owner, owner, customer)
            save(t, user)
        elif typ in ("invoice.paid", "invoice.payment_failed"):
            t.put(
                "billing",
                owner,
                dict(
                    amount=obj.get("amount_paid", 0),
                    currency=obj["currency"],
                    paid=typ == "invoice.paid",
                    at=event["created"],
                ),
                obj["id"],
            )
        else:
            return
        t.put("event", owner, True, event["id"], 90 * 86400)
        t.audit(owner, typ)


@router.post("/webhook")
async def webhook(request: Request):
    key = secret("STRIPE_WEBHOOK")
    if not key:
        raise HTTPException(404)
    try:
        event = stripe.Webhook.construct_event(
            await request.body(), request.headers.get("stripe-signature", ""), key
        )
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(400, "Invalid event.") from None
    if bool(event["livemode"]) != (os.getenv("STRIPE_LIVE") == "1"):
        raise HTTPException(400, "Wrong environment.")
    await run_in_threadpool(reconcile, vault(request), json.loads(await request.body()))
    return {"ok": True}
