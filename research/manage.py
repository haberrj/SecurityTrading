"""Operator commands. Production secrets are read from file mounts, never CLI arguments."""

import argparse
import json
import os
import sqlite3
import time
from contextlib import closing
from getpass import getpass
from pathlib import Path

from cryptography.fernet import Fernet

from .accounts import save
from .database import open_archive
from .vault import Vault, environment, secret


def backup(archive, vault, target):
    """Encrypt independently authenticated chunks. Bind order and length in a sealed manifest."""
    import hashlib

    cipher = Fernet(secret("BACKUP_KEY"))
    target = Path(target)
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    hashes = []

    def write(data):
        encrypted = cipher.encrypt(data)
        (target / f"{len(hashes)}.backup").write_bytes(encrypted)
        hashes.append(hashlib.sha256(encrypted).hexdigest())

    with vault.tx() as t:
        # Never reinstate sessions, pending messages or ephemeral capabilities.
        rows = t.sql("""SELECT * FROM private_v1 WHERE kind NOT IN
              ('session','mail','pending_mfa','limit','verify','reset','unsubscribe')""").fetchall()
        write(json.dumps(rows).encode())
    with closing(sqlite3.connect(archive.path)) as db:
        db.execute("BEGIN")
        for (line,) in db.execute("SELECT id FROM reports ORDER BY id"):
            row = db.execute(
                "SELECT id,week,started,session,data FROM reports WHERE id=?", (line,)
            ).fetchone()
            write(json.dumps(row[:4]).encode() + b"\n" + row[4])
        preferences = db.execute("SELECT name,value FROM preferences").fetchall()
        events = (
            db.execute("SELECT * FROM events").fetchall()
            if db.execute("SELECT name FROM sqlite_master WHERE name='events'").fetchone()
            else []
        )
        write(json.dumps(dict(preferences=preferences, events=events)).encode())
    manifest = dict(version=1, hashes=hashes, created=int(time.time()), environment=environment())
    (target / "manifest.backup").write_bytes(cipher.encrypt(json.dumps(manifest).encode()))


def restore(archive, vault, target):
    import hashlib

    from .feeds import FeedStore

    cipher = Fernet(secret("BACKUP_KEY"))
    target = Path(target)
    manifest = json.loads(cipher.decrypt((target / "manifest.backup").read_bytes()))
    if manifest["version"] != 1 or manifest["environment"] != environment():
        raise ValueError("Wrong restore environment")
    hashes = manifest["hashes"]

    def read(i):
        raw = (target / f"{i}.backup").read_bytes()
        if hashlib.sha256(raw).hexdigest() != hashes[i]:
            raise ValueError("Invalid backup component")
        return cipher.decrypt(raw)

    FeedStore(archive.path)
    with closing(sqlite3.connect(archive.path)) as db, db, vault.tx() as t:
        if (
            archive.index()
            or t.sql("SELECT 1 FROM private_v1 WHERE kind!='meta'").fetchone()
            or db.execute("SELECT 1 FROM preferences UNION SELECT 1 FROM events").fetchone()
        ):
            raise ValueError("Restore requires empty targets")
        for row in json.loads(read(0)):
            value = t.decode(row)
            if row[0] == "meta":
                if value != t.get("meta", "schema"):
                    raise ValueError("Wrong account keys")
            else:
                t.sql("INSERT INTO private_v1 VALUES (?,?,?,?,?,?)", row)
        for i in range(1, len(hashes) - 1):
            head, data = read(i).split(b"\n", 1)
            db.execute("INSERT INTO reports VALUES (?,?,?,?,?)", (*json.loads(head), data))
        extra = json.loads(read(len(hashes) - 1))
        db.executemany("INSERT INTO preferences VALUES (?,?)", extra["preferences"])
        db.executemany("INSERT INTO events VALUES (?,?,?,?,?,?)", extra["events"])
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Restore failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=[
            "migrate",
            "migrate-market",
            "retry-job",
            "check",
            "rotate",
            "admin",
            "code",
            "backup",
            "restore",
            "evaluate",
            "release",
        ],
    )
    parser.add_argument("--path")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--grant-runtime",
        action="store_true",
        help="Grant permissions to existing st_* roles",
    )
    parser.add_argument(
        "--job",
        choices=[
            "ingestion",
            "analysis",
            "delivery",
            "events",
            "quotes",
            "alerts",
            "monitor",
        ],
    )
    parser.add_argument("--cutoff")
    args = parser.parse_args()
    if args.command == "evaluate":
        from .intelligence import evaluate

        if not args.cutoff or not args.path:
            parser.error("--cutoff and --path are required")
        print(json.dumps(evaluate(json.loads(Path(args.path).read_text()), args.cutoff)))
        return
    if args.command == "release":
        from .release import check

        if environment() == "production":
            check()
        elif environment() == "staging":
            if not (
                os.getenv("MARKET_URL", "").startswith("https://")
                and secret("MARKET_TOKEN")
                and os.getenv("DISPLAY_RIGHTS") == "1"
            ):
                raise RuntimeError("Staging requires an authorized gateway")
        else:
            check()
        return
    if args.command == "migrate":
        os.environ["MIGRATE"] = "1"
        # Account migrations require only the Vault owner connection.
        Vault(Path(os.getenv("RESEARCH_DB", "data/research.sqlite3")))
        return
    if args.command == "migrate-market":
        from .database import migrate, pool
        from .migration import import_sqlite

        with pool(secret("RESEARCH_DATABASE_URL")).connection() as conn:
            migrate(conn)
            if args.grant_runtime:
                from .bootstrap import grants

                grants(conn, None)
            if args.path:
                print(json.dumps(import_sqlite(conn, args.path, args.dry_run)))
            if args.dry_run:
                conn.rollback()
        return
    db = open_archive()
    if args.command == "retry-job":
        if not args.job:
            parser.error("--job is required")
        with db.pool.connection() as conn:
            row = conn.execute(
                """UPDATE jobs SET stage='queued',due=0,attempts=0,error=NULL
            WHERE name=%s AND stage IN ('delayed','quarantined') AND lease=0 RETURNING name""",
                (args.job,),
            ).fetchone()
            if not row:
                raise ValueError("No failed job to retry")
            from .vault import uid

            conn.execute(
                "INSERT INTO job_history(token,name,started,finished,outcome) VALUES(%s,%s,%s,%s,'operator retry')",
                (uid(), args.job, int(time.time()), int(time.time())),
            )
        return
    vault = Vault(db)
    if args.command in ("backup", "restore"):
        if not args.path:
            parser.error("--path is required")
        if hasattr(db, "pool"):
            from . import recovery

            (recovery.backup if args.command == "backup" else recovery.restore)(
                db, vault, args.path
            )
        else:
            (backup if args.command == "backup" else restore)(db, vault, args.path)
        return
    with vault.tx() as t:
        if args.command == "rotate":
            t.rotate()
        if args.command in ("admin", "code"):
            owner = t.get("email", vault.lookup(getpass("Account email: ").strip().lower()))
            user = t.get("user", owner) if owner else None
            if not user:
                raise ValueError("Unknown account")
            if args.command == "code":
                if environment() != "development":
                    raise ValueError("Development only")
                for _, _, mail in t.items("mail", owner):
                    if mail["category"] == "account":
                        print(mail["body"])
            else:
                if not user["verified"]:
                    raise ValueError("Verify email first")
                user["admin"] = True
                save(t, user)
                t.audit(owner, "admin_granted")
        if args.command == "check":
            for row in t.sql("SELECT * FROM private_v1"):
                t.decode(row)
            if db.index():
                db.read(db.index()[0]["id"])


if __name__ == "__main__":
    main()
