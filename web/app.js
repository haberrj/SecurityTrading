import { $, icon, esc, num, pct, date, tone, actions, badge, metric, star, spark, ring } from './ui.js';
import { researchNote, methodology, sensitivity } from './detail.js';
import { setupDCF } from './dcf.js';
import { connect, market, noteTools, state, toggleSaved } from './hub.js';
import { advanced, cash, when } from './tools.js';

const size = 25;
const filters = ['All', ...actions, 'Sleepers', 'Dividends'];
const headings = {
  symbol: 'Company',
  action: 'Signal',
  price: 'Close',
  week_change: '1W',
  trend: '3M trend',
  entry: 'Entry limit',
  fair: 'DCF value',
  mos: 'Safety margin',
  yield_rate: 'Yield',
};
let report,
  status,
  tab = 'All',
  sortKey = '',
  dir = 1,
  page = 1,
  savedOnly = false,
  dcfOnly = false,
  feature = 0;
let saved = new Set(),
  requestId = 0,
  noteId = 0,
  polling = false;
try {
  saved = new Set(JSON.parse(localStorage.getItem('saved') || '[]'));
} catch {}
document.querySelectorAll('[data-icon]').forEach((n) => (n.outerHTML = icon(n.dataset.icon)));
$('#saved-count').textContent = saved.size;

async function get(path, options) {
  const res = await fetch('/api/' + path, options);
  if (!res.ok) {
    const { detail } = await res.json();
    throw new Error(Array.isArray(detail) ? detail.map((e) => e.msg).join(' ') : detail || 'Request failed');
  }
  return res.json();
}
const scenarioQuery = (settings) => (settings ? '?' + new URLSearchParams(settings) : '');
function submit(path, method, action, settings) {
  return get(path, {
    method,
    headers: { 'X-Research': action, 'Content-Type': 'application/json' },
    body: JSON.stringify(settings),
  });
}
function message(text) {
  $('#banner').hidden = !text;
  $('#banner').textContent = text;
}

function overview() {
  const r = report,
    count = r.rows.length;
  const watches = r.rows
    .filter((x) => x.action === 'Watch')
    .sort((a, b) => a.cautions.length - b.cautions.length || b.mos - a.mos);
  const shortlist = r.picks.length
    ? r.picks.map((s) => r.rows.find((x) => x.symbol === s))
    : watches.slice(0, 5);
  const pick = shortlist[feature] || shortlist[0];
  const title = r.provisional ? 'Screen in progress' : r.picks.length ? 'Top picks' : 'No qualifying buys';
  const controls =
    shortlist.length > 1
      ? `<div class="pager">
    <button data-cycle="-1" aria-label="Previous featured stock">${icon('left')}</button>
    <span>${feature + 1} / ${shortlist.length}</span>
    <button data-cycle="1" aria-label="Next featured stock">${icon('right')}</button></div>`
      : '';
  $('#feature').dataset.total = shortlist.length;
  $('#feature').innerHTML =
    `<div class="card-title"><h2>${icon('pulse')}${title}</h2>${controls}</div>` +
    (pick && !r.provisional
      ? `<button class="featured" data-open="${esc(pick.symbol)}">
      <div class="feature-body">
        <div><div class="feature-ticker">${esc(pick.symbol)} ${badge(pick.action)}</div>
          <div class="company">${esc(pick.name)}</div>
          <div class="featured-price">${cash(pick.price, pick.currency)} <small class="${tone(pick.week_change)}">${pct(pick.week_change, true)} 1W</small></div>
        </div>
        <div class="chart">${spark(pick.trend, 'dark')}<div><span>3 months</span><span>${date(pick.close_date, false)}</span></div></div>
      </div>
      <div class="feature-foot">
        ${metric('Entry limit', cash(pick.entry, pick.currency))}${metric('DCF value', cash(pick.fair, pick.currency))}${metric('Safety margin', pct(pick.mos))}
        <span class="view">Research ${icon('arrow')}</span>
      </div></button>`
      : `<div class="quiet"><h2>${r.provisional ? 'First results are available' : 'No stocks to highlight'}</h2>
       <p>${r.provisional ? 'Explore incoming results below. Rankings appear once the screen finishes.' : 'No company passed both entry and cash-quality checks. Use the screener to explore individual valuations.'}</p></div>`);
  $('#mix').innerHTML =
    `<div class="card-title"><h2>Signal breakdown</h2><button class="learn" data-method aria-label="How signals work">${icon('info')}</button></div>
    <div class="breakdown">${ring(r)}<div class="legend">${actions
      .map((a, i) => {
        const n = r.counts[a] || 0;
        return `<button data-filter="${esc(a)}"><i class="dot b${i}"></i>${esc(a).replace('&#39;', '’')}<b>${n}</b><span>${num((n / count) * 100, 1)}%</span></button>`;
      })
      .join('')}</div></div>`;
  $('#changes').hidden = !r.previous_session;
  if (r.previous_session) {
    const changed = r.rows.filter((x) => x.previous && x.previous.action !== x.action);
    $('#changes summary').textContent = `${changed.length} signal changes since ${date(r.previous_session)}`;
    $('#changes div').innerHTML =
      (r.prior_picks.length
        ? '<h3>Prior picks</h3>' +
          r.prior_picks
            .map(
              (x) =>
                `<button data-open="${esc(x.symbol)}" ${x.action === 'Left universe' ? 'disabled' : ''}>${x.old_symbol && x.old_symbol !== x.symbol ? esc(x.old_symbol) + ' → ' : ''}${esc(x.symbol)} · ${cash(x.old_price, x.old_currency)} → ${cash(x.price, x.currency)} · ${x.retained ? 'Retained' : esc(x.action)}</button>`,
            )
            .join('')
        : '') +
      '<h3>Signal changes</h3>' +
      (changed
        .map(
          (x) =>
            `<button data-open="${esc(x.symbol)}">${esc(x.symbol)} · ${esc(x.previous.action)} → ${esc(x.action)}</button>`,
        )
        .join('') || 'No changes.');
  }
}

function matches(r, filter) {
  if (filter === 'All') return true;
  if (filter === 'Sleepers') return r.sleeper;
  if (filter === 'Dividends') return r.income_pick;
  return r.action === filter;
}
function pool(only = dcfOnly) {
  const q = $('#query').value.toLowerCase().trim();
  const f = Object.fromEntries(new FormData($('#filters')));
  return report.rows.filter(
    (r) =>
      (!only || r.below_dcf_limit) &&
      advanced(r, f) &&
      (!savedOnly || saved.has(r.symbol)) &&
      (!$('#sector').value || $('#sector').value === r.sector) &&
      [r.name, r.symbol, r.industry].some((t) => t.toLowerCase().includes(q)),
  );
}
function filtered() {
  const rows = pool().filter((r) => matches(r, tab));
  const order = (r) =>
    report.picks.includes(r.symbol) ? report.picks.indexOf(r.symbol) : 5 + actions.indexOf(r.action);
  const key =
    sortKey === 'entry' && dcfOnly
      ? 'threshold'
      : sortKey || (tab === 'Dividends' ? 'yield_rate' : tab === 'Sleepers' ? 'mos' : '');
  function compare(a, b) {
    if (!key) return order(a) - order(b) || (b.mos ?? -Infinity) - (a.mos ?? -Infinity);
    if (a[key] == null || b[key] == null) return (a[key] == null) - (b[key] == null);
    const diff = typeof a[key] === 'string' ? a[key].localeCompare(b[key]) : a[key] - b[key];
    return diff * (sortKey ? dir : -1);
  }
  return rows.sort((a, b) => compare(a, b) || a.symbol.localeCompare(b.symbol));
}

function table() {
  if (!report) return;
  const candidates = pool(),
    rows = filtered(),
    pages = Math.max(1, Math.ceil(rows.length / size));
  page = Math.min(page, pages);
  $('#saved').setAttribute('title', savedOnly ? 'Return to all research' : 'Show saved stocks');
  $('#table-title').textContent = savedOnly ? 'Saved stocks' : 'Stock screener';
  $('#dcf-filter').setAttribute('aria-pressed', dcfOnly);
  $('#dcf-count').textContent = pool(false).filter((r) => r.below_dcf_limit).length;
  $('#overview').hidden = savedOnly;
  $('#changes').hidden = savedOnly || !report.previous_session;
  $('#tabs').innerHTML = filters
    .map((f) => {
      const extra = f === 'Sleepers' ? icon('moon') : f === 'Dividends' ? icon('coins') : '';
      return `<button data-filter="${esc(f)}" aria-pressed="${tab === f}">${extra}${esc(f).replace('&#39;', '’')}<small>${candidates.filter((r) => matches(r, f)).length}</small></button>`;
    })
    .join('');
  $('#grid thead').innerHTML =
    '<tr>' +
    Object.entries(dcfOnly ? { ...headings, entry: 'DCF limit' } : headings)
      .map(
        ([k, label]) =>
          `<th class="c-${k}" ${sortKey === k ? `aria-sort="${dir > 0 ? 'ascending' : 'descending'}"` : ''}>${
            k === 'trend'
              ? label
              : `<button data-sort="${k}">${label}${sortKey === k ? (dir === 1 ? ' ↑' : ' ↓') : icon('sort')}</button>`
          }</th>`,
      )
      .join('') +
    '<th aria-label="Details"></th></tr>';
  const start = (page - 1) * size;
  $('#grid tbody').innerHTML = rows
    .slice(start, start + size)
    .map(
      (r) => `<tr data-open="${esc(r.symbol)}">
    <td class="c-symbol"><div class="ticker">${star(r.symbol, saved.has(r.symbol))}<button data-open="${esc(r.symbol)}"><b>${esc(r.symbol)}</b><span>${esc(r.name)}</span></button></div></td>
    <td class="c-action">${badge(r.action)}</td>
    <td class="c-price">${cash(r.price, r.currency)}</td><td class="c-week_change ${tone(r.week_change)}">${pct(r.week_change, true)}</td>
    <td class="c-trend">${spark(r.trend)}</td>
    <td class="c-entry">${cash(dcfOnly ? r.threshold : r.entry, r.currency)}</td><td class="c-fair">${cash(r.fair, r.currency)}</td>
    <td class="c-mos ${tone(r.mos)}">${pct(r.mos)}</td><td class="c-yield_rate">${pct(r.yield_rate)}</td>
    <td>${icon('right')}</td></tr>`,
    )
    .join('');
  $('#csv').disabled = !rows.length;
  $('#no-results').hidden = !!rows.length;
  $('#no-results').innerHTML =
    savedOnly && !saved.size
      ? '<h3>No saved stocks yet</h3><p>Star a company in Research to track it on this device.</p><button class="btn" data-reset>Browse stocks</button>'
      : `<h3>${tab === 'Buy' && !report.counts.Buy ? 'No stocks passed both buy tests' : 'No matching stocks'}</h3><button class="btn" data-reset>Clear filters</button>`;
  $('#results').textContent = rows.length
    ? `${start + 1}–${Math.min(start + size, rows.length)} of ${rows.length} ${rows.length === 1 ? 'security' : 'securities'}`
    : '0 securities';
  $('#page-num').textContent = `${page} / ${pages}`;
  $('[data-page="-1"]').disabled = page === 1;
  $('[data-page="1"]').disabled = page === pages;
}

function select(filter = 'All') {
  tab = filter;
  page = 1;
  sortKey = '';
  table();
  const active = $('#tabs [aria-pressed=true]');
  if (active && $('#tabs').scrollWidth > $('#tabs').clientWidth)
    active.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}
function workspace(only) {
  $('#filters').reset();
  savedOnly = only;
  dcfOnly = false;
  $('#home').setAttribute('aria-pressed', !only);
  $('#saved').setAttribute('aria-pressed', only);
  $('#query').value = '';
  $('#sector').value = '';
  select();
  window.scrollTo(0, 0);
}
function download() {
  const fields = [
    'symbol',
    'name',
    'sector',
    'industry',
    'action',
    'close_date',
    'price',
    'currency',
    'exchange',
    'week_change',
    'pe',
    'eps',
    'growth',
    'entry',
    'fair',
    'threshold',
    'below_dcf_limit',
    'mos',
    'upside',
    'annualized',
    'yield_rate',
    'payout',
    'cash_payout',
    'sleeper',
    'income_pick',
    'financial_date',
    'hypothesis',
    'issues',
    'cautions',
  ];
  const quote = (value) => {
    let v = String(value ?? '');
    if (typeof value !== 'number' && /^[\s]*[-+=@]/.test(v)) v = "'" + v;
    return '"' + v.replaceAll('"', '""') + '"';
  };
  const { years, required_return, margin_of_safety } = report.assumptions;
  const lines = [
    fields
      .concat(
        'legacy_signal',
        'legacy_threshold',
        'dcf_years',
        'dcf_required_return',
        'dcf_margin_of_safety',
        'risk_warning',
      )
      .join(','),
  ];
  for (const r of filtered())
    lines.push(
      fields
        .map((k) => r[k])
        .concat(
          r.legacy?.signal,
          r.legacy?.threshold,
          years,
          required_return,
          margin_of_safety,
          state.session.notice,
        )
        .map(quote)
        .join(','),
    );
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
  link.download = `securitytrading-${report.session}${report.provisional ? '-partial' : ''}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function dialog(title, html) {
  $('#dialog-title').textContent = title;
  $('#content').innerHTML = html;
  if (!$('#drawer').open) $('#drawer').showModal();
  $('#drawer').scrollTop = 0;
}
function methods() {
  noteId++;
  const settings = report?.assumptions || status?.active || status?.defaults;
  dialog('Methodology', settings ? methodology(settings) : 'Loading assumptions…');
}
async function openNote(symbol) {
  const id = ++noteId;
  dialog(symbol, '<p>Loading research…</p>');
  try {
    const query = scenarioQuery(report.original_assumptions ? report.assumptions : null);
    const data = await get(`reports/${report.id}/${encodeURIComponent(symbol)}${query}`);
    if (id === noteId) {
      const mark = state.market.valuation === report.id && state.market.marks[symbol];
      const quote = mark
        ? `<p>${esc(mark.status)} · ${cash(mark.price, mark.currency)} · ${when(mark.asof)} · Margin ${pct(data.dcf ? 1 - mark.price / data.dcf.base.fair : null)} · Upside ${pct(data.dcf ? data.dcf.base.fair / mark.price - 1 : null, true)} · Valued ${when(mark.valuation_at)}</p>`
        : '';
      dialog(
        'Research note',
        (report.provisional ? '' : noteTools(data)) + quote + researchNote(data, saved.has(symbol)),
      );
      sensitivity(data);
    }
  } catch (e) {
    if (id === noteId) dialog(symbol, esc(e.message));
  }
}

document.addEventListener('click', async (e) => {
  const el = e.target.closest('button, tr[data-open]');
  if (!el) return;
  const d = el.dataset;
  if (d.save) {
    try {
      if (await toggleSaved(d.save)) {
        if (el.closest('dialog')) el.outerHTML = star(d.save, saved.has(d.save));
        return;
      }
    } catch (error) {
      message(error.message);
      return;
    }
    if (saved.has(d.save)) saved.delete(d.save);
    else saved.add(d.save);
    try {
      localStorage.setItem('saved', JSON.stringify([...saved]));
    } catch {
      message('Saved for this session only.');
    }
    $('#saved-count').textContent = saved.size;
    if (el.closest('dialog')) el.outerHTML = star(d.save, saved.has(d.save));
    table();
  } else if (d.open) openNote(d.open);
  else if (d.cycle) {
    const count = Number($('#feature').dataset.total);
    feature = (feature + Number(d.cycle) + count) % count;
    overview();
  } else if (d.filter) {
    if (el.closest('#mix')) {
      $('#filters').reset();
      $('#query').value = '';
      $('#sector').value = '';
      dcfOnly = false;
    }
    select(d.filter);
    if (el.closest('#mix')) $('#screener').scrollIntoView();
  } else if (d.page) {
    page += Number(d.page);
    table();
    $('#screener').scrollIntoView();
  } else if (d.sort) {
    dir = d.sort === sortKey ? -dir : ['symbol', 'action'].includes(d.sort) ? 1 : -1;
    sortKey = d.sort;
    page = 1;
    table();
  } else if ('reset' in d) workspace(false);
  else if ('method' in d) methods();
});
$('#home').onclick = () => workspace(false);
$('#saved').onclick = () => workspace(!savedOnly);
$('#method').onclick = methods;
$('#csv').onclick = download;
$('#dcf-filter').onclick = () => {
  dcfOnly = !dcfOnly;
  select(tab);
};
$('#close').onclick = () => $('#drawer').close();
$('#drawer').onclick = (e) => {
  if (e.target === $('#drawer') && e.clientX < $('#drawer').getBoundingClientRect().left)
    $('#drawer').close();
};
$('#drawer').onclose = () => noteId++;
$('#query').oninput = $('#sector').onchange = () => {
  page = 1;
  table();
};
$('#filters').oninput = $('#query').oninput;
$('#filters').onsubmit = (e) => e.preventDefault();
document.addEventListener('keydown', (e) => {
  if (e.key === '/' && !$('dialog[open]') && document.activeElement !== $('#query')) {
    e.preventDefault();
    $('#query').focus();
  }
});

async function load(id, settings) {
  const token = ++requestId;
  if (settings) {
    let calculation = await submit('v1/scenarios/' + id, 'POST', 'web', settings);
    const job = calculation.job;
    const deadline = Date.now() + 300000;
    while (['queued', 'running'].includes(calculation.state)) {
      if (token !== requestId) return;
      if (Date.now() > deadline) throw new Error('Calculation timed out. Check worker status.');
      await new Promise((resolve) => setTimeout(resolve, 1200));
      calculation = await get('v1/scenarios/' + job);
    }
    if (!['ready', 'local'].includes(calculation.state))
      throw new Error('Calculation unavailable. Try again later.');
  }
  const data = await get('reports/' + id + scenarioQuery(settings));
  if (token !== requestId) return;
  if (id !== report?.id || settings || report?.original_assumptions) {
    page = 1;
    feature = 0;
  }
  report = data;
  const sector = $('#sector').value;
  $('#sector').innerHTML =
    '<option value="">All sectors</option>' +
    [...new Set(data.rows.map((r) => r.sector))]
      .sort()
      .map((v) => `<option>${esc(v)}</option>`)
      .join('');
  $('#sector').value = sector;
  $('#workspace').hidden = false;
  $('#empty').hidden = true;
  $('#asof').textContent =
    `${data.rows.some((r) => r.universes?.some((s) => s !== 'sp500')) ? 'All listings' : 'S&P 500'} · ${date(data.session)} close · ${data.modeled} of ${data.rows.length} fully screened`;
  $('#report').value = id;
  updateDCF();
  overview();
  table();
  market()
    .then(table)
    .catch(() => {
      $('#ticker').hidden = true;
    });
}
$('#report').onchange = $('#restore').onclick = () => {
  load(Number($('#report').value)).catch((e) => message(e.message));
};

async function poll() {
  if (polling) return;
  polling = true;
  try {
    const s = await get('status');
    const latest = s.reports[0]?.id;
    const updated = latest !== status?.reports[0]?.id;
    const onLatest =
      !report || report.provisional || (!report.original_assumptions && report.id === status?.reports[0]?.id);
    $('#schedule').textContent = s.scheduled
      ? s.running
        ? 'Background ' + s.stage
        : s.next_run
          ? 'Next check · ' + when(s.next_run)
          : 'Waiting for the scheduler'
      : 'Scheduled updates paused';
    $('#archive').hidden = !latest;
    if (updated || !report) {
      $('#report').innerHTML = s.reports
        .map((r) => `<option value="${r.id}">${date(r.started)} · ${r.started.slice(11, 16)}</option>`)
        .join('');
      if (!onLatest) $('#report').value = report.id;
    }
    const stale = latest && Date.now() - Date.parse(s.reports[0].session) > 8 * 86400000;
    const progress = s.total ? ' · ' + s.completed + ' of ' + s.total + ' ' + (s.coverage?.unit || 'tasks') : '';
    const coverage = s.jobs?.ingestion?.coverage;
    const counts = coverage?.securities
      ? ' · ' +
        coverage.prices +
        ' prices, ' +
        coverage.estimates +
        ' estimates, ' +
        coverage.filings +
        ' filings across ' +
        coverage.securities +
        ' securities'
      : '';
    message(
      s.error
        ? s.error + counts
        : s.running
          ? 'Background ' +
            s.stage +
            progress +
            (latest ? '. Showing saved results.' : ' · ' + s.available + ' securities available')
          : stale && onLatest
            ? 'Latest available close is more than a week old.'
            : '',
    );
    if (latest && (updated || !report || report.provisional) && onLatest) await load(latest);
    else if (
      !latest &&
      s.available &&
      (s.batch !== status?.batch || Math.min(500, s.available) !== report?.rows.length)
    )
      await load(0);
    else if (!latest && !s.available && !report) {
      $('#workspace').hidden = true;
      $('#empty').hidden = false;
      $('#empty').innerHTML = s.scheduled
        ? '<h2>Preparing the first report</h2><p>Prices, estimates and filings appear automatically as workers collect them.</p>'
        : '<h2>No saved research yet</h2><p>Scheduled updates are paused. Enable the ingestion worker to build the first report.</p>';
    }
    status = s;
    updateDCF();
  } catch (e) {
    message(`Could not load research. ${e.message}`);
  } finally {
    polling = false;
  }
}
const updateDCF = setupDCF({
  current: () => ({ report, status }),
  recalculate: load,
  save: async (settings) => {
    status.personal = await submit('settings/dcf', 'PUT', 'settings', settings);
  },
});
await connect({
  dialog,
  message,
  report: () => report,
  saved: () => saved,
  setSaved: (values) => {
    saved = values;
    $('#saved-count').textContent = saved.size;
    table();
  },
  filters: () => ({
    ...Object.fromEntries([...new FormData($('#filters'))].filter(([, value]) => value !== '')),
    query: $('#query').value,
    sector: $('#sector').value,
    below: dcfOnly,
    tab,
    dcf: report.assumptions,
  }),
  apply: async (f) => {
    if (f.dcf) await load(report.id, f.dcf);
    for (const input of $('#filters').elements) input.value = f[input.name] ?? '';
    $('#query').value = f.query;
    $('#sector').value = f.sector;
    dcfOnly = f.below;
    select(f.tab);
  },
});
await poll();
setInterval(() => {
  if (!document.hidden)
    market().catch(() => {
      $('#ticker').hidden = true;
    });
}, 60000);
setInterval(() => {
  if (!document.hidden) poll();
}, 7000);
