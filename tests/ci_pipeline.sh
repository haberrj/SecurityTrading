#!/bin/sh
# Use throwaway services bound to random loopback ports. No external market calls.
set -eu
password=$(openssl rand -hex 24)
export TEST_ROLE_PASSWORD=$(openssl rand -hex 24)
pg=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD="$password" postgres:17-alpine)
broker=
trap 'docker rm -f "$pg" ${broker:+"$broker"} >/dev/null' EXIT
broker=$(docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine)
export TEST_DATABASE_URL="postgresql://postgres:$password@$(docker port "$pg" 5432/tcp)/postgres"
export TEST_BROKER_URL="redis://$(docker port "$broker" 6379/tcp)/0"
for i in $(seq 1 60); do
    if docker exec "$pg" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
    sleep 1
done
python -m unittest -v tests.test_pipeline
python -m tests.benchmark
