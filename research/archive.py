"""SQLite archive. One transaction per completed screen. Readers never see a partial write."""

import json
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .report import build
from .valuation import DEFAULT, DCFSettings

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
            db.execute("""CREATE TABLE IF NOT EXISTS preferences (
                name TEXT PRIMARY KEY, value TEXT NOT NULL)""")

    def defaults(self):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT value FROM preferences WHERE name='dcf'").fetchone()
        return DCFSettings.model_validate_json(row[0]) if row else DEFAULT

    def save_defaults(self, settings):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO preferences(name, value) VALUES ('dcf', ?)",
                (settings.model_dump_json(),),
            )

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
            data = dict(json.loads(zlib.decompress(row[0])), id=report_id)
            # Pre-settings archives all used the original five-year assumptions.
            data.setdefault("assumptions", DEFAULT.model_dump())
            return data
        return None

    def prior(self, week):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT id FROM reports WHERE week < ? ORDER BY id DESC LIMIT 1", (week,)
            ).fetchone()
        return self.read(row[0]) if row else None

    def view(self, report_id, settings=None):
        data = self.read(report_id)
        if not data or not settings or data["assumptions"] == settings.model_dump():
            return data
        result = build(
            data["rows"], data["session"], self.prior(data["week"]), settings, replay=True
        )
        return dict(
            result,
            id=data["id"],
            week=data["week"],
            started=data["started"],
            original_assumptions=data["assumptions"],
            published=data.get("published", data["started"]),
        )

    def publish(self, observations, session, now, settings=DEFAULT):
        week = monday(now).date().isoformat()
        started = now.astimezone(BERLIN).isoformat(timespec="seconds")
        index = self.index()
        if index and session < index[0]["session"]:
            raise ValueError("Source returned an older session than the archive.")
        report = build(observations, session, self.prior(week), settings)
        report.update(
            started=started,
            week=week,
            version=2,
            published=datetime.now(BERLIN).isoformat(timespec="seconds"),
            benchmark=observations[0].get("benchmark") if observations else None,
        )
        data = zlib.compress(json.dumps(report, allow_nan=False, separators=(",", ":")).encode())
        with closing(sqlite3.connect(self.path)) as db, db:
            result = db.execute(
                "INSERT INTO reports(week,started,session,data) VALUES(?,?,?,?)",
                (week, started, session, data),
            )
            return result.lastrowid
