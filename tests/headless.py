"""Offline Celery process fixture. Only the upstream adapter and timer are replaced."""

import sys
from unittest.mock import patch

from research.tasks import app
from tests.test_models import company


def source(now, progress, client, on_row):
    session = now.date().isoformat()
    value = company(close_date=session)
    on_row(value, session)
    progress(3, 3)
    return [value], session


if __name__ == "__main__":
    for job in ("analysis", "ingestion"):
        app.conf.beat_schedule[job]["schedule"] = 2
    with (
        patch("research.ingestion.collect", source),
        patch("research.network.urlopen", side_effect=AssertionError),
        patch("research.feeds.remote", side_effect=AssertionError),
    ):
        app.start(sys.argv[1:])
