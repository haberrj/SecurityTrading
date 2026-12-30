# SecurityTrading · Securities Analysis

**Securities Analysis** runs the original earnings model alongside a configurable cash-flow model, archives each screen and ranks up to five qualifying companies. The weekly comparison is separate from the forecast horizon and refresh schedule. No brokerage connection is needed. Verify the investment case with the linked filings and earnings releases.

## Start the website

From the repository root, run the following on the research branch.

```sh
git switch refactor/weekly-equity-research
docker compose up -d --build
```

Open [localhost:8000](http://localhost:8000). The first screen starts in the background. Results arrive progressively. The first complete run takes at least ten minutes at the default request spacing and can take considerably longer. If a data provider is temporarily unavailable the dashboard explains what happened. Check logs with `docker compose logs -f dashboard`.

The same application can run directly with Python 3.12.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn research.app:create_app --factory --host 127.0.0.1 --port 8000
```

- Run one application process. Background workers refresh analysis approximately hourly during US trading sessions and start a weekly cycle on Monday at **09:00 Europe/Berlin**. The private development feed uses completed closes. The ticker labels those quotes as archived. Intraday updates require a configured data feed.
- The default universe is the S&P 500. For private development, set `UNIVERSES=sp500,nasdaq` in `.env` to include Nasdaq-listed common shares or `UNIVERSES=nasdaq` for Nasdaq alone. Recreate the dashboard after changes. Allow over an hour for a cold combined run with the paced development adapters. Check [provider coverage and usage limits](docs/providers.md) before enabling it.
- **Run screen** triggers a fresh snapshot. Concurrent requests are rejected. The last completed screen stays visible during refresh. Choose an earlier run by date and time. Comparisons use the last published run before the current Monday cycle, even after manual reruns.
- The Compose volume `reports` persists the archive across rebuilds. The local default is `data/research.sqlite3`. Keep this database, downloaded data and any contact details out of Git.
- Compose publishes on loopback. For a private VPS use an SSH tunnel such as `ssh -L 8000:127.0.0.1:8000 user@your-host`. Keep development private. Published research is visible without login. Personal tools require a verified account and shared refresh controls require admin access outside development.
- Set `SEC_USER_AGENT` in a private `.env` for Compose or export it to your shell for Python. Identify your deployment to EDGAR with a project name and monitored contact email. The fallback identifies the project by its repository URL. Set `SCHEDULED=0` to disable automatic startup and Monday refresh. Set `RESEARCH_DB` in the Python process to move the archive.

## Accounts and operations

Select **Sign in → Create account** and verify your email. Without SMTP, retrieve the development code from the private console using `docker compose exec dashboard python -m research.manage code`. Enter the registered address when prompted. Promote a verified account using `docker compose exec dashboard python -m research.manage admin`. Administrators can manage suspended accounts, review service health, respond to private support tickets, publish announcements and control staged rollouts.

- [Operations](docs/operations.md) covers PostgreSQL, encryption, key rotation, environment isolation, alerts, deployment, rollback, backups and recovery.
- [Providers](docs/providers.md) covers data rights, the market gateway, event feeds, optional AI analysis and hosted subscriptions. These commercial integrations default to off.
- [Release readiness](docs/release.md) and [security](SECURITY.md) describe review requirements before public use. No public release has been approved.
- [Design notes](docs/design.md) describe component reuse, API compatibility, mobile accessibility and offline tradeoffs.

## Use the report

Choose a signal or a segment of the distribution chart. Search by ticker, company or industry, filter by sector or universe, and sort any numeric column. A star saves a ticker in this browser or in your signed-in watchlist. The CSV button exports all filtered rows, across pages. Rates in the CSV and JSON are decimal fractions. Prices and cash flows use the listing currency, USD for the private development feeds.

Open a company for its hypothesis, what could disprove it, conditional entry and reassessment levels, prior thesis, filing links, historical cash flows, projected cash flows and sensitivity grid. The hypotheses compare growth implied by the market price with cash generation supported by recent results. The sector questions identify what to investigate. They cannot establish a lasting competitive advantage or verify management guidance.

### DCF settings

Set a forecast of 1–30 whole years, an annual required return from 2.51% to 100% and a margin of safety from 0% to 99.99%. Rates accept two decimal places. Standard settings are 5 years, 10.5% and 25%. The return must exceed the bull case's perpetual growth. The original earnings model stays fixed.

- **Recalculate** uses the selected snapshot, including its original cash flows, quality checks and historical membership. Prior comparisons use the same assumptions. **Show original** restores the archived version.
- **Fetch fresh data** creates a dated report using the entered settings. **Save for scheduled runs** explicitly changes future scheduled defaults. Existing reports retain their original settings.
- **Below DCF limit** filters for common-session closes below the chosen entry threshold, independently of earnings and quality checks. Review signals remain visible. CSV records the inputs. Change growth, required return and perpetual growth in a company's sensitivity table to explore uncertainty without affecting rankings.

### Original earnings test

`Stocks/intrinsic_value.py` preserves the original loop order and six-argument `CalculateIntrinsicValue` interface. The old CLI takes growth in percentage points. The web model takes a decimal growth rate `g`.

1. Use positive trailing EPS and compute current trailing P/E from the same completed close.
2. Cap exit P/E at `min(current PE, 2 × 100 × g)`.
3. Project EPS as `EPS × (1 + g)^4`. The original `range(1, 5)` runs four times.
4. Multiply by exit P/E, discount four times at 10% and retain 95% of the present value.
5. The mechanical signal is Buy below the threshold, Sell above it and Hold on equality.

The earnings limit moves with P/E. If growth does not exceed `1.10 / 0.95^(1/4) − 1` (about 11.42%), price alone cannot make that test pass. Recheck a new quote against freshly calculated limits.

### Cash-flow confirmation

Use the median of three consecutive annual operating cash flows after capital spending, divided by the latest diluted weighted-average shares. This approximates FCFE with zero net new borrowing. Interest is already reflected in operating cash flow. There is no additional net debt deduction. Review borrowing, unusual working capital, stock compensation and acquisitions before acting.

The base forecast averages the two-year annualized change in cash per share and trailing revenue growth. Each available input is clipped to −10% through 12%. The final annual growth rate is limited to −5% through 10%. One available driver suffices. No driver means Review. The analyst EPS forecast is kept separate.

| Assumption | Bear | Base | Bull |
|---|---:|---:|---:|
| Annual growth for years 1–N | Base − 4 points | Company forecast | Base + 4 points |
| Perpetual growth | 1% | 2% | 2.5% |
| Equity discount rate | Selected return | Selected return | Selected return |

Sum N discounted per-share cash flows and the discounted terminal value `CF_N × (1 + terminal growth) / (return − terminal growth)`. The DCF limit is `base value × (1 − required margin)`. Sensitivity varies the return by one point and operating growth by two points either side of base. The lower rate moves halfway toward perpetual growth when necessary to stay valid. Implied growth solves the same model for the observed price, bounded between −90% and 100%.

Safety margin is `1 − price / fair value`. Upside is `fair value / price − 1`. Annualized estimates assume convergence to today's base value over the selected period, excluding dividends.

### Combined signals and ranking

These combined rules are screening choices. The dashboard also shows the original mathematical signal and the two limits separately. Evaluate the rules in the order shown.

| Signal | Condition |
|---|---|
| Review | Incomplete, stale, inconsistent or unsuitable data, including financials and real estate that need a different valuation basis |
| Buy | Below both entry limits with no quality cautions |
| Sell | Above bull value and an original Sell signal. Reassess an existing position |
| Don't buy | Above base value after the Sell check |
| Watch | At least 15% below base value but an entry or quality check fails |
| Hold | Remaining cases at or below base value |

- The shortlist ranks Buys by 60% base safety margin and 40% bear safety margin. Take one per sector before allowing a second. Each issuer appears at most once. There is no minimum quota.
- **Sleepers** are Buy or Watch names at least 15% below their highest available close over the past year, without quality cautions, converting at least 80% of net income to cash after capex.
- **Dividends** ranks trailing yields of at least 2% with both earnings and trailing cash payout ratios at or below 75%. Sell, Review and flagged companies are excluded. Check the entry signal separately.
- Quality cautions include cash conversion outside 60–300%, trailing cash below 65% of normalized cash, non-positive annual cash or a greater than threefold range, analyst growth above 35% and debt/equity above 2.5×. Missing debt/equity or non-positive book equity requires verified long-term debt of at most three times trailing cash after capex. That fallback may omit short-term obligations.

## Data and reliability

| Source | Use |
|---|---|
| [Constituents](https://github.com/datasets/s-and-p-500-companies) | Current S&P membership, sectors, share classes and issuer CIKs |
| [Nasdaq directory](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) and [SEC exchange mappings](https://www.sec.gov/files/company_tickers_exchange.json) | Optional common-share listings and issuer identities |
| [Yahoo Finance](https://finance.yahoo.com/) | USD daily closes and the latest completed SPY session. Intraday bars are ignored until 15 minutes after the regular session |
| [Finviz](https://finviz.com/help/screener) | Five-year EPS growth estimate, trailing EPS, dividends, margins, leverage, operating trends and recent coverage |
| [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Company Facts, annual and interim statements, filing-based EPS check and Item 2.02 results filings for shortlisted issuers when available |

Quote pages and chart endpoints can change or be rate limited. Use data within each provider's terms. The report records collection time, with closing and financial period dates shown separately. Estimate publication times may be unknown. The screen does not guarantee same-time data across providers.

EDGAR windows match fiscal periods and exclude future filings. Trailing figures use annual plus current YTD less prior comparable YTD. Diluted EPS on this basis is approximate. Differences exceeding the larger of $0.10 or 5% of vendor EPS trigger Review. Price disagreements above 5%, P/E disagreements above 8%, accounts over 155 days old and material share-count changes also trigger Review. Suppress the cash valuation when market cap divided by price and diluted shares disagree by over 25%, units look incompatible with income and EPS, or diluted shares move over 20% from the last fiscal year. Unsupported tags and corporate actions may require manual checks.

Individual data failures stay visible. A stale benchmark or a broad feed failure prevents publication. A private snapshot requires at least 80% common-session prices, 65% quote pages and 60% parsed filings. Automatic failures retry with backoff up to an hour. One SQLite transaction publishes each completed report.

## Development

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -v
python -m tests.load
python -m playwright install chromium
npm install --no-save --ignore-scripts axe-core@4.14.1
python -m tests.browser
```

Use isolated test storage. The offline suite exercises valuations, malformed and partial feeds, a simulated 503-security universe, calendar boundaries, publication, account isolation, recovery, feature gates and the API. The frontend is served directly from `web/` without a JavaScript build step. The versioned OpenAPI document is at `/api/v1/openapi.json`. Existing report and status clients can use either `/api` or `/api/v1`. Personal tools are under `/api/v1` and writes require `X-Research: web` and the same origin. The hosted payment callback uses its own signature.

| Endpoint | Purpose |
|---|---|
| `GET /health` | Process health |
| `GET /api/status` | Progress, archive IDs, next schedule and errors |
| `GET /api/reports/{id}` | Screener and rankings. ID 0 is a transient preview |
| `GET /api/reports/{id}/{symbol}` | Full model, thesis and sources |
| `POST /api/refresh` | Start a run with the `X-Research: refresh` header and an optional settings body |
| `PUT /api/settings/dcf` | Save defaults with `X-Research: settings` |

Both completed report endpoints accept a scenario such as `?years=8&required_return=0.0975&margin_of_safety=0.1865`. Send the same fields as a JSON object for writes. Omitting all parameters reads the original. The product rename keeps existing routes, archive IDs, saved tickers and Git branch compatible.

The previous CSV scripts are preserved. See [the historical instructions](LEGACY.md), `Dockerfile.legacy` and `requirements-legacy.txt`. Those dependencies and data endpoints are historical and are not needed by the website.

Research estimates can be wrong. This app is not a financial advisor and does not place trades.
