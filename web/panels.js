import { esc, pct, num, date, assumptionSummary } from './ui.js';
import {
  state,
  when,
  cash,
  table,
  button,
  input,
  textarea,
  select,
  tick,
  form,
  panel,
  remove,
  item,
  api,
  eventList,
  historyPanel,
} from './tools.js';

const email = input('email', 'Email', 'email', '', 'required autocomplete="email"');
const password = input(
  'password',
  'Password · at least 12 characters',
  'password',
  '',
  'required minlength="12" maxlength="256"',
);
const otp = input(
  'otp',
  'Authenticator or recovery code, if enabled',
  'text',
  '',
  'autocomplete="one-time-code"',
);
const token = input('token', 'Code from email');
const theme = ['system', 'light', 'dark'];
const symbol = () => input('symbol', 'Ticker', 'text', state.symbol || '', 'required maxlength="20"');
export const titles = {
  account: 'Your account',
  signIn: 'Sign in',
  register: 'Create account',
  verify: 'Verify email',
  recover: 'Account recovery',
  privacy: 'Privacy & risk',
  compare: 'Compare companies',
  watch: 'Watchlists & alerts',
  journal: 'Thesis journal',
  portfolio: 'Paper portfolio',
  performance: 'Signal performance',
  calendar: 'Calendar & evidence',
  filters: 'Saved filters',
  inbox: 'Notifications',
  help: 'Help & updates',
  admin: 'Administration',
  history: 'History & events',
  ai: 'AI research',
};
export const choices = () =>
  tick('analytics', 'Optional usage analytics', state.receipt?.analytics) +
  tick('ads', 'Optional sponsor placements', state.receipt?.ads);
const links = (...names) => `<div class="row">${names.map((n) => button(n, titles[n])).join('')}</div>`;
export function profileValues() {
  const { name, avatar, theme, email_alerts, in_app, announcements } = state.user;
  return {
    name,
    avatar,
    theme,
    email_alerts: !!email_alerts,
    in_app: !!in_app,
    announcements: !!announcements,
  };
}

function account(u) {
  return (
    panel(
      u.email,
      form(
        'profile',
        input('name', 'Display name', 'text', u.name) +
          select('avatar', 'Profile image', ['initials', '🌲', '🌊', '🚀', '🪐', '🌙'], u.avatar) +
          select('theme', 'Color theme', theme, u.theme) +
          tick('email_alerts', 'Email alerts', u.email_alerts) +
          tick('in_app', 'In-app notifications', u.in_app) +
          tick('announcements', 'Product announcements', u.announcements),
        'Save profile',
      ),
    ) +
    panel(
      'Sessions',
      `<div class="row"><button class="btn" data-action="logout">Sign out</button><button class="btn" data-action="revoke">Sign out everywhere</button></div>`,
    ) +
    panel(
      'Authenticator',
      form(
        u.mfa ? 'mfa/disable' : 'mfa/begin',
        password + (u.mfa ? otp : ''),
        u.mfa ? 'Disable MFA' : 'Set up MFA',
      ) + '<div id="auth-setup"></div>',
    ) +
    panel(
      'Plan · ' + u.tier,
      `<p>Referral code ${esc(u.referral)}</p>` +
        (state.session.flags.billing
          ? '<button class="btn" data-action="billing">Subscription & invoices</button>'
          : 'Hosted billing disabled.'),
    ) +
    panel(
      'Data rights',
      '<button class="btn" data-action="export">Export personal data</button><details><summary>Delete account</summary><p>Deletion removes private records and all sessions. This cannot be undone.</p>' +
        form(
          'delete',
          password +
            otp +
            '<label class="inline"><input required type="checkbox">Confirm permanent deletion</label>',
          'Permanently delete account',
        ) +
        '</details>',
    )
  );
}

export function risk() {
  return (
    `<p>${esc(state.session.notice)} No automatic trades. Classifications reflect model thresholds. Signals may be mistaken and principal may be lost in full. Read the original sources before acting.</p>
 <p lang="de">Kapitalverlust bis zum Totalverlust ist möglich. Kurse und Modelle können fehlerhaft oder veraltet sein. Hypothetische Ergebnisse bieten keine Garantie. Prüfen Sie die Quellen und holen Sie qualifizierten Rat ein. Keine automatischen Transaktionen.</p>
 <p>${esc(state.session.disclosures)}</p><button class="btn" data-method>Methodology</button>
 <h3>Operator, terms and privacy</h3><p>${esc(state.session.legal)}</p>
 <p>Sessions use a first-party cookie for seven days. This device stores your theme, risk acknowledgement, privacy settings and anonymous saved stocks. You can clear them using browser storage settings. No tracking script is loaded. Optional placements require consent.</p>
 <p>Registration stores contact details and account preferences. Private tools store your entries until removed. Notifications and audits expire after 90 days. If enabled, AI requests send your question and financial evidence to a configured provider. Leave out personal details.</p>
 <p>Manage your profile, export your data or delete your account in Account. Contact the operator for access, correction, objection or restriction requests. You may withdraw optional consent here or complain to a supervisory authority. Your statutory rights remain unchanged.</p>
 <p>Acknowledgement ${esc(state.session.risk_version)} · ${state.receipt ? when(state.receipt.at) : 'Pending'}</p>` +
    form('consent', choices(), 'Update choices') +
    links('account')
  );
}

function admin(x) {
  return (
    panel(
      'Service health',
      table(
        ['Metric', 'Value'],
        Object.entries(x.metrics).map(([k, v]) => [k, JSON.stringify(v)]),
      ),
    ) +
    panel(
      'Background jobs',
      table(
        ['Job', 'Stage', 'Progress', 'Attempts', 'Heartbeat', 'Last success', 'Next', 'Error'],
        Object.values(x.jobs).map((j) => [
          j.name,
          j.stage,
          j.total ? j.completed + ' / ' + j.total : '—',
          j.attempts,
          j.heartbeat ? when(j.heartbeat) : '—',
          j.success ? when(j.success) : '—',
          when(j.due),
          j.error,
        ]),
      ),
    ) +
    panel(
      'Recent runs',
      table(
        ['Run', 'Job', 'Outcome', 'Duration (s)', 'Progress'],
        x.recent_runs.map((r) => [
          r.run_id,
          r.name,
          r.outcome || 'In progress',
          r.duration,
          r.detail?.unit ? r.detail.completed + ' ' + r.detail.unit : '—',
        ]),
      ),
    ) +
    panel(
      'Data providers',
      table(
        ['Source', 'Last success', 'Calls', 'Daily limit', 'Remaining', 'Paused until', 'Est. USD', 'Error'],
        x.providers.map((p) => [
          p.name,
          p.refreshed ? when(p.refreshed) : '—',
          p.calls,
          p.daily_limit || '—',
          p.remaining ?? '—',
          p.blocked > Date.now() / 1000 ? when(p.blocked) : '—',
          num(p.cost),
          p.failure || p.fallback_reason,
        ]),
      ),
    ) +
    panel(
      'Accounts',
      x.users
        .map((u) =>
          item(
            `${u.id} · ${u.tier} · ${u.verified ? 'Verified' : 'Pending'}`,
            `<button class="text-btn" data-user="${u.id}" data-change="${u.suspended ? 'restore' : 'suspend'}">${u.suspended ? 'Restore' : 'Suspend'}</button>`,
          ),
        )
        .join(''),
    ) +
    panel(
      'Feature rollout',
      table(['Feature', 'Enabled %'], Object.entries(x.flags)) +
        form(
          'admin',
          input('action', '', 'hidden', 'flag') +
            select('key', 'Feature', ['ai', 'billing', 'ads', 'events', 'prediction']) +
            input('percent', 'Exposure (%)', 'number', '0', 'min="0" max="100" required'),
          'Update rollout',
        ),
    ) +
    panel(
      'Publish to users',
      form(
        'admin',
        select('action', 'Type', ['changelog', 'announcement', 'idea']) +
          input('key', 'Title') +
          textarea('text', 'Public text', 'required'),
        'Publish',
      ),
    ) +
    panel(
      'Support',
      x.tickets
        .map(
          (t) =>
            item(t.title + ' · ' + t.body) +
            form(
              'admin',
              input('action', '', 'hidden', 'reply') +
                input('key', '', 'hidden', t.id) +
                textarea('text', 'Private response', 'required'),
              'Reply',
            ),
        )
        .join(''),
    ) +
    panel(
      'Audit',
      x.audit
        .reverse()
        .map((a) => item(when(a.at) + ' · ' + a.action))
        .join(''),
    )
  );
}

export async function render(view) {
  const u = state.user;
  const report = state.ctx.report();
  if (view === 'privacy') return risk();
  if (view === 'signIn' || (view === 'account' && !u))
    return form('login', email + password + otp, 'Sign in') + links('register', 'verify', 'recover');
  if (view === 'account') return account(u);
  if (view === 'register')
    return (
      form(
        'register',
        input('name', 'Display name') +
          email +
          password +
          input('referral', 'Optional referral code', 'text', '', ''),
        'Create account',
      ) + links('verify', 'signIn')
    );
  if (view === 'verify') return form('verify', token, 'Verify email') + links('signIn', 'recover');
  if (view === 'recover')
    return (
      form('recover', email, 'Send recovery code') +
      panel('Complete reset', form('reset', token + password + otp, 'Reset password')) +
      links('verify', 'signIn')
    );
  if (view === 'help') {
    const posts = await api('posts');
    return (
      panel(
        'Get started',
        '<p>Choose an archived report, select a signal and open a company to inspect both calculations. Recalculate with different assumptions, then save a watchlist or a private thesis.</p><button class="btn" data-action="tour">Start guided tour</button>',
      ) +
      panel(
        'Updates and ideas',
        posts
          .map((p) =>
            item(
              `${p.kind} · ${p.title} · ${p.body}`,
              u && p.kind === 'idea'
                ? `<button class="text-btn" data-vote="${p.id}">Toggle vote · ${p.votes}</button>`
                : '',
            ),
          )
          .join('') || 'No announcements yet.',
      ) +
      panel(
        'Support & feedback',
        u
          ? form(
              'ticket',
              select('category', 'Category', ['support', 'bug', 'idea']) +
                input('title', 'Subject') +
                textarea('body', 'Private message', 'required'),
              'Submit ticket',
            ) +
              (await api('workspace')).ticket
                .map((x) => item(x.title + ' · ' + (x.reply || 'Submitted'), remove('ticket', x.id)))
                .join('')
          : links('signIn'),
      ) +
      '<a href="/status" target="_blank" rel="noopener">Service status</a>'
    );
  }
  if (view === 'calendar')
    return (
      '<label class="stack">Filter by ticker or event<input type="search" id="event-find"></label><div id="events">' +
      eventList(state.market.events) +
      '</div>'
    );
  if (view === 'history') return historyPanel(state.symbol);
  if (view === 'compare')
    return report
      ? form(
          'compare',
          input(
            'symbols',
            'Two to four tickers, separated by commas',
            'text',
            state.symbol ||
              report.rows
                .slice(0, 2)
                .map((r) => r.symbol)
                .join(', '),
          ),
          'Compare',
        ) + '<div id="comparison"></div>'
      : 'Select a report first.';
  if (view === 'performance') {
    const x = await api('performance?cost_bps=' + state.cost);
    return (
      `<p>Hypothetical equal-weight USD buys from archived universes. Entry uses the first recorded close after publication. Net results include reported cash dividends and two transaction fees. Drawdown uses recorded closes. Missing outcomes suppress a cohort’s return. Benchmark ${esc(x.benchmark || 'unavailable')} uses price change only.</p>` +
      form(
        'fee',
        input(
          'cost',
          'Trading fee per side (basis points)',
          'number',
          state.cost,
          'min="0" max="500" required',
        ),
        'Update comparison',
      ) +
      table(
        ['Screen', 'Model', 'Names', 'Entry', 'Net', 'Drawdown', 'Benchmark', 'Missing'],
        x.cohorts.map((r) => [
          r.date,
          r.method,
          r.count,
          r.entry,
          pct(r.net, true),
          pct(r.drawdown),
          pct(r.benchmark, true),
          r.missing.join(', '),
        ]),
      )
    );
  }
  if (!u)
    return '<p>Sign in for private research, alerts and saved settings.</p>' + links('signIn', 'register');
  if (view === 'admin') return admin(await api('admin'));
  if (view === 'ai') {
    return (
      `<p>Generated analysis of ${esc(state.symbol)} · ${date(report.session)}. Answers may be wrong. Questions and financial evidence go to a model provider. Omit personal information.</p>` +
      (state.session.flags.prediction
        ? '<p>Experimental predictions use the latest published settings. Leave the question blank for that mode.</p>'
        : '') +
      form(
        'ai',
        select('task', 'Mode', [
          'research',
          'chat',
          ...(state.session.flags.prediction ? ['prediction'] : []),
        ]) + textarea('question', 'Ask about this company'),
        'Analyze evidence',
      ) +
      '<div id="answers"></div>'
    );
  }
  if (view === 'portfolio') {
    const p = await api('portfolio');
    return (
      '<p>Hypothetical ledger only. Trades use the latest archived close. Enter a negative quantity to sell. A dash means unresolved price or action. Totals exclude unpriced positions.</p>' +
      form(
        'portfolio',
        symbol() +
          input('quantity', 'Shares (+ buy / − sell)', 'number', '', 'required step="any"') +
          input('fee', 'Fee in listing currency', 'number', 0, 'required min="0" step="any"'),
        'Record paper trade',
      ) +
      panel(
        'Positions',
        table(
          ['Stock', 'Units', 'Value', 'P&L', 'Weight'],
          p.positions.map((r) => [
            r.symbol,
            num(r.quantity, 4),
            cash(r.value, r.currency),
            cash(r.pnl, r.currency),
            pct(r.weight),
          ]),
        ),
      ) +
      panel(
        'Exposure',
        table(
          ['Currency / sector', 'Value'],
          Object.entries({ ...p.exposure, ...p.sectors }).map(([k, v]) => [k, num(v)]),
        ),
      ) +
      panel(
        'Ledger',
        `<p>Benchmark price change since first entry · ${pct(p.benchmark, true)}</p>` +
          table(
            ['Date', 'Symbol', 'Units', 'Fill', 'Fee'],
            p.transactions.map((r) => [r.date, r.symbol, r.quantity, cash(r.price, r.currency), num(r.fee)]),
          ),
      )
    );
  }
  const data = await api('workspace');
  if (view === 'watch')
    return (
      form('watch', symbol() + input('list', 'List name', 'text', 'Saved'), 'Add to watchlist') +
      data.watch.map((x) => item(x.list + ' · ' + x.symbol, remove('watch', x.id))).join('') +
      panel(
        'Alerts',
        '<p>Enable email or in-app delivery in your profile. Valuation alerts use the combined entry limit.</p>' +
          button('account', 'Delivery settings') +
          form(
            'alert',
            symbol() +
              select('kind', 'Notify me about', [
                'below',
                'above',
                'valuation',
                'earnings',
                'dividend',
                'insider',
              ]) +
              input('threshold', 'Price for above or below', 'number', 0, 'min="0" step="any"'),
            'Create alert',
          ) +
          data.alert
            .map((x) => item(x.symbol + ' · ' + x.kind + ' ' + (x.threshold || ''), remove('alert', x.id)))
            .join(''),
      )
    );
  if (view === 'filters')
    return (
      form('filters', input('name', 'Filter name'), 'Save current screen') +
      data.filters
        .map((x) =>
          item(
            x.name + (x.dcf ? ' · ' + assumptionSummary(x.dcf) : ''),
            `<button class="text-btn" data-apply="${x.id}">Apply</button>` + remove('filters', x.id),
          ),
        )
        .join('')
    );
  if (view === 'journal')
    return (
      form(
        'journal',
        symbol() +
          input('revises', '', 'hidden', '', '') +
          textarea('hypothesis', 'Hypothesis', 'required') +
          textarea('catalysts', 'Catalysts & risks') +
          textarea('outcome', 'Outcome'),
        'Record thesis',
      ) +
      data.journal
        .reverse()
        .map((x) =>
          item(
            `${x.symbol} · ${when(x.at)}${x.revises ? ' · Revision' : ''}\n${x.hypothesis}\n${x.catalysts}\n${x.outcome}`,
            `<button class="text-btn" data-revise="${x.id}">Revise</button>`,
          ),
        )
        .join('')
    );
  if (view === 'inbox')
    return (
      links('account') +
      (data.notice
        .reverse()
        .map((x) => item(when(x.at) + ' · ' + x.subject + '\n' + x.body, remove('notice', x.id)))
        .join('') || '<p>No notifications yet.</p>')
    );
  return '';
}
