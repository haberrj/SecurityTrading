import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pyotp
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from fastapi.testclient import TestClient

from research.accounts import RISK
from research.app import create_app
from research.archive import Archive
from research.delivery import deliver, notify
from research.intelligence import Answer, evaluate
from research.service import Service
from research.vault import Vault
from tests.test_models import SESSION, company
from tests.test_service import MONDAY


class PlatformTests(TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.db = Archive(Path(tmp) / "m.db")
        self.db.publish([company()], SESSION, MONDAY)
        self.app = create_app(Service(self.db, scheduled=False))
        self.v = self.app.state.vault
        self.c = self.enterContext(TestClient(self.app))
        self.c.headers["X-Research"] = "web"
        self.path = "/api/v1/"
        self.pw = "Long private password 1234"

    def post(self, path, **data):
        return self.c.post(self.path + path, json=data)

    def get(self, path):
        return self.c.get(self.path + path).json()

    def code(self, owner, purpose):
        with self.v.tx() as t:
            return next(
                m["body"].split("\n\n")[1]
                for _, _, m in t.items("mail", owner)
                if purpose in m["subject"]
            )

    def user(self, name="test"):
        email = name + "@example.org"
        auth = dict(email=email, password=self.pw)
        self.assertEqual(self.post("register", name=name, **auth).status_code, 202)
        with self.v.tx() as t:
            owner = t.get("email", self.v.lookup(email))
        code = self.code(owner, "Verify")
        self.assertEqual(self.post("verify", token=code).status_code, 200)
        result = self.post("login", **auth)
        self.assertEqual(result.status_code, 200)
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertIn("SameSite=strict", result.headers["set-cookie"])
        return owner

    def test_isolation_portfolio_filters_journal_and_support(self):
        self.assertEqual(self.c.get(self.path + "workspace").status_code, 401)
        owner = self.user()
        watch = self.post("watch", symbol="FIX").json()
        self.assertEqual(
            self.post("portfolio", symbol="FIX", quantity=2, fee=1).status_code, 200
        )
        self.assertEqual(
            self.post("portfolio", symbol="FIX", quantity=-3).status_code, 422
        )
        self.assertEqual(self.get("portfolio")["positions"][0]["pnl"], -1)
        self.post("alert", symbol="FIX", kind="below", threshold=51)
        self.post("filters", name="A", cap=100, dcf=dict(years=10))
        j = self.post("journal", symbol="FIX", hypothesis="Private idea").json()
        self.post("journal", symbol="FIX", hypothesis="Revised", revises=j["id"])
        self.post("ticket", category="bug", title="Problem", body="Private ticket")
        data = self.get("workspace")
        self.assertEqual(len(data["journal"]), 2)
        self.assertEqual(data["filters"][0]["dcf"]["years"], 10)
        self.assertEqual(len(data["alert"]), 1)
        self.assertEqual(self.c.get(self.path + "admin").status_code, 403)
        self.post("logout")
        self.user("other")
        self.assertEqual(self.get("workspace")["journal"], [])
        self.assertEqual(self.get("workspace")["ticket"], [])
        self.assertEqual(self.get("portfolio")["positions"], [])
        self.assertEqual(
            self.post(
                "journal", symbol="FIX", hypothesis="test", revises=j["id"]
            ).status_code,
            404,
        )
        self.assertEqual(
            self.c.delete(self.path + "workspace/watch/" + watch["id"]).status_code, 404
        )
        self.assertFalse(
            any(
                b"Private idea" in p.read_bytes()
                for p in self.db.path.parent.glob("*")
                if p.is_file()
            )
        )
        with self.v.tx() as t:
            self.assertEqual(len(t.items("watch", owner)), 1)
            self.assertEqual(t.delete(owner, "watch", ""), 0)
            self.assertEqual(len(t.items("watch", owner)), 1)

    def test_consent_mfa_reset_export_delete(self):
        owner = self.user()
        c = self.post("consent", ads=False, analytics=False, risk_version=RISK).json()
        self.assertIn("receipt", c)
        self.assertEqual(self.get("me")["ad"], "")
        self.c.put(
            self.path + "profile", json=dict(name="Updated", theme="dark", avatar="🌊")
        )
        self.assertEqual(self.get("me")["user"]["name"], "Updated")
        key = self.post("mfa/begin", password=self.pw).json()["secret"]
        otp = pyotp.TOTP(key).now()
        recovery = self.post("mfa/enable", password=self.pw, otp=otp).json()["secret"]
        self.assertNotIn("password", self.get("export")["account"])
        self.assertEqual(
            self.post("recover", email="test@example.org").status_code, 202
        )
        code = self.code(owner, "Reset")
        self.assertEqual(
            self.post("reset", token=code, password=self.pw, otp=recovery).status_code,
            200,
        )
        self.assertIsNone(self.get("me")["user"])
        self.assertEqual(
            self.post("reset", token=code, password=self.pw, otp=recovery).status_code,
            400,
        )
        with patch("time.time", return_value=time.time() + 60):
            self.assertEqual(
                self.post(
                    "login",
                    email="test@example.org",
                    password=self.pw,
                    otp=pyotp.TOTP(key).now(),
                ).status_code,
                200,
            )
        with patch("time.time", return_value=time.time() + 120):
            self.assertEqual(
                self.post(
                    "delete", password=self.pw, otp=pyotp.TOTP(key).now()
                ).status_code,
                200,
            )
        with self.v.tx() as t:
            self.assertIsNone(t.get("user", owner))

    def test_rekey_and_integrity(self):
        a, b = Fernet(Fernet.generate_key()), Fernet(Fernet.generate_key())
        first = Fernet(Path(str(self.v.path) + ".account_keys").read_bytes())
        self.v.cipher = MultiFernet([a, first])
        with self.v.tx() as t:
            t.put("journal", "one", "value", "key")
        self.v.cipher = MultiFernet([b, a, first])
        with self.v.tx() as t:
            t.rotate()
        self.v.cipher = MultiFernet([b])
        with self.v.tx() as t:
            self.assertEqual(t.get("journal", "key", "one"), "value")
            self.assertIsNone(t.get("journal", "key", "two"))
            t.sql("UPDATE private_v1 SET owner='two' WHERE kind='journal'")
            with self.assertRaises(ValueError):
                t.get("journal", "key", "two")
        self.v.cipher = MultiFernet([a])
        with self.v.tx() as t:
            with self.assertRaises(InvalidToken):
                t.get("journal", "key")

    def test_email_retry_unsubscribe_aggregation(self):
        owner = self.user()
        delivered = []
        deliver(self.v, lambda *args: delivered.append(args))
        with self.v.tx() as t:
            user = t.get("user", owner)
            user.update(admin=True, in_app=True, email_alerts=True)
            t.put("user", owner, user, owner)
            for _ in range(2):
                notify(t, user, "trigger", "Alert", "Price")
        self.assertEqual(len(self.get("workspace")["notice"]), 1)
        deliver(self.v, lambda *a: (_ for _ in ()).throw(ConnectionError()))
        with self.v.tx() as t:
            _, _, m = t.items("mail", owner)[0]
            self.assertEqual(m["attempts"], 1)
            token = m["body"].split("#unsubscribe=")[1]
        self.post("unsubscribe", token=token)
        self.assertFalse(self.get("me")["user"]["email_alerts"])
        self.post("admin", action="flag", key="ai", percent=0)
        self.post("admin", action="idea", key="Idea", text="Feedback")
        key = self.get("posts")[0]["id"]
        self.post("vote/" + key)
        self.assertEqual(self.get("posts")[0]["votes"], 1)
        metrics = self.get("admin/metrics")
        self.assertEqual(metrics["accounts"], 1)
        self.assertNotIn(owner, json.dumps(metrics))
        self.assertNotIn("@example", json.dumps(metrics))

    def test_webhook_signatures_replays_and_entitlements(self):
        owner = self.user()
        self.assertEqual(self.post("billing/checkout").status_code, 403)
        payload = dict(
            id="evt1",
            object="event",
            created=1,
            type="customer.subscription.updated",
            livemode=False,
            data=dict(
                object=dict(
                    id="sub1",
                    customer="cus1",
                    metadata=dict(owner=owner),
                    status="active",
                    items=dict(data=[dict(price=dict(id="price1"))]),
                )
            ),
        )
        now = int(time.time())

        def send(key):
            raw = json.dumps(payload)
            sig = hmac.new(
                key.encode(), f"{now}.{raw}".encode(), hashlib.sha256
            ).hexdigest()
            return self.c.post(
                self.path + "billing/webhook",
                content=raw,
                headers={"Stripe-Signature": f"t={now},v1={sig}"},
            )

        with patch.dict(os.environ, STRIPE_WEBHOOK="fixture", STRIPE_PRICE="price1"):
            self.assertEqual(send("wrong").status_code, 400)
            self.assertEqual(send("fixture").status_code, 200)
            self.assertEqual(send("fixture").status_code, 200)
            self.assertEqual(self.get("me")["user"]["tier"], "premium")
            payload.update(id="evt2", created=2)
            payload["data"]["object"]["status"] = "canceled"
            send("fixture")
            self.assertEqual(self.get("me")["user"]["tier"], "free")
            with self.v.tx() as t:
                self.assertEqual(len(t.items("event")), 2)

    def test_grounded_ai_budget_and_cache(self):
        self.user()
        valid = Answer(
            thesis="x",
            catalysts="y",
            risks="r",
            valuation="v",
            uncertainty="high",
            citations=[0],
            abstain=False,
        )
        query = dict(symbol="FIX", report=1)
        self.assertEqual(self.post("research", **query).status_code, 403)
        with (
            patch.dict(os.environ, ENABLE_AI="1", AI_RESEARCH_DAILY_CALLS="1"),
            patch("research.intelligence.generate", return_value=(valid, 42)) as gen,
        ):
            self.assertEqual(self.post("research", **query).status_code, 200)
            self.assertEqual(self.post("research", **query).status_code, 200)
            self.assertEqual(gen.call_count, 1)
            self.assertEqual(
                self.post("research", **query, question="new").status_code, 429
            )
        self.assertEqual(evaluate([dict(issued=1)], 2), {"count": 0})

    def test_predictions_require_fixed_inputs_and_a_probability(self):
        self.user()
        answer = Answer(
            thesis="t",
            catalysts="c",
            risks="r",
            valuation="v",
            uncertainty="high",
            citations=[0],
            abstain=False,
        )
        query = dict(symbol="FIX", report=1, task="prediction")
        with (
            patch.dict(
                os.environ,
                ENABLE_AI="1",
                ENABLE_PREDICTION="1",
                AI_PREDICTION_DAILY_CALLS="3",
            ),
            patch("research.intelligence.generate", return_value=(answer, 42)) as gen,
        ):
            self.assertEqual(
                self.post(
                    "research", **query, question="Add more optimism"
                ).status_code,
                422,
            )
            self.assertEqual(
                self.post("research", **query, settings=dict(years=7)).status_code, 422
            )
            gen.assert_not_called()
            self.assertEqual(self.post("research", **query).status_code, 502)
            gen.return_value = (answer.model_copy(update={"probability": 0.55}), 42)
            self.assertEqual(
                self.post("research", **query).json()["answer"]["probability"], 0.55
            )

    def test_failed_login_counts_against_account_limit(self):
        self.user()
        with self.v.tx() as t:
            for _ in range(28):
                t.limit("login:" + self.v.lookup("test@example.org"), 30, 3600)
        failed = self.post(
            "login", email="test@example.org", password="wrong password 123"
        )
        self.assertEqual(failed.status_code, 401)
        self.assertEqual(
            self.post("login", email="test@example.org", password=self.pw).status_code,
            429,
        )

    def test_contract_compatibility_and_security(self):
        schema = self.get("openapi.json")
        self.assertEqual(schema["info"]["version"], "1.0.0")
        for path in ["status", "reports/1", "reports/1/FIX"]:
            self.assertEqual(self.get(path), self.c.get("/api/" + path).json())
        self.assertIn(
            "frame-ancestors 'none'", self.c.get("/").headers["content-security-policy"]
        )
        self.assertEqual(
            self.c.post(
                self.path + "register", headers={"Origin": "https://other.invalid"}
            ).status_code,
            403,
        )
        self.assertEqual(Vault(self.db).path, self.v.path)
