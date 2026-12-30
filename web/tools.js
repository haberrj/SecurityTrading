import { $, esc, date, pct, num, assumptionSummary } from './ui.js';

export const state = {
  user: null,
  market: { events: [], quotes: {}, marks: {} },
  session: null,
  watch: [],
  ctx: null,
};
export const when = (ts) => new Date(typeof ts === 'number' ? ts * 1000 : ts).toLocaleString();
export const cash = (v, currency = 'USD') =>
  v == null
    ? '—'
    : new Intl.NumberFormat('en-US', { style: 'currency', currency: currency || 'USD' }).format(v);
export const table = (labels, rows) =>
  rows.length
    ? `<div class="scroll"><table><thead><tr>${labels.map((s) => `<th scope="col">${esc(s)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c ?? '—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
    : '<p>No records yet.</p>';
export const button = (view, title) =>
  `<button class="btn" type="button" data-view="${view}">${esc(title)}</button>`;
export const input = (key, title, type = 'text', value = '', opts = 'required') =>
  `<label>${esc(title)}<input name="${key}" type="${type}" value="${esc(value)}" ${opts}></label>`;
export const textarea = (key, title, required = '') =>
  `<label class="wide">${esc(title)}<textarea name="${key}" ${required}></textarea></label>`;
export const select = (key, title, items, chosen) =>
  `<label>${esc(title)}<select name="${key}">${items.map((i) => `<option ${i === chosen ? 'selected' : ''}>${esc(i)}</option>`).join('')}</select></label>`;
export const tick = (key, title, value = false) =>
  `<label class="inline"><input name="${key}" type="checkbox" ${value ? 'checked' : ''}>${esc(title)}</label>`;
export const form = (name, body, label) =>
  `<form class="stack" data-tool="${name}">${body}<button class="btn primary">${esc(label)}</button></form>`;
export const panel = (name, body) => `<section class="section"><h3>${esc(name)}</h3>${body}</section>`;
export const remove = (kind, id) => `<button class="text-btn" data-remove="${kind}/${id}">Remove</button>`;
export const item = (text, actions = '') => `<div class="record">${esc(text)}${actions}</div>`;
export async function api(path, body, method = body ? 'POST' : 'GET') {
  const r = await fetch('/api/v1/' + path, {
    method,
    headers: { 'X-Research': 'web', 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json();
  if (!r.ok)
    throw Error(
      Array.isArray(data.detail)
        ? data.detail.map((d) => d.loc.at(-1) + ' · ' + d.msg).join(' ')
        : data.detail || 'Request failed.',
    );
  return data;
}
export function advanced(r, f) {
  if (
    f.universe &&
    !(f.universe === 'etf' ? r.instrument === 'etf' : (r.universes || ['sp500']).includes(f.universe))
  )
    return false;
  if (
    f.event &&
    !state.market.events.some((e) => e.symbol === r.symbol && e.kind === f.event && !e.cancelled)
  )
    return false;
  return ['cap', 'pe', 'yield_rate', 'debt_equity', 'growth', 'margin', 'mos'].every((k) => {
    if (f[k] == null || f[k] === '') return true;
    if (r[k] == null) return false;
    if (['pe', 'debt_equity'].includes(k)) return r[k] <= Number(f[k]);
    return r[k] >= (k === 'cap' ? Number(f[k]) * 1e9 : Number(f[k]) / 100);
  });
}

export async function market() {
  state.market = await api('market');
  const { quotes } = state.market,
    report = state.ctx.report();
  let symbols = [
    ...new Set([
      '^GSPC',
      '^IXIC',
      '^DJI',
      'SPY',
      ...state.ctx.saved(),
      ...(report?.picks || []),
      'AAPL',
      'MSFT',
      ...Object.keys(quotes),
    ]),
  ];
  const contents = symbols
    .map((s) => {
      const q = quotes[s],
        r = report?.rows.find((x) => x.symbol === s);
      if (q)
        return `<span><b>${esc(s)} · ${cash(q.price, q.currency)} ${pct(q.change, true)}</b>${esc(q.currency)} · ${esc(q.status)} · ${esc(q.session)} · ${when(q.asof)}</span>`;
      if (!r?.price) return '';
      const prev = r.trend.at(-2);
      return `<span><b>${esc(s)} · ${cash(r.price, r.currency)} ${prev ? pct(r.price / prev - 1, true) : ''}</b>${esc(r.currency || 'USD')} · Archived close · ${date(r.close_date)}</span>`;
    })
    .filter(Boolean)
    .slice(0, 12);
  $('#ticker').hidden = !contents.length;
  $('#ticker').innerHTML = contents.join('');
}
export function compare(symbols) {
  const report = state.ctx.report();
  const rows = symbols
    .split(/[,\s]+/)
    .filter(Boolean)
    .map((s) => report.rows.find((r) => r.symbol === s.toUpperCase()));
  if (rows.length < 2 || rows.length > 4 || rows.includes(undefined))
    throw Error('Choose two to four symbols from this report.');
  const measures = [
    ['Close date', (r) => date(r.close_date)],
    ['Currency', (r) => r.currency || 'USD'],
    ['Signal', (r) => r.action],
    ['Close', (r) => cash(r.price, r.currency)],
    ['Base value', (r) => cash(r.fair, r.currency)],
    ['Entry', (r) => cash(r.entry, r.currency)],
    ['Safety', (r) => pct(r.mos)],
    ['P/E', (r) => num(r.pe)],
    ['Debt/equity', (r) => num(r.debt_equity)],
    ['Net margin', (r) => pct(r.margin)],
    ['Growth', (r) => pct(r.growth)],
    ['Yield', (r) => pct(r.yield_rate)],
    ['1 week', (r) => pct(r.week_change, true)],
    ['Financials', (r) => date(r.financial_date)],
    ['Data flags', (r) => r.issues.length],
    ['Risk flags', (r) => r.cautions.length],
  ];
  return (
    `<p>${assumptionSummary(report.assumptions)} · ${date(report.session)}</p>` +
    table(
      ['Measure', ...rows.map((r) => r.symbol)],
      measures.map(([title, fn]) => [
        title,
        ...rows.map((r) => (r.close_date === report.session || title === 'Close date' ? fn(r) : 'Stale')),
      ]),
    ) +
    rows
      .map((r) =>
        panel(
          r.symbol,
          esc([...r.issues, ...r.cautions].join(' ') || 'No model flags.') +
            ` <button class="text-btn" data-open="${esc(r.symbol)}">Read note</button>`,
        ),
      )
      .join('')
  );
}
export function eventList(entries) {
  return (
    entries
      .slice(0, 100)
      .map(
        (e) =>
          `<div class="record"><b>${esc(e.symbol)} · ${esc(e.kind)} · ${esc(e.date || date(e.published))}${e.cancelled ? ' · withdrawn' : ''}</b><br><a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}</a><br>${esc(e.source)} · Published ${when(e.published)} · Received ${when(e.retrieved)}</div>`,
      )
      .join('') || '<p>No matching evidence has been ingested.</p>'
  );
}
export async function historyPanel(symbol) {
  const x = await api(`history/${encodeURIComponent(symbol)}?report_id=${state.ctx.report().id}`);
  return (
    panel(
      'Archived valuations',
      table(
        ['Published', 'Close', 'Bear', 'Base', 'Bull', 'Inputs'],
        x.valuations
          .reverse()
          .map((r) => [
            when(r.asof),
            ...[r.price, r.bear, r.fair, r.bull].map((v) => cash(v, r.currency)),
            assumptionSummary(r.assumptions),
          ]),
      ),
    ) +
    panel('Corporate actions & evidence', eventList(x.events)) +
    panel(
      'Price history · ' + (x.basis === 'raw' ? 'adjusted for reported splits' : 'provider basis'),
      table(['Session', 'Close'], x.adjusted.reverse()),
    )
  );
}
