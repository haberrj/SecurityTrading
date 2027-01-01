# Shared market workers

The dashboard is a reader of published reports. Only scheduled ingestion can reach financial providers. The developer stack uses PostgreSQL 17 and Redis 7 on private Docker networks. Only the dashboard publishes a loopback port. Each application container uses the same image. Run a single Beat scheduler per environment. Run `docker compose build dashboard` before starting the stack.

## Upgrade an existing installation

Use the directory and Compose project name that own the current `reports` volume. These commands assume the previous single-dashboard installation on the research branch. Back up the entire stopped volume. It can contain private records and key material. Use an encrypted, access-restricted destination outside the checkout. Preserve any separate account database, environment files and secrets in their own protected backups.

```sh
umask 077
backup=$(mktemp -d "$HOME/securitytrading-backup.XXXXXXXX")
git rev-parse HEAD > "$backup/commit"
docker compose stop dashboard
docker compose cp dashboard:/app/data/. "$backup/"
test -f "$backup/research.sqlite3"
```

Check the copy before continuing. If the file uses a different path, supply the existing path via `RESEARCH_DB` in the Compose environment. Confirm retention rights for the data being imported. Preserve the original image by tagging its ID if a local rollback may be needed. Keep a working copy of the old configuration.

```sh
git pull --ff-only origin refactor/weekly-equity-research
sh deploy/generate-env.sh
# Confirm PORT=8002, SCHEDULED=1, UNIVERSES=sp500 and SEC_USER_AGENT in .env
docker compose config --quiet
docker compose build dashboard
docker compose up -d
docker compose ps -a
docker compose logs migrate ingestion-worker analysis-worker
curl -fsS http://127.0.0.1:8002/api/status | python3 -m json.tool
```

The generator creates missing files only. It defaults to 8002 for co-hosting. The Compose fallback without a port setting is 8000. Use the actual host port in the URL. If using a custom file, use `docker compose --env-file /path/to/file` and set `RUNTIME_ENV` to that file so Compose interpolation and the web process agree. Keep the provider-only settings in `INGESTION_ENV`, default `.env.ingestion`.

**Migration.** The one-shot provisioner generates local credentials on separate volumes. Once PostgreSQL is healthy, the migration service initializes the schema, checks SQLite integrity and copies old reports, normalized rows, defaults, quotes, events and provider summaries with their existing IDs and times. It checks hashes of the restored report bodies and records source counts and digests. A failure rolls back the transaction and blocks the new services. Compare the manifest from `docker compose logs migrate` to the backup and spot-check a historical report, prior picks, links and personal saved filters. Keep the original account Vault and keys. Global DCF defaults become operator defaults. Historical raw HTTP cache and leases are left behind. A previous report can be available immediately even though new checkpoints still need to warm up.

**Rollback.** Stop Beat first. Let active jobs finish, stop the workers and dashboard, then stop the remaining stack. Leave all volumes intact. Restore the earlier checkout and image with its matching configuration and point that one writer at the preserved SQLite archive. The old application cannot see post-cutover market reports. Keep PostgreSQL for reconciliation. Never run old and new ingestion in parallel. If the old system wrote new reports, reconcile the divergent archives before restarting the new stack. Do not use `docker compose down -v`.

## Runtime and schedules

| Service | Responsibility |
|---|---|
| scheduler | Sends fixed JSON wakeups to Redis at startup and on timers. No market credentials. |
| ingestion-worker | Collects fresh inputs, writes durable checkpoints and seals complete batches. Owns licensed quote and event updates. |
| analysis-worker | Checks for new batches every 15 seconds, reuses unchanged per-security calculations within a session, rebuilds rankings and publishes atomically. |
| calculation-worker | Checks PostgreSQL for private requests every two seconds. Runs against a fixed report. |
| operations-worker | Delivers mail, checks alerts and monitors health when background processing is enabled. |
| dashboard | Reads saved research, serves the UI, saves private preferences and inserts constrained scenario requests. No broker connection. |

Set `SCHEDULED=1` for unattended ingestion and standard analysis. `BACKGROUND` defaults to the same value and controls operational, licensed quote and event timers independently. Set both to 0 for offline testing. The calculation queue remains usable. A due check every 30 seconds need not contact a provider. The default `ANALYSIS_MINUTES=60` controls ingestion opportunities during exchange hours and the post-close window. The weekly boundary is Monday 09:00 Berlin time. `QUOTE_MINUTES` has a 15-minute minimum. The initial bootstrap is eligible immediately. The development adapter checks completed closes, independent of any intraday marks.

Private data checkpoints use `DIRECTORY_SECONDS`, `ESTIMATES_SECONDS`, `PRICES_SECONDS`, `FILINGS_SECONDS` and `EXHIBITS_SECONDS` (86400 by default), plus `REFERENCE_SECONDS` (900). A new reference close invalidates earlier price checkpoints. Expiry is evaluated at the next run. Failed inputs have independent backoff. The last published picks determine which filing exhibits to enrich on the next pass. Development requires 80% matching closes, 65% parsed analyst pages and 60% filings. The licensed gateway uses its existing complete, paginated snapshot contract and 80% close check. It requires fresh complete pages each scheduled cycle. Provider-specific delta endpoints are outside this contract.

## Provider configuration

Keep development private. For EDGAR set an identifying `SEC_USER_AGENT` with a monitored contact in `.env`. For an approved licensed gateway set `MARKET_URL`, `DISPLAY_RIGHTS=1` and any enabled quote or event controls there. Mount the token from `.providers/market_token` using `MARKET_TOKEN_FILE=/run/providers/market_token` in `.env.ingestion`. Keep that directory separate from `.secrets`. Move legacy provider credentials and per-source settings out of the web environment. See [provider contracts](providers.md).

The Data Watchdog reserves requests by host in PostgreSQL. `REQUEST_LIMIT` caps the private run. `PROVIDER_DAILY_LIMIT` sets a per-host UTC day limit, with zero meaning no additional configured cap. Configure explicit limits to match authorized quotas. `PROVIDER_LIMITS` accepts per-host daily limits, minimum spacing in seconds and estimated unit cost. Rates below the private adapters' own minimum spacing cannot accelerate them. Example ingestion settings for an operator who has verified the relevant limits follow.

```dotenv
PROVIDER_LIMITS='{"finviz.com":{"daily_limit":600,"spacing":1.15,"cost":0}}'
PROVIDER_ROUTES='{"screen":["MARKET"],"quotes":["MARKET"],"events":["MARKET"]}'
```

An approved alternative gateway requires `FALLBACK_URL`, `FALLBACK_TOKEN_FILE`, `FALLBACK_APPROVED=1` and a route like `["MARKET","FALLBACK"]`. Configure only compatible feeds with approved display and storage rights. Screen fallback retries the whole snapshot and never splices pages from two sources. Private development uses fixed hosts for directory, prices, estimates and filings. No production fallback to private adapters is allowed. Establish provider-specific storage and backup retention before deployment. Review `EVENT_RETENTION_DAYS` and ensure historical storage is licensed for the full archive period.

## Diagnostics and recovery

```sh
docker compose ps -a
docker compose logs --tail 100 scheduler ingestion-worker analysis-worker calculation-worker
curl -fsS http://127.0.0.1:8002/api/v1/health
curl -fsS http://127.0.0.1:8002/api/status | python3 -m json.tool
```

A successful status request confirms the API responded. Inspect `jobs.ingestion` and `jobs.analysis` separately. Source tasks, available securities and modeled securities have different denominators. Up to 500 unrated rows are available at report ID 0 during bootstrap. The last successful report remains visible during a failed refresh. Admin shows recent runs, queue attempts, heartbeat, coverage, provider quotas and retry deadlines. Correlate a run with worker logs using its run ID. Investigate stale reports, fifteen minutes without progress, quota exhaustion and expired leases. Retain external monitoring for a complete outage.

For Finviz [#41](https://github.com/haberrj/SecurityTrading/issues/41), the direct path is `/quote?t=AAPL`. A 301 is a source failure. Keep redirects blocked. Check the logged provider, symbol, status, quota and parser fixture. Allow a 429 hold to expire. Never lower coverage floors to publish incomplete results.

Celery acknowledges after processing. Short-lived wakeups can expire safely. A job must also own its PostgreSQL lease, renewed every 30 seconds for 120 seconds. A new claimant fences out an old worker. Repeated errors use exponential delay with jitter and quarantine after eight failures. Restore PostgreSQL or Redis and check that Beat and workers recover. Redis carries disposable wakeups. Durable job and calculation state lives in PostgreSQL. After correcting a delayed or quarantined job, a trusted operator can record a retry for the next eligible tick.

```sh
docker compose exec ingestion-worker python -m research.manage retry-job --job ingestion
docker compose exec analysis-worker python -m research.manage retry-job --job analysis
```

The retired refresh API cannot dispatch work. A personal DCF request reuses the saved baseline for matching assumptions. Other full-report calculations have a one-hour cache, at most three active combinations per account and 128 live entries overall. Cancellation detaches a private handle. Other clients can finish using the same numeric result. A crashed calculation can be reclaimed after five minutes, with a three-attempt ceiling.

## Managed deployments

Use isolated PostgreSQL databases for market and account records. Require `sslmode=verify-full` and trusted roots. Provision the five login roles `st_dashboard`, `st_ingestion`, `st_analysis`, `st_calculation` and `st_operations` with no ownership or role creation. Run the following in a protected operator environment with `RESEARCH_DATABASE_URL_FILE` pointing to the market owner and the correct `APP_ENV`. Omit `--path` for an empty install.

```sh
python -m research.manage migrate-market --grant-runtime --path /secure/research.sqlite3 --dry-run
python -m research.manage migrate-market --grant-runtime --path /secure/research.sqlite3
```

The dry run verifies source integrity, metadata and assumptions, reports counts and hashes and rolls back. The real copy verifies stored report content. A repeated explicit import refuses a changed manifest. Migrate accounts independently as described in [operations](operations.md). Supply role-specific `dsn` files in `ROLE_DIR/{dashboard,ingestion,analysis,calculation,operations}` and broker `url` files in those worker directories and `ROLE_DIR/scheduler`. Use a private `rediss://` URL with `ssl_cert_reqs=required`, trusted CA, restricted ACLs and no public broker port. Configure `PROVIDER_SECRETS_DIR`, `INGESTION_ENV`, `SECRETS_DIR` and `RUNTIME_ENV` independently. Grant UID 1000 read access to required mounts. Restrict deployed egress at the host or infrastructure layer. The managed Compose override uses externally provisioned services.

Use the [release checks](release.md) and [backup and recovery procedure](operations.md). Rehearse a populated upgrade, service interruptions, encrypted restore and rollback on isolated staging before cutover. Public release still requires data rights, independent review and penetration testing.

## Reproducible verification

Run the offline unit, browser and load checks in the README. Run `sh tests/ci_pipeline.sh` with Docker for disposable PostgreSQL and Redis. Run `sh tests/compose_smoke.sh` with an unused port 8000 for an isolated legacy upgrade and database, broker and dashboard restart test. It uses a random project and removes only its disposable volumes on exit. Alternatively set `TEST_DATABASE_URL` to a disposable cluster with database and role creation privileges, `TEST_BROKER_URL` to an isolated Redis database and `TEST_ROLE_PASSWORD` to the same generated secret for both invocations. Run `python -m unittest -v tests.test_pipeline` and `python -m tests.benchmark`. Never point tests at a deployed cluster.

A local run on Linux x86-64, AMD EPYC 9V74, Python 3.12, PostgreSQL 19 and Redis 6.2 used four concurrent in-process API clients with one warmup and 20 measured reads per endpoint. No HTTP errors occurred. The worker Compose memory cap defaults to 1 GiB per service. This run used native processes without that cap.

| Fixture | Request | p50 ms | p95 ms | p99 ms |
|---|---|---:|---:|---:|
| 503 | Report | 45 | 95 | 99 |
| 503 | Filtered page | 81 | 201 | 238 |
| 503 | Single DCF | 64 | 91 | 110 |
| 2,000 | Report | 44 | 62 | 63 |
| 2,000 | Filtered page | 87 | 177 | 205 |
| 2,000 | Single DCF | 136 | 251 | 348 |

For 503 and 2,000 rows, input storage plus initial analysis took 2.60 and 6.73 seconds. Replaying unchanged inputs took 1.12 and 3.20 seconds. An eight-year full calculation took 0.43 and 1.63 seconds excluding broker delay. Reuse took under 4 ms. Database sizes were about 12 and 21 MB, with compressed scenario payloads of 31 and 111 kB. A separate 503-security ingestion test made 1,508 fixture calls on first load and zero on an immediate repeat. No external financial provider was contacted. These timings exclude live downloads, real network latency and browser rendering. Keep [#54](https://github.com/haberrj/SecurityTrading/issues/54) open for deployment and outage measurements.
