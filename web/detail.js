import {
  icon,
  esc,
  num,
  money as usd,
  pct,
  compact,
  date,
  tone,
  badge,
  metric,
  star,
  spark,
  assumptionPct,
  assumptionSummary,
} from './ui.js';

function amount(row) {
  return (value) =>
    value == null
      ? '—'
      : (row.currency || 'USD') === 'USD'
        ? usd(value)
        : new Intl.NumberFormat('en-US', { style: 'currency', currency: row.currency }).format(value);
}
function link(url, label) {
  return /^https?:\/\//i.test(url || '')
    ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ${icon('out')}</a>`
    : '';
}
function group(heading, html) {
  return `<details><summary>${heading}</summary><div class="detail-body">${html}</div></details>`;
}
function matrix(labels, rows) {
  return `<div class="scroll"><table><thead><tr>${labels.map((l) => `<th>${l}</th>`).join('')}</tr></thead>
    <tbody>${rows.map((row) => `<tr>${row.map((v) => `<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function legacy(r) {
  const money = amount(r);
  const x = r.legacy;
  return group(
    'Original earnings calculation',
    `<div class="metrics">
    ${metric('TTM EPS', money(r.eps))}${metric('Close ÷ EPS', num(r.pe))}${metric('Analyst growth', pct(r.growth))}
    ${metric('Filed EPS¹', money(r.filing_eps))}${metric('Quoted P/E', num(r.quoted_pe))}${metric('Screen date', date(r.retrieved))}
    </div><p>¹ Diluted EPS estimated from reported fiscal periods. Share-count changes and rounding can create small differences.</p>
    ${
      x
        ? matrix(
            ['Step', 'Substitution', 'Result'],
            [
              ['Exit P/E', `min(${num(r.pe, 4)}, 2 × ${num(r.growth * 100)})`, num(x.multiple, 4)],
              ['Year 4 EPS', `${money(r.eps)} × ${num(1 + r.growth, 4)}⁴`, money(x.projected)],
              ['Exit price', `${num(x.projected, 4)} × ${num(x.multiple, 4)}`, money(x.terminal)],
              ['Present value', `${money(x.terminal)} ÷ 1.10⁴`, money(x.present)],
              ['Entry limit', `${money(x.present)} × 0.95`, money(x.threshold)],
            ],
          ) +
          `<p>Mechanical signal <b>${x.signal}</b> compared with the ${money(r.price)} close. A five-year setting in the original code produces four compounding periods.</p>`
        : '<p>The original model requires positive EPS, a positive P/E and a positive five-year analyst growth estimate.</p>'
    }`,
  );
}

function cashFlows(r) {
  const money = amount(r);
  const x = r.dcf,
    years = r.financials || [];
  const fundamentals = group(
    'Cash flow and capital allocation',
    `
    <p>Annual filings in millions of ${esc(r.currency || 'USD')}. Diluted share counts are also in millions.</p>
    ${
      years.length
        ? matrix(
            ['FY end', 'Operating', 'Capex', 'Cash left', 'Shares'],
            years.map((y) => [
              esc(y.end),
              ...[y.operating, y.capex, y.fcf, y.shares].map((v) => num(v == null ? null : v / 1e6, 1)),
            ]),
          )
        : '<p>No matching fiscal years.</p>'
    }
    <p>Trailing figures through ${date(r.financial_date)} use the last fiscal year plus current year to date less the matching prior period.</p>
    <div class="metrics">${[
      ['Operating cash', compact(r.ttm_operating)],
      ['Capex', compact(r.ttm_capex)],
      ['Cash after capex', compact(r.ttm_fcf)],
      ['Net income', compact(r.ttm_income)],
      ['Cash / income', pct(r.conversion)],
      ['Repurchases', compact(r.ttm_buybacks)],
      ['Diluted shares', num(r.shares, 0)],
      ['Debt / equity', num(r.debt_equity)],
      ['Net margin', pct(r.margin)],
      ['Long-term debt', compact(r.long_debt)],
      ['Book equity', compact(r.book_equity)],
      ['Debt / cash flow', num(r.long_debt_to_cash)],
      ['ROIC', pct(r.roic)],
      ['Sales growth', pct(r.revenue_growth)],
      ['EPS change', pct(r.eps_change)],
      ['Dividend / share', money(r.dividend)],
      ['EPS payout', pct(r.payout)],
      ['Cash payout', pct(r.cash_payout)],
      ['Market cap', compact(r.cap)],
      ['1Y close high', money(r.high)],
      ['Off high', pct(r.drawdown)],
    ]
      .map((a) => metric(...a))
      .join('')}</div>`,
  );
  if (!x) return fundamentals;
  const cases = ['bear', 'base', 'bull'];
  const cash = group(
    `${r.assumptions.years}-year discounted cash flow`,
    `
    <p>Normalized equity cash flow assumes zero net new borrowing. Median annual cash after capex of ${money(x.normalized)} divided by ${num(r.shares, 0)} diluted shares gives <b>${money(x.cash)} per share</b>. No second debt adjustment.</p>
    <p>Two-year cash flow per share growth was ${pct(x.trend)} and trailing revenue growth was ${pct(r.revenue_growth)}. Each available input is limited to −10% through 12%. The average is capped at −5% through 10%, giving ${pct(x.base.growth)} annual base growth.</p>
    ${matrix(
      ['Year', 'Bear CF', 'Base CF', 'Bull CF', 'Factor', 'Base PV'],
      x.base.years.map((y, i) => [
        y.year,
        ...cases.map((c) => money(x[c].years[i].cash)),
        num(y.factor, 5),
        money(y.pv),
      ]),
    )}
    <p>At a required return of ${assumptionPct(x.base.rate)}, each factor equals 1 ÷ (1 + return)ⁿ. Terminal value equals year ${r.assumptions.years} flow × (1 + perpetual growth) ÷ (return − perpetual growth).</p>
    ${matrix(
      ['Scenario', 'Growth', 'Perpetual', 'Terminal', 'PV terminal', 'Fair value'],
      cases.map((c) => [
        c,
        pct(x[c].growth),
        pct(x[c].terminal_growth),
        money(x[c].terminal),
        money(x[c].terminal_pv),
        money(x[c].fair),
      ]),
    )}
    <p>Base value equals ${money(x.base.fair - x.base.terminal_pv)} in discounted flows plus ${money(x.base.terminal_pv)} in discounted terminal value. With a ${assumptionPct(r.assumptions.margin_of_safety)} cushion the DCF limit is <b>${money(x.base.threshold)}</b>.</p>
    <h3>Sensitivity to return and growth</h3>
    <div id="sensitivity" class="dcf-fields">
      ${[
        ['Growth', x.base.growth, -50, 50],
        ['Return', x.base.rate, 0.01, 100],
        ['Perpetual', x.base.terminal_growth, -10, 10],
      ]
        .map(
          ([label, v, min, max]) =>
            `<label>${label}<span><input type="number" step="any" min="${min}" max="${max}" required value="${v * 100}">%</span></label>`,
        )
        .join('')}
    </div>
    <div id="sensitivity-results" aria-live="polite"></div>
    <p>Each cell estimates value per share. Small changes near the perpetual growth rate can produce extreme estimates. These scenarios leave the screen unchanged.</p>`,
  );
  return cash + fundamentals;
}

export function sensitivity(row) {
  const money = amount(row);
  const form = document.querySelector('#sensitivity');
  if (!form) return;
  const fields = [...form.querySelectorAll('input')],
    out = document.querySelector('#sensitivity-results');
  form.oninput = () => {
    const [growth, rate, terminal] = fields.map((el) => el.valueAsNumber / 100);
    if (fields.some((el) => !el.validity.valid) || rate <= terminal) {
      out.textContent = 'Check the ranges. The required return must exceed perpetual growth.';
      return;
    }
    const rates = [
      rate - 0.01 > terminal + 1e-10 && rate > 0.01 ? rate - 0.01 : (Math.max(0, terminal) + rate) / 2,
      rate,
      rate + 0.01,
    ];
    const growths = [growth - 0.02, growth, growth + 0.02];
    const values = rates.map((discount) =>
      growths.map((g) => {
        let flow = row.dcf.cash,
          pv = 0;
        for (let year = 1; year <= row.assumptions.years; year++) {
          flow *= (1 + g) / (1 + discount);
          pv += flow;
        }
        return pv + (flow * (1 + terminal)) / (discount - terminal);
      }),
    );
    out.innerHTML =
      matrix(
        ['Return ↓ / growth →', ...growths.map(assumptionPct)],
        values.map((v, i) => [assumptionPct(rates[i]), ...v.map(money)]),
      ) +
      `<p>Central estimate <b>${money(values[1][1])}</b> · DCF limit ${money(values[1][1] * (1 - row.assumptions.margin_of_safety))}</p>`;
  };
  form.oninput();
}

function sources(r) {
  const ticker = r.symbol.replaceAll('.', '-');
  const provider = r.market_source === 'gateway';
  return `<section class="sources"><h3>Sources and dates</h3>
    ${Object.entries(r.source_times || {})
      .filter(([, v]) => v)
      .map(([k, v]) => `<p>${esc(k)} fetched ${new Date(v * 1000).toLocaleString()}</p>`)
      .join('')}
    <p>Screen started ${date(r.retrieved)} at ${esc(r.retrieved.slice(11, 16))} Berlin time. Estimates may update without a published timestamp.</p>
    ${
      provider
        ? `<p>Market feed · ${esc(r.exchange)} · ${esc(r.asof)}</p>`
        : link(
            `https://finance.yahoo.com/quote/${ticker}/history/`,
            'Yahoo Finance · ' + date(r.close_date) + ' close',
          ) +
          link('https://finviz.com/quote.ashx?t=' + ticker, 'Finviz · TTM figures and five-year EPS estimate')
    }
    ${!provider && r.universes?.includes('nasdaq') ? link('https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt', 'Nasdaq listing directory') : ''}
    ${r.results_filing ? link(r.results_filing.url, 'SEC · earnings release and exhibits · ' + date(r.results_filing.filed)) : ''}
    ${/^\d{1,10}$/.test(r.cik) ? link('https://www.sec.gov/edgar/browse/?CIK=' + r.cik, 'SEC · all issuer filings') : ''}
    ${(r.filings || []).map((f) => link(f.url, `${f.form} · ended ${f.period} · filed ${f.filed}`)).join('')}
    ${link(r.website, 'Company website')}
    ${r.news?.length ? '<h3>Recent coverage</h3>' + r.news.map((n) => link(n.url, `${date(n.date, false)} · ${n.title}`)).join('') : ''}
  </section>`;
}

export function researchNote(r, saved) {
  const money = amount(r);
  const x = r.dcf,
    n = r.note,
    prev = r.previous;
  if (r.fund)
    return `<h2>${esc(r.symbol)} · ETF</h2><p>${esc(r.name)} · ${esc(r.currency)} · ${date(r.close_date)}</p><div class="metrics">${metric('Price', money(r.price))}${metric('NAV', money(r.fund.nav))}${metric('Premium', pct(r.fund.premium))}${metric('Expense ratio', pct(r.fund.expense_ratio))}${metric('Tracking difference', pct(r.fund.tracking_difference))}${metric('Yield', pct(r.yield_rate))}</div><p>Compare NAV premium, fund costs and tracking difference with the underlying index. Equity DCF is disabled for funds.</p>${sources(r)}`;
  const dates = r.history || [];
  return `<div class="stock-head"><h2>${esc(r.symbol)} ${badge(r.action)}</h2>${star(r.symbol, saved)}</div>
    <p class="stock-name">${esc(r.name)} · ${esc(r.industry)}</p>
    <div class="price">${money(r.price)} <small class="${tone(r.week_change)}">${pct(r.week_change, true)} 1W</small></div>
    ${
      dates.length
        ? spark(
            dates.map((v) => v[1]),
            'large',
          ) + `<div class="axis"><span>${date(dates[0][0])}</span><span>${date(r.close_date)}</span></div>`
        : ''
    }
    <div class="metrics levels">${metric('Entry limit', money(r.entry))}${metric('Legacy limit', money(r.legacy?.threshold))}${metric('DCF limit', money(x?.base.threshold))}
      ${metric('Bear', money(x?.bear.fair))}${metric('Base', money(x?.base.fair))}${metric('Bull', money(x?.bull.fair))}
      ${metric('Safety margin', pct(r.mos))}${metric('Upside', pct(r.upside, true))}${metric(`${r.assumptions.years}Y annualized¹`, pct(r.annualized, true))}
    </div><p class="fine"><b>DCF · ${assumptionSummary(r.assumptions)}</b><br>¹ Annualized price return if the share reaches the base value over the forecast period. Dividends excluded. Trailing yield ${pct(r.yield_rate)}.</p>
    ${r.cautions.length ? '<p class="warning">' + r.cautions.map(esc).join(' ') + '</p>' : ''}
    <h3>${r.issues.length ? 'Data review' : 'Investment hypothesis'}</h3>
    <p>${esc(n.hypothesis)}</p><p>${esc(n.evidence)}</p>
    ${n.agreement ? `<p class="agreement">${esc(n.agreement)}</p>` : ''}
    <h3>What to watch</h3><p>${esc(n.test)}</p>
    <h3>Entry and reassessment</h3><p>${esc(n.plan)}</p>
    ${prev ? group('Previous week · ' + date(prev.session), `<p>${esc(prev.symbol || r.symbol)} · ${esc(prev.action)} · ${amount(prev)(prev.price)} close · ${amount(prev)(prev.entry)} entry limit · ${amount(prev)(prev.fair)} fair value</p><p>${esc(prev.hypothesis)}</p>`) : ''}
    ${legacy(r)}${cashFlows(r)}${sources(r)}`;
}

export const methodology = (s) => `
  <h2>How to read this screen</h2>
  <p>The default private screen uses the <a href="https://github.com/datasets/s-and-p-500-companies" target="_blank" rel="noopener">S&amp;P 500 constituent list</a>. Share classes are separate. It uses completed USD closes from Yahoo Finance, Finviz estimates and operating results from SEC filings. A configured market provider can supply other exchanges and currencies. Each archived analysis retains its original inputs.</p>
  <h3>Two independent entry tests</h3>
  <p><b>Original earnings screen.</b> Use the lower of trailing P/E and twice the five-year analyst EPS growth in percentage points. Multiply this by diluted trailing EPS grown for four years. Discount four years at 10% and retain 95%. A lower market price signals Buy, a higher one Sell, equality Hold.</p>
  <p><b>Cash-flow check.</b> The ${s.years}-year forecast uses normalized cash available to equity per diluted share, assuming flat net borrowing. Discount at ${assumptionPct(s.required_return)}, assume 2% perpetual growth for a mature business, and require a ${assumptionPct(s.margin_of_safety)} margin of safety. Bear and bull cases shift operating growth by four points and terminal growth to 1% and 2.5%.</p>
  <p><b>Below DCF limit</b> shows stocks whose closing price on the report date is below base value × (1 − required margin). Some matches may fail the earnings or data checks. The signals still reflect those checks. Previous-week comparisons use the same DCF settings for both weeks.</p>
  <p>The lower entry limit applies to this snapshot. P/E changes with price. Recalculate both limits before acting. Safety margin equals 1 − price ÷ base value. Upside equals base value ÷ price − 1. Rounding is for display only.</p>
  <h3>Combined signals</h3>
  ${[
    ['Buy', 'Below both limits with no data or quality flags.'],
    ['Sell', 'Above the bull valuation with a legacy Sell. Review existing holdings.'],
    ["Don't buy", 'Above base value without meeting both Sell conditions.'],
    ['Watch', 'At least 15% below base value but missing an entry or quality test.'],
    ['Hold', 'At or below base value with less than 15% cushion.'],
    [
      'Review',
      'Missing, stale, inconsistent or unsuitable inputs. Financials and real estate require separate valuation methods.',
    ],
  ]
    .map(([label, txt]) => `<p>${badge(label)} ${txt}</p>`)
    .join('')}
  <p>Cash volatility, weak conversion, high debt or aggressive growth can block Buy status. If book equity is non-positive or debt to equity is missing, long-term debt must be verifiable at no more than three times trailing cash after capital spending. Review the reasons on each company. The ranked list gives 60% weight to base margin and 40% to bear margin. It includes up to five buys, one share class per issuer and at most two companies per sector. Watch candidates appear separately when no buys qualify.</p>
  <h3>Special screens</h3>
  <p><b>Sleepers</b> are quality-checked Buy or Watch names at least 15% below their one-year closing high, converting at least 80% of net income to cash after capex.</p>
  <p><b>Dividends</b> ranks trailing yields of at least 2% with earnings and cash payout ratios no higher than 75%. Sell, Review and flagged companies are excluded. Check the underlying price signal before considering entry.</p>
  <p>Research notes use financial inputs and sector-specific questions. Confirm estimates, company guidance, one-offs and competitive advantages with the linked sources. No holdings or position sizes are assumed.</p>`;
