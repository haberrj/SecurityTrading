#!/bin/sh
set -eu
: "${APP_ENV:?Set APP_ENV to staging or production}"
: "${RESEARCH_IMAGE:?Provide an immutable image reference}"
: "${RUNTIME_ENV:?Supply the environment file}"
: "${SECRETS_DIR:?Supply the environment secret directory}"
: "${PORT:?Set the local port}"
case "$APP_ENV" in production|staging) ;; *) exit 2 ;; esac
case "$RESEARCH_IMAGE" in *@sha256:*) ;; *) echo 'Pin the application image by digest' >&2; exit 2 ;; esac
export COMPOSE_PROJECT_NAME="securities-$APP_ENV"
export COMPOSE_FILE=compose.yaml:deploy/managed.yaml
export COMPOSE_ENV_FILES="$RUNTIME_ENV"
docker compose config --quiet
docker compose pull
if [ "$APP_ENV" = production ]; then
  docker compose run --rm --no-deps preflight
fi
docker compose run --rm --no-deps dashboard python -m research.manage check
previous=$(docker compose images -q dashboard | head -1)
if ! docker compose up -d --no-build --wait --wait-timeout 120 ||
   ! curl --fail --silent "http://127.0.0.1:$PORT/api/v1/me" >/dev/null ||
   ! curl --fail --silent "http://127.0.0.1:$PORT/" | grep -q 'Securities Analysis'; then
  if [ -n "$previous" ]; then
    docker image tag "$previous" "securities-rollback:$APP_ENV"
    RESEARCH_IMAGE="securities-rollback:$APP_ENV" docker compose up -d --no-build --wait
  fi
  exit 1
fi
