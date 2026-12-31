const shapes = {
  star: 'M12 3 15 9 22 10 17 15 18.3 22 12 18.6 5.7 22 7 15 2 10 9 9Z',
  book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
  calendar: 'M4 5h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM3 10h18M8 3v4M16 3v4',
  down: 'm6 9 6 6 6-6',
  right: 'm9 6 6 6-6 6',
  left: 'm15 6-6 6 6 6',
  close: 'M6 6l12 12M6 18 18 6',
  refresh: 'M20 6v5h-5M4 18v-5h5M4.6 9A8 8 0 0 1 20 11M4 13a8 8 0 0 0 15.4 2',
  search: 'M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0Zm-2 5 6 6',
  filter: 'M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 0-4 0 2 2 0 1 0 4 0Zm8 10a2 2 0 1 0-4 0 2 2 0 1 0 4 0Z',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  arrow: 'M3 12h17m-6-6 6 6-6 6',
  out: 'M5 19 19 5M6 5h13v13',
  moon: 'M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10ZM17 3v5m-2.5-2.5h5',
  coins:
    'M18 6c0 4-15 4-15 0s15-4 15 0Zm0 0v4M3 6v8c0 2 3 3 6 3M3 10q0 3 7 3M22 16a5 5 0 1 0-10 0 5 5 0 0 0 10 0Z',
  sort: 'm5 9 3-3 3 3M8 6v12m5-3 3 3 3-3M16 6v12',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 11v5m0-9v.4',
  pulse: 'M2 12h5l3-9 4 18 3-9h5',
};
export const $ = (sel) => document.querySelector(sel);
export const icon = (name) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${shapes[name]}"/></svg>`;
export const esc = (text) =>
  String(text ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
// Evidence links accept only HTTPS URLs without embedded credentials.
export function evidenceLink(url, label) {
  try {
    const target = new URL(url);
    if (target.protocol === 'https:' && !target.username && !target.password)
      return `<a href="${esc(target.href)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`;
  } catch { /* Invalid evidence URL: render the label only. */ }
  return esc(label);
}
export const num = (v, d = 2) =>
  v == null ? '—' : v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
export const money = (v) => (v == null ? '—' : '$' + num(v));
export const pct = (v, sign = false) =>
  v == null ? '—' : (v > 0 && sign ? '+' : '') + num(v * 100, 1) + '%';
export const assumptionPct = (v) => (v * 100).toLocaleString('en-US', { maximumFractionDigits: 3 }) + '%';
export const assumptionSummary = (s) =>
  `${s.years} yr · ${assumptionPct(s.required_return)} return · ${assumptionPct(s.margin_of_safety)} margin`;
export const compact = (v) =>
  v == null
    ? '—'
    : new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(v);
export const date = (d, year = true) =>
  !d
    ? '—'
    : new Date(d.slice(0, 10) + 'T12:00:00Z').toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        year: year ? 'numeric' : undefined,
        timeZone: 'UTC',
      });
export const tone = (v) => (v == null || v === 0 ? '' : v > 0 ? 'gain' : 'loss');
export const colors = {
  Buy: '#0a996e',
  Watch: '#568be0',
  Hold: '#eab24c',
  "Don't buy": '#ec8850',
  Sell: '#d85465',
  Review: '#a5b2be',
};
export const actions = Object.keys(colors);
export const badge = (label) =>
  `<span class="badge b${actions.indexOf(label)}">${esc(label).replace('&#39;', '’')}</span>`;
export const metric = (label, value, cls = '') =>
  `<div class="metric"><span>${label}</span><b class="${cls}">${value}</b></div>`;
export const star = (symbol, active) =>
  `<button class="star" data-save="${esc(symbol)}" aria-pressed="${active}" aria-label="${active ? 'Unsave' : 'Save'} ${esc(symbol)}">${icon('star')}</button>`;

let sequence = 0;
export function spark(values, kind = 'small') {
  if (!values || values.length < 2) return '—';
  const big = kind !== 'small',
    dark = kind === 'dark';
  const width = big ? 400 : 104,
    height = big ? 130 : 32,
    pad = big ? 9 : 3;
  const min = Math.min(...values),
    max = Math.max(...values);
  const pts = values.map((v, i) =>
    [
      pad + (i / (values.length - 1)) * (width - pad * 2),
      max === min ? height / 2 : pad + ((max - v) / (max - min)) * (height - pad * 2),
    ].map((n) => n.toFixed(2)),
  );
  const d = 'M' + pts.join(' L');
  const id = 'fill' + sequence++;
  const [x, y] = pts.at(-1);
  const color = dark ? '#65f1c3' : values.at(-1) >= values[0] ? '#0a9c77' : '#dc5966';
  const grid = !big
    ? ''
    : [10, 46, 82, 118]
        .map((n) => `<path d="M0 ${n}h400" stroke="currentColor" opacity=".16" stroke-dasharray="3 4"/>`)
        .join('');
  return `<svg class="spark ${kind}" aria-label="${values.length} closes, ${money(values[0])} to ${money(values.at(-1))}" role="img" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none">
    <defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1">
      <stop stop-color="${color}" stop-opacity="${big ? 0.3 : 0.12}"/><stop offset="1" stop-color="${color}" stop-opacity="0"/>
    </linearGradient></defs>${grid}
    <path d="${d} V${height} H${pad}Z" fill="url(#${id})"/>
    <path d="${d}" stroke="${color}" fill="none" stroke-width="${big ? 2 : 1.5}" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
    ${big ? `<circle cx="${x}" cy="${y}" r="8" fill="${color}" opacity=".22"/><circle cx="${x}" cy="${y}" r="4" fill="${color}"/>` : ''}
  </svg>`;
}

export function ring(report) {
  let offset = 0;
  const total = report.rows.length;
  const circles = actions
    .map((label) => {
      const size = ((report.counts[label] || 0) / total) * 100;
      const start = offset;
      offset += size;
      const length = Math.max(size * 0.7, size - 0.65);
      return `<circle cx="60" cy="60" r="52" pathLength="100" stroke="${colors[label]}" stroke-dasharray="${length} ${100 - length}" stroke-dashoffset="-${start}"/>`;
    })
    .join('');
  return `<div class="ring"><svg viewBox="0 0 120 120" aria-hidden="true">${circles}</svg>
    <div><strong>${total}</strong><span>securities</span></div></div>`;
}
