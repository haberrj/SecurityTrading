"""Authenticated streaming backups for shared research, plus a separate private export."""

import hashlib
import json
import time
from pathlib import Path

from cryptography.fernet import Fernet
from psycopg import sql

from .platformkit import environment, secret

# Derived caches, queued tasks and account sessions are deliberately ephemeral.
TABLES = (
    "preferences",
    "quotes",
    "quote_versions",
    "events",
    "sources",
    "observations",
    "batches",
    "inputs",
    "reports",
    "valuations",
    "imports",
)
CHUNK = 1024 * 1024


def backup(archive, vault, target):
    root = Path(target)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    cipher = Fernet(secret("BACKUP_KEY"))
    hashes = []
    ends = {}

    def write(block):
        data = cipher.encrypt(bytes(block))
        (root / f"{len(hashes)}.backup").write_bytes(data)
        hashes.append(hashlib.sha256(data).hexdigest())

    with vault.tx() as t:
        for record in t.sql("""SELECT * FROM private_v1 WHERE kind NOT IN
           ('session','scenario','mail','pending_mfa','limit','verify','reset','unsubscribe')"""):
            write(json.dumps(record).encode())
        ends["accounts"] = len(hashes)
    with archive.pool.connection() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for table in TABLES:
            buf = bytearray()
            with db.cursor().copy(
                sql.SQL("COPY {} TO STDOUT").format(sql.Identifier(table))
            ) as stream:
                for record in stream:
                    buf.extend(record)
                    if len(buf) >= CHUNK:
                        write(buf)
                        buf.clear()
            if buf:
                write(buf)
            ends[table] = len(hashes)
    manifest = dict(
        version=2, environment=environment(), created=int(time.time()), hashes=hashes, ends=ends
    )
    (root / "manifest.backup").write_bytes(cipher.encrypt(json.dumps(manifest).encode()))


def restore(archive, vault, target):
    root = Path(target)
    cipher = Fernet(secret("BACKUP_KEY"))
    manifest = json.loads(cipher.decrypt((root / "manifest.backup").read_bytes()))
    if manifest["version"] != 2 or manifest["environment"] != environment():
        raise ValueError("Wrong restore environment")

    def read(index):
        data = (root / f"{index}.backup").read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["hashes"][index]:
            raise ValueError("Backup integrity failure")
        return cipher.decrypt(data)

    ends = manifest["ends"]
    with archive.pool.connection() as db, vault.tx() as t:
        if t.sql("SELECT 1 FROM private_v1 WHERE kind!='meta'").fetchone():
            raise ValueError("Restore requires empty account database")
        for name in TABLES:
            if db.execute(
                sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(name))
            ).fetchone():
                raise ValueError("Restore requires empty market database")
        for i in range(ends["accounts"]):
            record = json.loads(read(i))
            value = t.decode(record)
            if record[0] == "meta":
                if value != t.get("meta", "schema"):
                    raise ValueError("Wrong account keys")
            else:
                t.sql("INSERT INTO private_v1 VALUES (?,?,?,?,?,?)", record)
        start = ends["accounts"]
        for table in TABLES:
            with db.cursor().copy(
                sql.SQL("COPY {} FROM STDIN").format(sql.Identifier(table))
            ) as stream:
                for i in range(start, ends[table]):
                    stream.write(read(i))
            start = ends[table]
        for table in ("observations", "batches", "reports"):
            db.execute(
                sql.SQL(
                    "SELECT setval(pg_get_serial_sequence(%s,'id'),coalesce(max(id),1),count(*)>0) FROM {}"
                ).format(sql.Identifier(table)),
                (table,),
            )
