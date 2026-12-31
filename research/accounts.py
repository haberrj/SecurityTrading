"""First-party sessions and account lifecycle. Only opaque session handles leave the server."""

import hmac
import os
import secrets
import time
from typing import Literal

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .contracts import Account
from .platformkit import included
from .vault import digest, environment, uid

router = APIRouter(prefix="/api/v1")
hasher = PasswordHasher()
dummy = hasher.hash(uid())
DAY = 86400
RISK = "2026-12-30.1"
WARNING = "Capital at risk. Estimates may be stale or wrong. Hypothetical results guarantee nothing. Verify independently and seek qualified advice."
EMAIL = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Identity(Input):
    email: str = Field(max_length=254, pattern=EMAIL)


class Login(Identity):
    password: str = Field(min_length=12, max_length=256)
    otp: str = Field(default="", max_length=64)


class Register(Login):
    name: str = Field(min_length=1, max_length=60)
    referral: str = Field(default="", max_length=48)


class Code(Input):
    token: str = Field(min_length=20, max_length=128)


class Reset(Code):
    password: str = Field(min_length=12, max_length=256)
    otp: str = Field(default="", max_length=64)


class Confirm(Input):
    password: str = Field(min_length=12, max_length=256)
    otp: str = Field(default="", max_length=64)


class Profile(Input):
    name: str = Field(min_length=1, max_length=60)
    theme: Literal["light", "dark", "system"] = "system"
    avatar: Literal["initials", "🌲", "🌊", "🚀", "🪐", "🌙"] = "initials"
    email_alerts: bool = False
    in_app: bool = False
    announcements: bool = False


class Choices(Input):
    ads: bool
    analytics: bool
    risk_version: str


def vault(request):
    return request.app.state.vault


def session_id(request):
    return digest(request.cookies.get("research_session", ""))


def current(t, request, required=True, admin=False):
    session = t.get("session", session_id(request))
    user = t.get("user", session["id"]) if session else None
    if not user or user.get("suspended"):
        if required:
            raise HTTPException(401, "Sign in to continue.")
        return None
    if admin and not user.get("admin"):
        raise HTTPException(403, "Administrator access required.")
    return user


def public(user):
    if not user:
        return None
    return {
        k: user.get(k)
        for k in (
            "id",
            "name",
            "email",
            "theme",
            "avatar",
            "email_alerts",
            "in_app",
            "announcements",
            "admin",
            "tier",
            "referral",
            "consent",
        )
    } | {"mfa": bool(user.get("mfa"))}


def enabled(t, name, user=None):
    if os.getenv("ENABLE_" + name.upper()) != "1":
        return False
    rollout = t.get("flag", name)
    if rollout is None:
        rollout = 100
    return included(name, (user or {}).get("id", "anonymous"), rollout)


def features(t, user):
    return {
        k: enabled(t, k, user) for k in ("ai", "billing", "ads", "events", "prediction")
    }


def save(t, user):
    t.put("user", user["id"], user, user["id"])


def check_password(user, pw):
    try:
        hasher.verify(user["password"] if user else dummy, pw)
    except VerificationError:
        raise HTTPException(401, "Invalid credentials.") from None
    if not user or user.get("suspended"):
        raise HTTPException(401, "Invalid credentials.")


def check_mfa(user, code):
    if not user.get("mfa"):
        return
    if user.get("recovery") and hmac.compare_digest(digest(code), user["recovery"]):
        user.pop("recovery")
        return
    step = int(time.time()) // 30
    if (
        not code.isdigit()
        or step <= user.get("last_otp", 0)
        or not pyotp.TOTP(user["mfa"]).verify(code)
    ):
        raise HTTPException(401, "Enter a fresh authenticator or recovery code.")
    user["last_otp"] = step


def mail(t, user, subject, message, category="account"):
    t.put(
        "mail",
        user["id"],
        dict(
            subject=subject,
            body=message,
            category=category,
            attempts=0,
            next=int(time.time()),
        ),
        ttl=DAY,
    )


def token(t, user, purpose):
    owner = user["id"]
    t.delete(owner, purpose)
    code = secrets.token_urlsafe(32)
    t.put(purpose, owner, owner, digest(code), 1800)
    label = "Verify email" if purpose == "verify" else "Reset password"
    mail(
        t,
        user,
        label,
        f"Use this {purpose} code in Securities Analysis within 30 minutes.\n\n{code}\n\nIgnore this message if you did not request it.",
    )


def cookie(response, handle):
    response.set_cookie(
        "research_session",
        handle,
        httponly=True,
        secure=environment() != "development",
        samesite="strict",
        max_age=7 * DAY,
        path="/",
    )


@router.get("/me", response_model=Account)
def me(request: Request):
    with vault(request).tx() as t:
        user = current(t, request, False)
        return dict(
            user=public(user),
            flags=features(t, user),
            risk_version=RISK,
            may_refresh=bool(user and user["admin"])
            or (environment() == "development" and os.getenv("ADMIN_REFRESH") != "1"),
            environment=environment(),
            notice=WARNING,
            disclosures=os.getenv(
                "RESEARCH_DISCLOSURES",
                "Holdings and commercial relationships have not been verified.",
            ),
            legal=os.getenv(
                "LEGAL_NOTICE", "Private research installation. Public launch disabled."
            ),
            ad=os.getenv("SPONSOR_LABEL", "")
            if enabled(t, "ads", user)
            and os.getenv("ADS_APPROVED") == "1"
            and user
            and user.get("consent", {}).get("ads")
            and user["consent"]["risk_version"] == RISK
            and user["consent"]["at"] > time.time() - 365 * DAY
            and user["tier"] == "free"
            else "",
        )


@router.post("/consent")
def consent(body: Choices, request: Request):
    if body.risk_version != RISK:
        raise HTTPException(409, "Reload to read the current warning.")
    with vault(request).tx() as t:
        user = current(t, request, False)
        receipt = dict(**body.model_dump(), at=int(time.time()))
        key = t.put("consent", user["id"] if user else "-", receipt, ttl=365 * DAY)
        if user:
            user["consent"] = receipt
            save(t, user)
        return {**receipt, "receipt": key}


@router.post("/register", status_code=202)
def register(body: Register, request: Request):
    v = vault(request)
    email = body.email.lower()
    address = v.lookup(email)
    password = hasher.hash(body.password)
    with v.tx() as t:
        if not t.get("email", address):
            owner = uid()
            user = dict(
                id=owner,
                email=email,
                name=body.name,
                password=password,
                verified=False,
                admin=False,
                tier="free",
                avatar="initials",
                theme="system",
                referral=uid(),
                created=int(time.time()),
            )
            if body.referral and (ref := t.get("referral", body.referral)):
                user["referred_by"] = ref
            t.put("email", owner, owner, address)
            save(t, user)
            token(t, user, "verify")
            t.audit(owner, "registered")
    return {"message": "If eligible, check your email for a verification code."}


@router.post("/verify")
def verify(body: Code, request: Request):
    with vault(request).tx() as t:
        owner = t.get("verify", digest(body.token))
        if not owner:
            raise HTTPException(400, "Expired or invalid code.")
        user = t.get("user", owner)
        user["verified"] = True
        t.put("referral", owner, owner, user["referral"])
        save(t, user)
        t.delete(owner, "verify")
        t.audit(owner, "verified")
        return {"message": "Email verified. Sign in now."}


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    v = vault(request)
    # Separate committed transaction: invalid passwords must not roll back the limit.
    with v.tx() as t:
        t.limit("login:" + v.lookup(body.email.lower()), 30, 3600)
    with v.tx() as t:
        owner = t.get("email", v.lookup(body.email.lower()))
        user = t.get("user", owner) if owner else None
        check_password(user, body.password)
        if not user["verified"]:
            raise HTTPException(403, "Verify your email first.")
        check_mfa(user, body.otp)
        user["seen"] = int(time.time())
        save(t, user)
        handle = secrets.token_urlsafe(32)
        t.put("session", owner, {"id": owner}, digest(handle), 7 * DAY)
        cookie(response, handle)
        t.audit(owner, "login")
        return public(user)


@router.post("/logout")
def logout(request: Request, response: Response, all_sessions: bool = False):
    with vault(request).tx() as t:
        user = current(t, request, False)
        if user:
            t.delete(
                user["id"], "session", None if all_sessions else session_id(request)
            )
    response.delete_cookie("research_session", path="/")
    return {"ok": True}


@router.post("/recover", status_code=202)
def recover(body: Identity, request: Request):
    v = vault(request)
    with v.tx() as t:
        owner = t.get("email", v.lookup(body.email.lower()))
        if owner:
            user = t.get("user", owner)
            token(t, user, "reset" if user["verified"] else "verify")
    return {"message": "If registered, check your email for a code."}


@router.post("/reset")
def reset(body: Reset, request: Request):
    with vault(request).tx() as t:
        owner = t.get("reset", digest(body.token))
        if not owner:
            raise HTTPException(400, "Expired or invalid code.")
        user = t.get("user", owner)
        check_mfa(user, body.otp)
        user["password"] = hasher.hash(body.password)
        save(t, user)
        for kind in ("reset", "session", "pending_mfa"):
            t.delete(owner, kind)
        t.audit(owner, "reset")
        mail(t, user, "Password changed", "All sessions have been revoked.")
        return {"message": "Password changed. Sign in again."}


@router.post("/mfa/{action}")
def mfa(action: Literal["begin", "enable", "disable"], body: Confirm, request: Request):
    with vault(request).tx() as t:
        user = current(t, request)
        owner = user["id"]
        check_password(user, body.password)
        if action == "disable":
            check_mfa(user, body.otp)
            for k in ("mfa", "last_otp", "recovery"):
                user.pop(k, None)
            result = {"message": "Authenticator disabled."}
        elif user.get("mfa"):
            raise HTTPException(409, "Already enabled.")
        elif action == "begin":
            secret = pyotp.random_base32()
            t.put("pending_mfa", owner, secret, owner, 600)
            return {
                "message": "Enter this secret in your authenticator, then confirm with a new code.",
                "secret": secret,
            }
        else:
            user["mfa"] = t.get("pending_mfa", owner)
            if not user["mfa"]:
                raise HTTPException(400, "Start setup again.")
            check_mfa(user, body.otp)
            recovery = uid()
            user["recovery"] = digest(recovery)
            result = {
                "message": "Store your single-use recovery code safely.",
                "secret": recovery,
            }
        t.delete(owner, "pending_mfa")
        for _, k, _ in t.items("session", owner):
            if k != session_id(request):
                t.delete(owner, "session", k)
        save(t, user)
        t.audit(owner, "mfa_" + action)
        return result


@router.put("/profile")
def profile(body: Profile, request: Request):
    with vault(request).tx() as t:
        user = current(t, request)
        user.update(body.model_dump())
        save(t, user)
        t.audit(user["id"], "preferences")
        return public(user)


@router.get("/export")
def export(request: Request):
    with vault(request).tx() as t:
        u = current(t, request)
        return {
            "account": public(u),
            "notice": WARNING,
            **{
                kind: [x for _, _, x in t.items(kind, u["id"])]
                for kind in (
                    "watch",
                    "portfolio",
                    "journal",
                    "filters",
                    "ticket",
                    "vote",
                    "consent",
                    "notice",
                    "analysis",
                    "audit",
                    "alert",
                    "billing",
                )
            },
        }


@router.post("/delete")
def delete(body: Confirm, request: Request, response: Response):
    with vault(request).tx() as t:
        u = current(t, request)
        check_password(u, body.password)
        check_mfa(u, body.otp)
        if u["tier"] != "free":
            raise HTTPException(
                409, "End the paid subscription before deleting the account."
            )
        t.delete(u["id"])
        t.audit("-", "deletion")
    response.delete_cookie("research_session")
    return {"ok": True}
