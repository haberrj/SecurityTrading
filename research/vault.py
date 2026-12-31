"""Version 1 of the account store. No joins or foreign keys to the market archive."""

import base64
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet, MultiFernet

from .platformkit import digest as digest
from .platformkit import environment as environment
from .platformkit import secret as secret


def private(path, name):
    key = secret(name)
    if key:
        return key
    if environment() != "development":
        raise RuntimeError(f"Mount {name}_FILE")
    file = Path(str(path) + "." + name.lower())
    if not file.exists():
        # Dashboard and operations can start simultaneously on a new local volume.
        from tempfile import NamedTemporaryFile

        file.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=file.parent) as tmp:
            tmp.write(Fernet.generate_key())
            tmp.flush()
            try:
                os.link(tmp.name, file)
            except FileExistsError:
                pass
    return file.read_text().strip()


def uid():
    return secrets.token_urlsafe(18)


class Vault:
    def __init__(self, archive):
        self.path = Path(str(archive if isinstance(archive, Path) else archive.path) + ".accounts")
        self.url = secret("ACCOUNT_DATABASE_URL")
        if environment() != "development":
            from psycopg.conninfo import conninfo_to_dict

            if not self.url or conninfo_to_dict(self.url).get("sslmode") != "verify-full":
                raise RuntimeError("Account database requires PostgreSQL with verified TLS")
        self.index_key = base64.urlsafe_b64decode(private(self.path, "ACCOUNT_INDEX_KEY"))
        if len(self.index_key) != 32:
            raise RuntimeError("Invalid index key")
        self.cipher = MultiFernet(
            [Fernet(k.strip()) for k in private(self.path, "ACCOUNT_KEYS").split(",")]
        )
        with self.tx() as t:
            if environment() == "development" or os.getenv("MIGRATE") == "1":
                t.sql("""CREATE TABLE IF NOT EXISTS private_v1 (
                    kind TEXT NOT NULL, owner TEXT NOT NULL, id TEXT NOT NULL,
                    created BIGINT NOT NULL, expires BIGINT NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY (kind,id))""")
                t.sql("CREATE INDEX IF NOT EXISTS private_owner ON private_v1(owner,kind,created)")
            meta = t.get("meta", "schema")
            expect = {
                "version": 1,
                "environment": environment(),
                "index": self.lookup("self-check"),
            }
            if meta is None:
                t.put("meta", "-", expect, "schema")
            elif meta != expect:
                raise RuntimeError("Check deployment environment, schema and keys")

    def lookup(self, value):
        return hmac.digest(self.index_key, value.encode(), "sha256").hex()

    @contextmanager
    def tx(self):
        if self.url:
            import psycopg

            db = psycopg.connect(self.url, connect_timeout=5)
        else:
            db = sqlite3.connect(self.path, timeout=10)
        try:
            t = Transaction(self, db)
            # Serialize short read/modify/write transactions across web and workers.
            t.sql("SELECT pg_advisory_xact_lock(864743)" if self.url else "BEGIN IMMEDIATE")
            yield t
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()


class Transaction:
    def __init__(self, vault, db):
        self.vault = vault
        self.db = db

    def sql(self, statement, params=()):
        if self.vault.url:
            statement = statement.replace("?", "%s")
        return self.db.execute(statement, params)

    def decode(self, row):
        kind, owner, key, created, expires, body = row
        *context, value = json.loads(self.vault.cipher.decrypt(body.encode()))
        if context != [kind, owner, key, created, expires]:
            raise ValueError("Account record mismatch")
        return value

    def put(self, kind, owner, value, key=None, ttl=0):
        key = key or uid()
        created = int(time.time())
        context = (kind, owner, key, created, created + ttl if ttl else 0)
        data = json.dumps([*context, value], allow_nan=False).encode()
        body = self.vault.cipher.encrypt(data).decode()
        done = self.sql(
            """INSERT INTO private_v1 VALUES(?,?,?,?,?,?)
            ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body,
            created=excluded.created,expires=excluded.expires
            WHERE private_v1.owner=excluded.owner""",
            (*context, body),
        )
        if done.rowcount != 1:
            raise ValueError("Conflicting record")
        return key

    def get(self, kind, key, owner=None):
        row = self.sql(
            "SELECT * FROM private_v1 WHERE kind=? AND id=? AND (expires=0 OR expires>?)",
            (kind, key, int(time.time())),
        ).fetchone()
        if row and (owner is None or row[1] == owner):
            return self.decode(row)
        return None

    def items(self, kind, owner=None):
        query = "SELECT * FROM private_v1 WHERE kind=? AND (expires=0 OR expires>?)"
        args = (kind, int(time.time()))
        if owner is not None:
            query += " AND owner=?"
            args += (owner,)
        return [
            (r[1], r[2], self.decode(r)) for r in self.sql(query + " ORDER BY created,id", args)
        ]

    def delete(self, owner, kind=None, key=None):
        if key is not None:
            if kind is None:
                raise ValueError("A record ID requires a record type")
            return self.sql(
                "DELETE FROM private_v1 WHERE owner=? AND kind=? AND id=?",
                (owner, kind, key),
            ).rowcount
        if kind is not None:
            return self.sql(
                "DELETE FROM private_v1 WHERE owner=? AND kind=?", (owner, kind)
            ).rowcount
        return self.sql("DELETE FROM private_v1 WHERE owner=?", (owner,)).rowcount

    def audit(self, owner, event):
        self.put("audit", owner, {"action": event, "at": int(time.time())}, ttl=90 * 86400)

    def rotate(self):
        for row in self.sql("SELECT * FROM private_v1").fetchall():
            self.decode(row)
            self.sql(
                "UPDATE private_v1 SET body=? WHERE kind=? AND id=?",
                (self.vault.cipher.rotate(row[5].encode()).decode(), row[0], row[2]),
            )

    def limit(self, scope, maximum, seconds):
        from fastapi import HTTPException

        key = self.vault.lookup(scope + ":" + str(int(time.time()) // seconds))
        n = self.get("limit", key) or 0
        if n >= maximum:
            raise HTTPException(429, "Rate limit reached. Try later.")
        self.put("limit", "-", n + 1, key, seconds * 2)
