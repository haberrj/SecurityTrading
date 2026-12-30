import {
  $,
  icon,
  esc,
  num,
  money,
  pct,
  date,
  tone,
  actions,
  badge,
  metric,
  star,
  spark,
  ring,
} from './ui.js';
import { researchNote, methodology } from './detail.js';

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
  if (!res.ok) throw new Error((await res.json()).detail || 'Request failed');
  return res.json();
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
  const title = r.provisional ? 'Screen in progress' : r.picks.length ? 'Weekly picks' : 'No qualifying buys';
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
          <div class="featured-price">${money(pick.price)} <small class="${tone(pick.week_change)}">${pct(pick.week_change, true)} 1W</small></div>
        </div>
        <div class="chart">${spark(pick.trend, 'dark')}<div><span>3 months</span><span>${date(pick.close_date, false)}</span></div></div>
      </div>
      <div class="feature-foot">
        ${metric('Entry limit', money(pick.entry))}${metric('DCF value', money(pick.fair))}${metric('Safety margin', pct(pick.mos))}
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
                `<button data-open="${esc(x.symbol)}" ${x.action === 'Left universe' ? 'disabled' : ''}>${esc(x.symbol)} · ${money(x.old_price)} → ${money(x.price)} · ${x.retained ? 'Retained' : esc(x.action)}</button>`,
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
function pool() {
  const q = $('#query').value.toLowerCase().trim();
  return report.rows.filter(
    (r) =>
      (!savedOnly || saved.has(r.symbol)) &&
      (!$('#sector').value || $('#sector').value === r.sector) &&
      [r.name, r.symbol, r.industry].some((t) => t.toLowerCase().includes(q)),
  );
}
function filtered() {
  const rows = pool().filter((r) => matches(r, tab));
  const order = (r) =>
    report.picks.includes(r.symbol) ? report.picks.indexOf(r.symbol) : 5 + actions.indexOf(r.action);
  const key = sortKey || (tab === 'Dividends' ? 'yield_rate' : tab === 'Sleepers' ? 'mos' : '');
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
  $('#saved').setAttribute('aria-label', savedOnly ? 'Return to all research' : 'Show saved stocks');
  $('#table-title').textContent = savedOnly ? 'Saved stocks' : 'Stock screener';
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
    Object.entries(headings)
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
    <td class="c-price">${money(r.price)}</td><td class="c-week_change ${tone(r.week_change)}">${pct(r.week_change, true)}</td>
    <td class="c-trend">${spark(r.trend)}</td>
    <td class="c-entry">${money(r.entry)}</td><td class="c-fair">${money(r.fair)}</td>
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
  savedOnly = only;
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
    'week_change',
    'pe',
    'eps',
    'growth',
    'entry',
    'fair',
    'threshold',
    'mos',
    'upside',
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
  const lines = [fields.concat('legacy_signal', 'legacy_threshold').join(',')];
  for (const r of filtered())
    lines.push(
      fields
        .map((k) => r[k])
        .concat(r.legacy?.signal, r.legacy?.threshold)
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
  dialog('Methodology', methodology);
}
async function openNote(symbol) {
  const id = ++noteId;
  dialog(symbol, '<p>Loading research…</p>');
  try {
    const data = await get(`reports/${report.id}/${encodeURIComponent(symbol)}`);
    if (id === noteId) dialog('Research note', researchNote(data, saved.has(symbol)));
  } catch (e) {
    if (id === noteId) dialog(symbol, esc(e.message));
  }
}

document.addEventListener('click', (e) => {
  const el = e.target.closest('button, tr[data-open]');
  if (!el) return;
  const d = el.dataset;
  if (d.save) {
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
      $('#query').value = '';
      $('#sector').value = '';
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
document.addEventListener('keydown', (e) => {
  if (e.key === '/' && !$('#drawer').open && document.activeElement !== $('#query')) {
    e.preventDefault();
    $('#query').focus();
  }
});

async function load(id) {
  const token = ++requestId;
  const data = await get('reports/' + id);
  if (token !== requestId) return;
  if (id !== report?.id) {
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
    `S&P 500 · ${date(data.session)} close · USD · ${data.modeled} of ${data.rows.length} fully screened`;
  $('#report').value = id;
  overview();
  table();
}
$('#report').onchange = () => load(Number($('#report').value)).catch((e) => message(e.message));

async function poll() {
  if (polling) return;
  polling = true;
  try {
    const s = await get('status');
    const latest = s.reports[0]?.id;
    const updated = latest !== status?.reports[0]?.id;
    const onLatest = !report || report.provisional || report.id === status?.reports[0]?.id;
    $('#run').disabled = s.running;
    $('#run').classList.toggle('running', s.running);
    $('#schedule').textContent = s.scheduled ? 'Mondays at 09:00 · Europe/Berlin' : 'Manual refresh';
    $('#archive').hidden = !latest;
    if (updated || !report) {
      $('#report').innerHTML = s.reports
        .map((r) => `<option value="${r.id}">${date(r.started)} · ${r.started.slice(11, 16)}</option>`)
        .join('');
      if (!onLatest) $('#report').value = report.id;
    }
    const stale = latest && Date.now() - Date.parse(s.reports[0].session) > 8 * 86400000;
    message(
      s.running
        ? `Refreshing · ${s.available} securities processed${latest ? '. Showing saved results until the refresh finishes.' : '. Partial results until all feeds finish.'}`
        : s.error || (stale && onLatest ? 'Latest available close is more than a week old.' : ''),
    );
    if (latest && (updated || !report || report.provisional) && onLatest) await load(latest);
    else if (!latest && s.running && s.available && s.available !== report?.rows.length) await load(0);
    else if (!latest && (!report || !s.running)) {
      report = null;
      $('#workspace').hidden = true;
      $('#empty').hidden = false;
      $('#empty').innerHTML = s.running
        ? '<h2>Collecting market data</h2><p>Prices, analyst estimates and SEC filings will appear as they arrive. You can leave this page open.</p>'
        : '<h2>No saved research yet</h2><p>Run a screen to fetch S&amp;P 500 companies and build the first report.</p>';
    }
    status = s;
  } catch (e) {
    message(`Could not load research. ${e.message}`);
  } finally {
    polling = false;
  }
}
$('#run').onclick = async () => {
  $('#run').disabled = true;
  try {
    await get('refresh', { method: 'POST', headers: { 'X-Research': 'refresh' } });
    await poll();
  } catch (e) {
    message(e.message);
    $('#run').disabled = false;
  }
};
await poll();
setInterval(() => {
  if (!document.hidden) poll();
}, 7000);
