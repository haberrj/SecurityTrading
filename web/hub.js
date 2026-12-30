import { $, esc } from './ui.js';
import { state, api, market, eventList, form, input, compare, button, when, item } from './tools.js';
import { titles, render, choices, profileValues } from './panels.js';

let revision = 0,
  view = 'account';
const root = document.documentElement;
const welcome = $('#welcome');
function theme(value) {
  root.dataset.theme = value;
  $('#theme').value = value;
  try {
    localStorage.setItem('theme', value);
  } catch {}
}

function error(e) {
  const target = $('#drawer').open ? $('#tool-status') : null;
  if (target) {
    target.textContent = e.message;
    target.scrollIntoView({ block: 'nearest' });
  } else state.ctx.message(e.message);
}
function display(html) {
  state.ctx.dialog(
    titles[view] || 'Securities Analysis',
    `<p id="tool-status" role="status"></p><div id="tool-body">${html}</div>`,
  );
}
async function open(name) {
  const id = ++revision;
  view = name;
  display('Loading…');
  const html = await render(view);
  if (id === revision && $('#drawer').open) {
    display(html);
    if (name === 'compare' && $('#comparison')) {
      const values = $('[name=symbols]').value;
      if (values.includes(',')) $('#comparison').innerHTML = compare(values);
    }
  }
}
function notice(text) {
  $('#tool-status').textContent = text;
  $('#drawer').scrollTop = 0;
}
function choiceValues() {
  return { analytics: !!$('#choices [name=analytics]')?.checked, ads: !!$('#choices [name=ads]')?.checked };
}
async function consent(body) {
  const v = state.session.risk_version;
  state.receipt = await api('consent', { ...body, risk_version: v });
  try {
    localStorage.setItem('consent', JSON.stringify(state.receipt));
  } catch {}
  if (!body.ads) $('#sponsor').hidden = true;
  welcome.close();
  if ($('#drawer').open) await open('privacy');
}
export async function syncSaved() {
  if (!state.user) return;
  const data = await api('workspace');
  state.watch = data.watch.filter((x) => x.list === 'Saved');
  state.ctx.setSaved(new Set(state.watch.map((r) => r.symbol)));
}
export async function toggleSaved(symbol) {
  if (!state.user) return false;
  const matches = state.watch.filter((r) => r.symbol === symbol);
  if (matches.length) {
    for (const entry of matches) await api('workspace/watch/' + entry.id, null, 'DELETE');
  } else await api('watch', { symbol, list: 'Saved' });
  await syncSaved();
  return true;
}
async function submit(el) {
  const method = el.dataset.tool;
  const body = Object.fromEntries(new FormData(el));
  for (const field of el.elements) {
    if (field.type === 'number') body[field.name] = field.valueAsNumber;
    if (field.type === 'checkbox') body[field.name] = field.checked;
  }
  if (body.symbol) body.symbol = body.symbol.toUpperCase().trim();
  if (method === 'compare') {
    $('#comparison').innerHTML = compare(body.symbols);
    return;
  }
  if (method === 'fee') {
    state.cost = body.cost;
    return open('performance');
  }
  if (method === 'consent') return consent(body);
  if (method === 'filters') Object.assign(body, state.ctx.filters());
  if (method === 'ai') {
    const report = state.ctx.report();
    const x = await api('research', {
      ...body,
      symbol: state.symbol,
      report: report.id,
      settings: report.original_assumptions ? report.assumptions : null,
    });
    const a = x.answer;
    $('#answers').insertAdjacentHTML(
      'afterbegin',
      item(
        `AI · ${x.model} · ${when(x.asof)}\n${a.thesis}\nRisks · ${a.risks}\nCatalysts · ${a.catalysts}\n${a.valuation}\n${a.uncertainty}\n${a.probability == null ? '' : 'Experimental 30-day probability ' + a.probability}\n${x.sources.join('\n')}`,
      ),
    );
    return;
  }
  const result = await api(method, body, method === 'profile' ? 'PUT' : 'POST');
  if (['login', 'delete', 'profile'].includes(method)) {
    location.reload();
    return;
  }
  if (method === 'mfa/begin') {
    $('#auth-setup').innerHTML =
      item(result.message + ' ' + result.secret) +
      form(
        'mfa/enable',
        input('password', 'Password', 'password') + input('otp', 'Authenticator code'),
        'Enable MFA',
      );
    return;
  }
  if (method.startsWith('mfa/')) {
    state.user.mfa = method.endsWith('enable');
    await open('account');
    notice(result.message + ' ' + (result.secret || ''));
    return;
  }
  if (method === 'watch') await syncSaved();
  await open({ verify: 'signIn', register: 'verify', reset: 'signIn' }[method] || view);
  notice(result.message || 'Saved.');
}

async function action(el) {
  const d = el.dataset;
  if (d.view) {
    state.symbol = d.symbol || '';
    return open(d.view);
  }
  if (d.remove) {
    await api('workspace/' + d.remove, null, 'DELETE');
    await syncSaved();
    return open(view);
  }
  if (d.vote) {
    await api('vote/' + d.vote, {});
    return open('help');
  }
  if (d.user) {
    await api('admin', { action: d.change, key: d.user });
    return open('admin');
  }
  if (d.revise) {
    const record = (await api('workspace')).journal.find((x) => x.id === d.revise);
    const fields = $('[data-tool=journal]').elements;
    for (const name of ['symbol', 'hypothesis', 'catalysts', 'outcome']) fields[name].value = record[name];
    fields.revises.value = record.id;
    fields.hypothesis.focus();
    return;
  }
  if (d.apply) {
    const filters = (await api('workspace')).filters.find((r) => r.id === d.apply);
    await state.ctx.apply(filters);
    $('#drawer').close();
    return;
  }
  if (['logout', 'revoke'].includes(d.action)) {
    await api('logout?all_sessions=' + (d.action === 'revoke'), {});
    location.reload();
  }
  if (d.action === 'export') {
    const a = document.createElement('a');
    a.download = 'my-research.json';
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(await api('export'), null, 2)], { type: 'application/json' }),
    );
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  if (d.action === 'billing') {
    const { url } = await api('billing/checkout', {});
    if (!['https://checkout.stripe.com', 'https://billing.stripe.com'].includes(new URL(url).origin))
      throw Error('Unknown payment site');
    location.assign(url);
  }
  if (d.action === 'tour') {
    const steps = [
      ['#configure', 'Explore the DCF settings. Recalculate to try a scenario without making a new report.'],
      ['#advanced', 'Narrow the results with filters, then save them for later.'],
      ['#grid', 'Select a company for its thesis. Use its star to add it to your saved stocks.'],
    ];
    const index = Number(d.step || 0);
    const [selector, text] = steps[index];
    $('#drawer').close();
    document.querySelectorAll('.guided').forEach((e) => e.classList.remove('guided'));
    const anchor = $(selector);
    anchor.classList.add('guided');
    anchor.scrollIntoView({ block: 'center' });
    $('#guide')?.remove();
    document.body.insertAdjacentHTML(
      'beforeend',
      `<aside id="guide" role="status">${index + 1}/3 · ${text} ${index < 2 ? `<button class="btn" data-action="tour" data-step="${index + 1}">Next</button>` : ''}<button class="btn" data-action="end">Finish</button></aside>`,
    );
  }
  if (d.action === 'end') {
    $('#guide')?.remove();
    document.querySelectorAll('.guided').forEach((e) => e.classList.remove('guided'));
  }
}

export async function connect(ctx) {
  state.ctx = ctx;
  state.cost = 10;
  $('#drawer').addEventListener('close', () => revision++);
  document.addEventListener('click', (e) => {
    const el = e.target.closest('button');
    if (el) action(el).catch(error);
  });
  document.addEventListener('input', (e) => {
    if (e.target.id === 'event-find') {
      const q = e.target.value.toLowerCase();
      $('#events').innerHTML = eventList(
        state.market.events.filter((x) => [x.kind, x.symbol, x.title].join(' ').toLowerCase().includes(q)),
      );
    }
  });
  document.addEventListener('submit', async (e) => {
    if (!e.target.dataset.tool) return;
    e.preventDefault();
    const btn = e.submitter;
    if (btn) btn.disabled = true;
    try {
      await submit(e.target);
    } catch (e) {
      error(e);
    } finally {
      if (btn) btn.disabled = false;
    }
  });
  state.session = await api('me');
  $('#run').hidden = $('#save-dcf').hidden = $('#fetch-data').hidden = !state.session.may_refresh;
  state.user = state.session.user;
  const u = state.user;
  if (u) {
    $('#account').innerHTML = `<span class="avatar">${esc(
      u.avatar === 'initials'
        ? u.name
            .split(/\s+/)
            .slice(0, 2)
            .map((p) => p[0])
            .join('')
            .toUpperCase()
        : u.avatar,
    )}</span><span>${esc(u.name)}</span>`;
    $('#account').setAttribute('aria-label', 'Open account for ' + u.name);
    $('#admin').hidden = !u.admin;
    theme(u.theme);
    await syncSaved();
  } else $('#theme').value = root.dataset.theme || 'system';
  $('#theme').onchange = async (e) => {
    const value = e.target.value;
    theme(value);
    if (u)
      try {
        await api('profile', { ...profileValues(), theme: value }, 'PUT');
        u.theme = value;
      } catch (e) {
        error(e);
      }
  };
  if (state.session.ad) {
    $('#sponsor').hidden = false;
    $('#sponsor').textContent = 'Advertisement · ' + state.session.ad;
  }
  if (location.hash.startsWith('#unsubscribe=')) {
    const token = location.hash.slice(13);
    history.replaceState(null, '', location.pathname);
    await api('unsubscribe', { token });
    ctx.message('Email alerts disabled.');
  }
  try {
    state.receipt = u ? u.consent : JSON.parse(localStorage.getItem('consent'));
  } catch {}
  if (
    state.receipt?.risk_version !== state.session.risk_version ||
    state.receipt.at < Date.now() / 1000 - 365 * 86400
  ) {
    $('#choices').innerHTML = choices();
    welcome.oncancel = (e) => e.preventDefault();
    welcome.onclick = async (e) => {
      const d = e.target.closest('[data-consent]')?.dataset.consent;
      if (!d) return;
      const err = $('#consent-error');
      if (!$('#acknowledge').checked) {
        err.textContent = 'Please acknowledge the investment risks.';
        $('#acknowledge').focus();
        return;
      }
      try {
        await consent(d === 'custom' ? choiceValues() : { ads: d === 'yes', analytics: d === 'yes' });
      } catch (e) {
        err.textContent = e.message;
      }
    };
    welcome.showModal();
  }
}
export function noteTools(r) {
  const names = [
    'compare',
    'history',
    'watch',
    'journal',
    'portfolio',
    ...(state.session?.flags.ai ? ['ai'] : []),
  ];
  return `<div class="row">${names.map((name) => button(name, titles[name]).replace('data-view=', `data-symbol="${esc(r.symbol)}" data-view=`)).join('')}</div>`;
}
export { state, market };
