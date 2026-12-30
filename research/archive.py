"""SQLite archive. One transaction per completed screen. Readers never see a partial write."""

import json
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .report import build

BERLIN = ZoneInfo("Europe/Berlin")


def monday(now):
    local = now.astimezone(BERLIN)
    day = local.date() - timedelta(days=local.weekday())
    due = datetime.combine(day, time(9), BERLIN)
    return due if local >= due else due - timedelta(days=7)


class Archive:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY, week TEXT NOT NULL, started TEXT NOT NULL,
                session TEXT NOT NULL, data BLOB NOT NULL)""")

    def index(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    "SELECT id, week, started, session FROM reports ORDER BY id DESC"
                )
            ]

    def read(self, report_id):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT data FROM reports WHERE id=?", (report_id,)).fetchone()
        if row:
            return dict(json.loads(zlib.decompress(row[0])), id=report_id)
        return None

    def publish(self, observations, session, now):
        week = monday(now).date().isoformat()
        started = now.astimezone(BERLIN).isoformat(timespec="seconds")
        index = self.index()
        if index and session < index[0]["session"]:
            raise ValueError("Source returned an older session than the archive.")
        prior = next((r["id"] for r in index if r["week"] < week), None)
        report = build(observations, session, self.read(prior) if prior else None)
        report.update(started=started, week=week)
        data = zlib.compress(json.dumps(report, allow_nan=False, separators=(",", ":")).encode())
        with closing(sqlite3.connect(self.path)) as db, db:
            result = db.execute(
                "INSERT INTO reports(week,started,session,data) VALUES(?,?,?,?)",
                (week, started, session, data),
            )
            return result.lastrowid
