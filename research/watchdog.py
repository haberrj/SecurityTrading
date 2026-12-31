"""Worker-only provider routing, shared pacing and durable per-input checkpoints."""

import json
import logging
import os
import time
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from .database import fingerprint
from .feeds import remote
from .network import HTTP
from .platformkit import environment, retry_delay, secret

log = logging.getLogger(__name__)


def status_code(error):
    return getattr(error, "code", None) or getattr(
        getattr(error, "response", None), "status_code", None
    )


class Paused(ConnectionError):
    pass


class Watchdog:
    def __init__(self, pool):
        self.pool = pool

    def reserve(self, provider, spacing):
        limit = int(os.getenv("PROVIDER_DAILY_LIMIT", "0"))
        config = json.loads(os.getenv("PROVIDER_LIMITS", "{}")).get(provider, {})
        limit = int(config.get("daily_limit", limit))
        spacing = max(spacing, float(config.get("spacing", 0)))
        while True:
            with self.pool.connection() as db:
                now = time.time()
                day = int(now // 86400)
                db.execute(
                    "INSERT INTO budgets(provider,day,calls) VALUES(%s,%s,0) ON CONFLICT DO NOTHING",
                    (provider, day),
                )
                d, count, after, blocked = db.execute(
                    "SELECT day,calls,next_at,blocked FROM budgets WHERE provider=%s FOR UPDATE",
                    (provider,),
                ).fetchone()
                if d != day:
                    count = 0
                if blocked > now or (limit > 0 and count >= limit):
                    raise Paused("Provider paused or daily limit reached")
                if now >= after:
                    db.execute(
                        """UPDATE budgets SET day=%s,calls=%s,next_at=%s,daily_limit=%s,
                     cost=cost+%s WHERE provider=%s""",
                        (
                            day,
                            count + 1,
                            now + spacing,
                            limit,
                            float(config.get("cost", 0)),
                            provider,
                        ),
                    )
                    return
            time.sleep(min(2, after - now))

    def result(self, provider, error=None):
        code = status_code(error)
        delay = 0
        if code == 429:
            headers = getattr(error, "headers", None) or getattr(
                getattr(error, "response", None), "headers", {}
            )
            value = headers.get("Retry-After", "")
            if value.isdigit():
                delay = int(value)
            else:
                from email.utils import parsedate_to_datetime

                try:
                    delay = max(1, int(parsedate_to_datetime(value).timestamp() - time.time()) + 1)
                except (TypeError, ValueError, OverflowError):
                    delay = 60
        with self.pool.connection() as db:
            if error is None:
                db.execute(
                    """UPDATE budgets SET last_success=%s,failures=0,last_error=NULL
                  WHERE provider=%s AND blocked<=%s""",
                    (int(time.time()), provider, time.time()),
                )
            else:
                db.execute(
                    """UPDATE budgets SET failures=failures+1,last_error=%s,last_failure=%s,
                 blocked=greatest(blocked,%s + CASE WHEN failures>=5 THEN greatest(300,%s) ELSE %s END)
                 WHERE provider=%s""",
                    (
                        str(code or type(error).__name__),
                        int(time.time()),
                        time.time(),
                        delay,
                        delay,
                        provider,
                    ),
                )

    def request(self, name, call, spacing=0.1):
        self.reserve(name, spacing)
        try:
            result = call()
        except Exception as exc:
            self.result(name, exc)
            raise
        self.result(name)
        return result

    def gateway(self, capability, operation):
        """Retry the *entire* operation on an approved, compatible gateway. Never mix pages."""
        if capability not in ("screen", "events", "quotes") or os.getenv("DISPLAY_RIGHTS") != "1":
            raise PermissionError("Market display rights required")
        routes = json.loads(os.getenv("PROVIDER_ROUTES", "{}")).get(capability, ["MARKET"])
        if not routes or any(k not in ("MARKET", "FALLBACK") for k in routes):
            raise ValueError("Invalid gateway route")
        for i, k in enumerate(routes):
            if k == "FALLBACK" and os.getenv("FALLBACK_APPROVED") != "1":
                raise PermissionError("Fallback disabled")
            root = os.environ[k + "_URL"].rstrip("/")
            token = secret(k + "_TOKEN")
            if not token:
                raise PermissionError("Missing gateway credential")
            origin = urlsplit(root).hostname

            last_request_failed = False

            def fetch(path, **params):
                nonlocal last_request_failed
                if path != capability:
                    raise ValueError("Incompatible capability")
                last_request_failed = True
                result = self.request(
                    origin,
                    lambda: json.loads(
                        remote(root + "/" + path, {"Authorization": "Bearer " + token}, params)
                    ),
                )

                last_request_failed = False
                return result

            try:
                return operation(fetch, k)
            except Exception as exc:
                if not last_request_failed:
                    self.result(origin, exc)
                if i + 1 < len(routes):
                    with self.pool.connection() as db:
                        db.execute(
                            "UPDATE budgets SET fallback_reason=%s WHERE provider=%s",
                            (
                                capability + " " + str(status_code(exc) or type(exc).__name__),
                                origin,
                            ),
                        )
                log.warning(
                    "provider=%s capability=%s status=%s error=%s fallback=%s",
                    origin,
                    capability,
                    status_code(exc),
                    type(exc).__name__,
                    i + 1 < len(routes),
                )
                if i + 1 == len(routes):
                    raise


class Checkpoints(HTTP):
    """Cache parsed values, never error pages. Only for the private development adapters."""

    def __init__(self, watchdog):
        super().__init__()
        self.watchdog = watchdog
        self.pool = watchdog.pool
        self.times = {}
        self.versions = {}
        self.session = None
        self.picks = set()
        self.network_calls = 0

    def pace(self, host):
        super().pace(host)
        self.watchdog.reserve(host, self.spacing.get(host, 1))
        with self.lock:
            self.network_calls += 1

    def rate_limited(self, host, error):
        self.watchdog.result(host, error)

    def get(self, url):
        if environment() != "development" and (
            os.getenv("SEC_EVENTS") != "1"
            or urlsplit(url).hostname not in ("data.sec.gov", "www.sec.gov")
        ):
            raise PermissionError("Private adapters disabled")
        host = urlsplit(url).hostname
        try:
            value = super().get(url)
        except Paused:
            raise
        except Exception as exc:
            self.watchdog.result(host, exc)
            raise
        self.watchdog.result(host)
        return value

    def read(self, kind, entity, url, fn, *args):
        if environment() != "development":
            raise PermissionError("Development feeds disabled")
        origin = urlsplit(url).hostname
        idx = (kind, entity, origin)
        now = int(time.time())
        ttl = {
            "prices": 86400,
            "estimates": 86400,
            "filings": 86400,
            "directory": 86400,
            "reference": 900,
            "exhibits": 86400,
        }[kind]
        ttl = max(60, int(os.getenv(kind.upper() + "_SECONDS", ttl)))
        with self.pool.connection() as db:
            old = db.execute(
                """SELECT id,retrieved,payload,effective,expires FROM observations
             WHERE kind=%s AND entity=%s AND provider=%s AND retrieved<=%s ORDER BY retrieved DESC LIMIT 1""",
                (*idx, now),
            ).fetchone()
            if old and old[4] > now and (kind != "prices" or old[3] == self.session):
                self.times[url] = old[1]
                self.versions[url] = old[0]
                return old[2]
            fail = db.execute(
                "SELECT retry,attempts FROM failures WHERE kind=%s AND entity=%s AND provider=%s",
                idx,
            ).fetchone()
            if fail and fail[0] > now:
                raise Paused("Input delayed")
        try:
            payload = self.get(url)
            try:
                result = fn(payload, *args)
            except Exception as invalid:
                self.watchdog.result(origin, invalid)
                raise
        except Exception as exc:
            attempts = fail[1] + 1 if fail else 1
            with self.pool.connection() as db:
                db.execute(
                    """INSERT INTO failures VALUES(%s,%s,%s,%s,%s,%s)
                  ON CONFLICT(kind,entity,provider) DO UPDATE SET error=excluded.error,
                  retry=excluded.retry,attempts=excluded.attempts""",
                    (
                        *idx,
                        str(status_code(exc) or type(exc).__name__),
                        now + retry_delay(attempts),
                        attempts,
                    ),
                )
            raise
        effective = (
            result.get("close_date") or result.get("financial_date")
            if isinstance(result, dict)
            else None
        )
        with self.pool.connection() as db:
            version = db.execute(
                """INSERT INTO observations(kind,entity,provider,retrieved,effective,payload,expires,fingerprint)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (*idx, now, effective, Jsonb(result), now + ttl, fingerprint(result)),
            ).fetchone()[0]
            db.execute("DELETE FROM failures WHERE kind=%s AND entity=%s AND provider=%s", idx)
        self.times[url] = now
        self.versions[url] = version
        return result
