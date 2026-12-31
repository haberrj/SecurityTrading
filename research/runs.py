"""One renewable, fenced PostgreSQL claim per logical task, independent of the broker."""

import logging
import secrets
import threading
import time

from psycopg.types.json import Jsonb

from .platformkit import retry_delay
from .vault import uid

log = logging.getLogger(__name__)
LEASE = 120


class LostLease(RuntimeError):
    pass


class Run:
    def __init__(self, pool, name, queue):
        self.pool, self.name, self.queue = pool, name, queue
        self.token = uid()
        self.stop = threading.Event()
        self.stats = {}

    def check(self, db):
        if not db.execute(
            "SELECT 1 FROM jobs WHERE name=%s AND token=%s AND lease>%s FOR UPDATE",
            (self.name, self.token, int(time.time())),
        ).fetchone():
            raise LostLease()

    def claim(self):
        now = int(time.time())
        with self.pool.connection() as db:
            db.execute(
                "INSERT INTO jobs(name,queue) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                (self.name, self.queue),
            )
            row = db.execute(
                """UPDATE jobs SET started=%s,heartbeat=%s,token=%s,lease=%s,stage='running',
              finished=NULL,progressed=NULL,error=NULL,completed=0,total=0,available=0,coverage=NULL
              WHERE name=%s AND lease<=%s AND due<=%s AND stage!='quarantined' RETURNING attempts""",
                (now, now, self.token, now + LEASE, self.name, now, now),
            ).fetchone()
            if not row:
                return False
            self.attempt = row[0]
            db.execute(
                "UPDATE job_history SET outcome='expired',finished=%s WHERE name=%s AND finished IS NULL",
                (now, self.name),
            )
            db.execute(
                "INSERT INTO job_history(token,name,started) VALUES(%s,%s,%s)",
                (self.token, self.name, now),
            )
        return True

    def heartbeat(self):
        while not self.stop.wait(LEASE / 4):
            try:
                now = int(time.time())
                with self.pool.connection() as db:
                    self.check(db)
                    db.execute(
                        "UPDATE jobs SET lease=%s,heartbeat=%s WHERE token=%s",
                        (now + LEASE, now, self.token),
                    )
            except Exception as exc:
                log.error("heartbeat job=%s error=%s", self.name, type(exc).__name__)
                return

    def progress(self, done, total, available=0):
        self.stats.update(completed=done, total=total, available=available)
        if done != total and done % 20 and done > 3:
            return
        with self.pool.connection() as db:
            self.check(db)
            db.execute(
                "UPDATE jobs SET completed=%s,total=%s,available=%s,coverage=%s,progressed=%s WHERE token=%s",
                (done, total, available, Jsonb(self.stats), int(time.time()), self.token),
            )

    def execute(self, task):
        if not self.claim():
            return
        pulse = threading.Thread(target=self.heartbeat, daemon=True)
        pulse.start()
        error = None
        due = time.time() + LEASE
        stage = "idle"
        try:
            due = task(self)
        except Exception as exc:
            error = type(exc).__name__
            if isinstance(exc, ValueError):
                for prefix, reason in (
                    ("Feed outage.", "InsufficientCoverage"),
                    ("Unexpected index size", "DirectorySize"),
                    ("The reference session is stale", "StaleReference"),
                    ("Insufficient quote coverage", "InsufficientCoverage"),
                    ("Stale session", "StaleReference"),
                    ("Mixed or future session", "InvalidSession"),
                    ("Incomplete market snapshot", "IncompleteSnapshot"),
                ):
                    if str(exc).startswith(prefix):
                        error = reason
                        break
            log.error("job=%s run=%s failure=%s", self.name, self.token, error)
            stage = "quarantined" if self.attempt >= 7 else "delayed"
            due = time.time() + retry_delay(self.attempt) + secrets.randbelow(15)
            raise
        finally:
            self.stop.set()
            pulse.join(timeout=3)
            now = int(time.time())
            with self.pool.connection() as db:
                self.check(db)
                db.execute(
                    """UPDATE jobs SET error=%s,stage=%s,attempts=%s,lease=0,
                 due=%s,finished=%s,coverage=%s,success=CASE WHEN %s THEN success ELSE %s END
                 WHERE token=%s""",
                    (
                        error,
                        stage,
                        self.attempt + 1 if error else 0,
                        int(due),
                        now,
                        Jsonb(self.stats),
                        bool(error),
                        now,
                        self.token,
                    ),
                )
                db.execute(
                    "UPDATE job_history SET finished=%s,outcome=%s,detail=%s WHERE token=%s",
                    (now, error or "success", Jsonb(self.stats), self.token),
                )
                db.execute(
                    "DELETE FROM job_history WHERE name=%s AND finished<%s",
                    (self.name, now - 7 * 86400),
                )
