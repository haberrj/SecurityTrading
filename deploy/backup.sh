#!/bin/sh
set -eu
umask 077
: "${RESTIC_REPOSITORY:?Set an encrypted offsite repository for this environment}"
: "${RESTIC_PASSWORD_FILE:?Supply the repository key via secret mount}"
: "${APP_ENV:?Choose an environment}"
if [ "$APP_ENV" != development ]; then
  export COMPOSE_FILE=compose.yaml:deploy/managed.yaml COMPOSE_ENV_FILES="${RUNTIME_ENV:?}" COMPOSE_PROJECT_NAME="securities-$APP_ENV"
fi
case "$RESTIC_REPOSITORY" in s3:*|sftp:*|rest:*|azure:*|b2:*|gs:*) ;; *) echo "Use an offsite repository" >&2; exit 1 ;; esac
stamp=$(date -u +%Y%m%dT%H%M%SZ)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Only encrypted components are copied out of the service container.
docker compose exec -T dashboard python -m research.manage backup --path "/app/data/$stamp.backup"
docker compose cp "dashboard:/app/data/$stamp.backup" "$tmp/snapshot"
(cd "$tmp" && restic backup --tag "securities-$APP_ENV" snapshot)
restic check
docker compose exec -T dashboard python -c "import shutil; shutil.rmtree('/app/data/$stamp.backup')"
restic forget --tag "securities-$APP_ENV" --group-by tags --keep-hourly 24 --keep-daily 7 --keep-weekly 4 --keep-monthly 3
