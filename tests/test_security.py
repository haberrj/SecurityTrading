"""Regression tests for browser, request framing and outbound trust boundaries."""

import asyncio
import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from research.app import create_app
from research.archive import Archive
from research.security import (
    MAX_BODY,
    BoundedBody,
    origin_allowed,
    public_https_endpoint,
)
from research.service import Service


class BodyTests(TestCase):
    def invoke(self, chunks, headers=()):
        async def run():
            messages = iter(
                {
                    "type": "http.request",
                    "body": chunk,
                    "more_body": i < len(chunks) - 1,
                }
                for i, chunk in enumerate(chunks)
            )
            sent, received = [], []

            async def receive():
                return next(messages)

            async def send(message):
                sent.append(message)

            async def downstream(scope, receive, send):
                received.append((await receive())["body"])
                await send(
                    {"type": "http.response.start", "status": 200, "headers": []}
                )

            await BoundedBody(downstream)(
                {"type": "http", "path": "/api/v1/billing/webhook", "headers": headers},
                receive,
                send,
            )
            return sent[0]["status"], received

        return asyncio.run(run())

    def test_exact_webhook_bytes_preserved(self):
        chunks = [b'{"signed":', b' "payload"}']
        self.assertEqual(self.invoke(chunks), (200, [b"".join(chunks)]))

    def test_actual_size_bounded_without_or_with_forged_length(self):
        chunks = [b"x" * MAX_BODY, b"y"]
        self.assertEqual(self.invoke(chunks), (413, []))
        self.assertEqual(self.invoke(chunks, [(b"content-length", b"4")]), (413, []))
        self.assertEqual(self.invoke([b"x" * MAX_BODY])[0], 200)

    def test_invalid_framing(self):
        for headers in [
            [(b"content-length", b"-1")],
            [(b"content-length", b"2")],
            [(b"content-length", b"1"), (b"content-length", b"1")],
            [(b"content-length", b"1"), (b"transfer-encoding", b"chunked")],
        ]:
            with self.subTest(headers=headers):
                self.assertEqual(self.invoke([b"x"], headers), (400, []))


class OriginTests(TestCase):
    def test_exact_origin(self):
        base = "https://research.example.org"
        self.assertTrue(origin_allowed(base, base))
        for bad in [
            "http://research.example.org",
            base + ":8080",
            base + ":0",
            base + ".evil.example",
            base + "/path",
            base + "?q=1",
            "null",
            "https://user@research.example.org",
        ]:
            self.assertFalse(origin_allowed(bad, base), bad)

    def test_gateway_origin_and_headers(self):
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"PUBLIC_ORIGIN": "https://research.example.org"}),
        ):
            service = Service(Archive(Path(tmp) / "research.db"), scheduled=False)
            with TestClient(create_app(service)) as client:
                headers = {
                    "X-Research": "settings",
                    "Origin": "https://research.example.org",
                }
                result = client.put("/api/settings/dcf", headers=headers, json={})
                self.assertEqual(result.status_code, 200)
                headers["Origin"] = "http://research.example.org"
                result = client.put("/api/settings/dcf", headers=headers, json={})
                self.assertEqual(result.status_code, 403)
                self.assertEqual(result.headers["x-frame-options"], "DENY")
                self.assertEqual(
                    result.headers["cross-origin-resource-policy"], "same-origin"
                )
                result = client.post(
                    "/api/v1/consent",
                    content=b"x" * (MAX_BODY + 1),
                    headers={"X-Research": "web"},
                )
                self.assertEqual(result.status_code, 413)


class OutboundTests(TestCase):
    @staticmethod
    def answer(*addresses):
        return [
            (
                socket.AF_INET6 if ":" in addr else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (addr, 443),
            )
            for addr in addresses
        ]

    def test_reject_unsafe_url_before_resolution(self):
        with patch("research.security.socket.getaddrinfo") as resolver:
            for url in [
                "http://public.example",
                "https://user:pass@public.example",
                "https://public.example:8080",
                "https://public.example/#fragment",
            ]:
                with self.assertRaises(ValueError):
                    public_https_endpoint(url)
            resolver.assert_not_called()

    def test_reject_nonpublic_and_mixed_dns_answers(self):
        for address in ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "ff02::1"]:
            with patch(
                "research.security.socket.getaddrinfo",
                return_value=self.answer("8.8.8.8", address),
            ):
                with self.assertRaises(ValueError):
                    public_https_endpoint("https://provider.example/api")
        with patch(
            "research.security.socket.getaddrinfo", return_value=self.answer("8.8.8.8")
        ):
            public_https_endpoint("https://provider.example/api")
