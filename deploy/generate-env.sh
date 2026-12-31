#!/bin/sh
# Local development only. Never replace local settings or credentials.
set -eu
umask 077
set -C
case "${PORT:-8002}" in *[!0-9]*) echo "Expected a numeric PORT" >&2; exit 2 ;; esac
if [ ! -e .env ]; then
  cat > .env <<EOF
APP_ENV=development
PORT=${PORT:-8002}
SCHEDULED=1
BACKGROUND=1
UNIVERSES=sp500
ANALYSIS_MINUTES=60
QUOTE_MINUTES=15
SEC_USER_AGENT=
EOF
fi
if [ ! -e .env.ingestion ]; then
  cat > .env.ingestion <<'EOF'
ESTIMATES_SECONDS=86400
FILINGS_SECONDS=86400
DIRECTORY_SECONDS=86400
REFERENCE_SECONDS=900
PRICES_SECONDS=86400
# MARKET_TOKEN_FILE=/run/providers/market_token
# PROVIDER_LIMITS='{"finviz.com":{"daily_limit":600,"spacing":1.15}}'
EOF
fi
mkdir -p .providers .secrets
