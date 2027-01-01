#!/bin/sh
# Exercise only a new, disposable Compose project.
set -eu
project=research-smoke-$(openssl rand -hex 8)
export COMPOSE_PROJECT_NAME=$project COMPOSE_FILE=compose.yaml PORT=8000
export SCHEDULED=0 BACKGROUND=0 APP_ENV=development
export RESEARCH_IMAGE="$project:local" RESEARCH_DB=data/research.sqlite3
tmp=$(mktemp -d)
export RUNTIME_ENV="$tmp/empty" INGESTION_ENV="$tmp/empty"
export SECRETS_DIR="$tmp/web" PROVIDER_SECRETS_DIR="$tmp/providers"
mkdir "$SECRETS_DIR" "$PROVIDER_SECRETS_DIR"
touch "$RUNTIME_ENV"
export COMPOSE_ENV_FILES="$RUNTIME_ENV"
trap 'docker compose down --volumes; rm -rf "$tmp"' EXIT
base="http://127.0.0.1:$PORT"
docker compose config --quiet
APP_ENV=staging ROLE_DIR="$tmp/roles" docker compose -f compose.yaml -f deploy/managed.yaml config --quiet
docker compose build dashboard
# Seed an archive using the legacy SQLite contract without contacting financial providers.
python -c 'from tests.test_models import company; import json; print(json.dumps(company()))' |
  docker compose run -T --rm --no-deps dashboard python -c '
import json, sys
from datetime import datetime
from research.archive import Archive, BERLIN
item=json.load(sys.stdin)
a=Archive("data/research.sqlite3")
assert not a.index()
assert a.publish([item],item["close_date"],datetime(2026,12,28,9,tzinfo=BERLIN))==1
'
if ! docker compose up --no-build -d --wait --wait-timeout 180; then
  docker compose ps -a
  docker compose logs --tail 40
  exit 1
fi
curl -fsS "$base/api/v1/me" >/dev/null
docker compose exec -T dashboard python -m research.manage check
curl -fsS "$base/api/status" | python -c 'import json,sys; assert [r["id"] for r in json.load(sys.stdin)["reports"]]==[1]'
test "$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'X-Research: refresh' "$base/api/refresh")" = 410
docker compose exec -T dashboard python -c '
from research.database import open_archive
from research.platformkit import secret
assert hasattr(open_archive(), "pool")
assert not secret("MARKET_TOKEN") and not secret("CELERY_BROKER_URL")
'
# Persist a scenario, then interrupt the web process, broker and database.
docker compose stop calculation-worker
curl -fsS -c "$tmp/cookies" -H 'X-Research: web' -H 'Content-Type: application/json' \
    -d '{"years":8}' "$base/api/v1/scenarios/1" > "$tmp/request"
job=$(python -c 'import json,sys; result=json.load(sys.stdin); assert result["state"]=="queued"; print(result["job"])' < "$tmp/request")
docker compose stop dashboard
docker compose restart redis db
docker compose start calculation-worker
docker compose exec -T calculation-worker python - <<'PY'
import time
from research.tasks import runtime
archive=runtime().archive
for _ in range(90):
    with archive.pool.connection() as conn:
        if conn.execute("SELECT count(*) FROM scenarios WHERE state='ready'").fetchone()[0]==1:
            break
    time.sleep(1)
else:
    raise RuntimeError("Calculation did not recover while web was stopped")
assert len(archive.index())==1
PY
docker compose up -d --no-build --wait --wait-timeout 180
curl -fsS -b "$tmp/cookies" "$base/api/v1/scenarios/$job" | python -c 'import json,sys; assert json.load(sys.stdin)["state"]=="ready"'
curl -fsS "$base/api/reports/1" | python -c 'import json,sys; assert json.load(sys.stdin)["assumptions"]["years"]==5'
docker compose exec -T dashboard python -m research.manage check
