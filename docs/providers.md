# Data and optional services

## Two ingestion paths

Private development uses the original S&P feed and completed daily prices. Scheduled runs cache estimates for three hours and SEC facts and membership for six. The company note shows retrieval dates when cached. A manual screen bypasses that cache. Set `REQUEST_LIMIT` for the per-refresh upstream budget. The main scheduler wakes every 30 seconds, persists a job lease before fetching, refreshes the lease during ingestion, and retries failed jobs with exponential backoff from one minute to an hour. A restart waits out any unexpired lease. The default analysis interval is 60 minutes during US sessions plus a post-close window, with a Monday 09:00 Berlin research cycle. Set `ANALYSIS_MINUTES` to change this, minimum 15. The exchange calendar handles holidays and shortened sessions. Automatic and manual published screens use the same archive, and scenario previews remain transient.

### Private US screens

The default `UNIVERSES=sp500` uses up to 2,200 requests per refresh. With `UNIVERSES=sp500,nasdaq` or `UNIVERSES=nasdaq` the default limit is 15,000 requests. Override the limit with `REQUEST_LIMIT` to match provider permissions. The paced initial download can exceed an hour. A running screen holds a lease, so the next refresh waits for it to finish. Use a licensed batched feed for predictable intraday coverage.

The development adapter checks the Nasdaq Trader directory for common stock, common shares, ordinary shares and capital stock. It excludes test listings, ETFs, NextShares and descriptions indicating other instruments such as depositary receipts, rights, warrants, preferred shares or units. A missing directory trailer or conflicting issuer mapping stops publication. The SEC exchange file supplies Nasdaq CIKs. Overlapping S&P listings retain both memberships and the S&P classification. Other listings use available quote-page sector and industry categories. Unmapped issuers remain in Review. Unclassified industries without a sector receive no equity DCF.

The private adapter uses an issuer and class where unambiguous for Nasdaq-only listings, otherwise the issuer and ticker. The S&P identifier remains compatible with existing reports. This heuristic can miss renames and reclassifications. Use a stable security master for research across corporate actions. The directory reflects current membership. Historical tests use only the constituents present in each archived snapshot.

### Licensed gateway

For an authorized feed, supply a normalized HTTPS gateway using `MARKET_URL`, `MARKET_TOKEN_FILE` and `DISPLAY_RIGHTS=1`. A subscription alone does not confirm display or redistribution rights. A commercial provider and exchange coverage have not been selected. Map the selected vendor's response to the following contract. Do not send customer watchlists to the gateway. Configure `UNIVERSES` as a comma-separated selection of `sp500,nasdaq,canada,europe,etf`. Use an exchange-level listing feed for Nasdaq common shares.

| GET resource | Required contract |
|---|---|
| `/screen` | Query `asof`, `universes` and opaque `cursor`. Response includes common completed session, total before deduplication, items, optional next cursor and benchmark. Paginate under `MARKET_MAX_PAGES`. |
| `/quotes` | Query universes. Return an items array with symbol, security_id, price, prior close, currency, asof with offset, session label and delay_minutes. A conflicting security ID or currency suppresses valuation comparisons. Include major licensed indices and a benchmark. |
| `/events` | Query `since` as Unix seconds. Return an items array with stable id, symbol, kind, title, source URL and published timestamp with offset. Corrections reuse the ID. |

Each screen item includes `security_id` stable through ticker changes, unique exchange-qualified symbol, currency, exchange, universes array, name, sector, industry, instrument, listing status, asof, price, close_date, history of [date, close] pairs and the normalized inputs in `tests/test_models.py`. Size and statement fields use listing-currency units. Percentages use fractions. Include the CIK for US issuers and primary filing URLs with fiscal and filing dates. Never supply future statements. Preserve share classes as distinct IDs. Delisted instruments remain in old snapshots. New issues with insufficient history remain in Review. Instruments other than equity or ETF are excluded. For funds supply NAV, expense_ratio and tracking_difference. The fund note shows price relative to NAV, fees and tracking difference. No earnings multiple or equity DCF is assigned. Portfolio exposures are separated by currency. Performance cohorts cover USD listings and require matching benchmark sessions. Each snapshot preserves dated inputs and assumptions.

The quote job runs separately, at least 15 minutes apart during the US session. Configure `QUOTE_MINUTES`. Zero-delay records require `REALTIME_RIGHTS=1`. Show the provider session, delay and observation time. After the reported delay plus twenty minutes, label the quote stale. With no feed, the ticker explicitly uses archive closes. Quote comparisons use a stored valuation and never overwrite its signal. The gateway must enforce licensed request costs, exchange-specific calendars for non-US feeds and agreement-specific entitlement limits. No streaming rights are assumed.

Event kinds include news, release, filing, insider, earnings, dividend, split, merger and delisting. Include a date for calendar or action records. Supported action fields include amount per share, split ratio, settlement per share and successor. Insider records can include transaction, quantity and price. Supply raw closes and `price_basis=raw` to adjust displayed history for reported splits. The ledger applies reported distributions, splits and cash delistings. Unresolved actions and missing prices suppress affected returns. Benchmark price returns exclude dividends. No forecasts of dividend dates are invented.

## Evidence collection

Set `ENABLE_EVENTS=1` to poll independently of valuation and AI. Set `SEC_EVENTS=1` with an identifying SEC agent to rotate through issuer submissions and tag Forms 3, 4 and 5, including amendments. The ownership job reads up to five new Form 4 XML documents per cycle and extracts matching non-derivative transaction dates, codes, shares and disclosed prices. Set OWNERSHIP_BATCH to tune the cap. Derivative details and forward calendar dates require an authorized events feed. `RSS_FEEDS` accepts a JSON map of approved source names to objects with `url`, `symbol`, `kind` and optional per-request `cost`. Use only HTTPS feeds licensed for this purpose. Configure `EVENT_CALL_USD`, `EVENT_SECONDS`, `SEC_BATCH` and `EVENT_RETENTION_DAYS` according to the provider agreement.

A changed record creates a new dated revision and a compact summary. Duplicates are ignored. Research evidence is selected by both publication and retrieval cutoff. Licensed excerpts are withheld from the public event API. Configure retention including backup lifetimes and archive rights before importing. New events can trigger opted-in alerts. Feed failures are isolated and shown to admins.

## Model research and evaluation

Leave `ENABLE_AI` unset to disable model calls. The provider interface accepts an OpenAI-compatible chat-completion request at a configurable full URL. Set the following separately for each task using the prefixes `AI_RESEARCH`, `AI_CHAT` and `AI_PREDICTION`.

| Suffix | Meaning |
|---|---|
| `_URL`, `_MODEL`, `_TOKEN_FILE` | HTTPS endpoint, model name and mounted credential |
| `_DAILY_CALLS` | Hard global request budget for the task, default zero |
| `_TIMEOUT` | Network timeout in seconds |
| `_USD_PER_MILLION` | Estimated blended token cost for reporting |

`AI_USER_DAILY` sets an additional per-account request cap. `AI_PREMIUM=1` requires an active verified subscription. `ENABLE_PREDICTION` independently restricts experimental output to the latest published screen. Chat is read-only and grounded in one company at a time. Review every claim against the cited evidence. Validation of evidence identifiers cannot establish factual accuracy. Generated output is separately labeled and never changes DCF, rankings or trades.

For evaluation run `python -m research.manage evaluate --path held-out.json --cutoff 2026-01-01` with an authorized dataset. Each record must include ISO dates `trained_through`, `asof`, `issued`, `entry`, `exit`, baseline scores `legacy` and `combined`, model probability `prediction`, and a realized fractional `return`. Use midnight UTC dates or timestamps with explicit offsets. The evaluator requires a forecast before entry and an exit exactly 30 days after entry. Keep delisted listings and set unavailable returns to `null`. The evaluator counts these missing outcomes separately, then reports five calibration buckets, Brier scores and incremental net return at ten basis points per side for complete cases. Investigate missing outcomes before interpreting the result. Predictions use a fixed prompt and the latest published baseline. Require held-out results before approving any rollout.

## Billing

The optional adapter uses [Stripe Checkout](https://docs.stripe.com/payments/checkout/build-subscriptions) and the customer portal. Set `ENABLE_BILLING=1`, `BILLING_APPROVED=1`, `STRIPE_KEY_FILE`, `STRIPE_WEBHOOK_FILE`, `STRIPE_PRICE` and `PUBLIC_ORIGIN` only after configuration review. Keep `STRIPE_LIVE` off for tests. Configure the hosted portal for invoices and cancellation. Accept signed subscription events and invoice success or failure events at `/api/v1/billing/webhook`. Validate test mode before live mode. Use hosted promotion codes and opaque referral attribution. The app does not assign a referral payout. Disable new checkout during a billing incident while keeping verified lifecycle events operational.

`ENABLE_ADS`, `ADS_APPROVED` and `SPONSOR_LABEL` configure an optional labeled text placement. Only consenting signed-in free users are eligible. Premium users see no placement. No third-party ad code is loaded.
