"""Small perimeter controls shared by the API and provider adapters."""

import ipaddress
import re
import socket
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

MAX_BODY = 262144


def canonical_origin(value):
    """Only an HTTP(S) origin, without credentials, path, query or fragment."""
    try:
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.path
            or parts.query
            or parts.fragment
            or value != f"{parts.scheme}://{parts.netloc}"
            or re.search(r"[\s\\]", value)
        ):
            return None
        # Accessing port validates malformed and out-of-range ports.
        port = parts.port
        return (
            parts.scheme,
            parts.hostname.lower(),
            port if port is not None else (443 if parts.scheme == "https" else 80),
        )
    except ValueError:
        return None


def origin_allowed(origin, expected):
    target = canonical_origin(expected)
    return target is not None and canonical_origin(origin) == target


class BoundedBody:
    """Bound actual ASGI bytes, not just the untrusted Content-Length header.

    Buffer at most MAX_BODY before invoking the downstream API. This also covers
    HTTP/2 and chunked clients and preserves exact bytes for signed webhooks.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        lengths = [v for k, v in scope["headers"] if k == b"content-length"]
        transfers = [v for k, v in scope["headers"] if k == b"transfer-encoding"]

        async def reject(status, detail):
            await JSONResponse({"detail": detail}, status_code=status)(
                scope, receive, send
            )

        if len(lengths) > 1 or (lengths and transfers):
            await reject(400, "Ambiguous request framing")
            return
        if lengths and not re.fullmatch(rb"[0-9]{1,18}", lengths[0]):
            await reject(400, "Invalid Content-Length")
            return
        declared = int(lengths[0]) if lengths else None
        if declared is not None and declared > MAX_BODY:
            await reject(413, "Request too large")
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_BODY:
                await reject(413, "Request too large")
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if declared is not None and len(body) != declared:
            await reject(400, "Request length mismatch")
            return

        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def public_https_endpoint(url):
    """Reject local/private upstreams. Network egress must also enforce this
    policy at connect time to cover DNS changes between lookup and connection.
    """
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.port not in (None, 443)
        or re.search(r"[\s\\]", url)
    ):
        raise ValueError("Public HTTPS provider endpoint required")
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(a[4][0]).is_global
        or ipaddress.ip_address(a[4][0]).is_multicast
        for a in addresses
    ):
        raise ValueError("Provider endpoint must resolve only to public addresses")
