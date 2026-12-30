import { $, date, money, assumptionSummary } from './ui.js';

const percent = (ratio) => Number((ratio * 100).toFixed(2));
const ratio = (input) => Number(($(input).valueAsNumber / 100).toFixed(4));
const form = $('#dcf-form');
const dialog = $('#settings');

function example() {
  const valid = $('#margin').validity.valid;
  const limit = 100 - $('#margin').valueAsNumber;
  $('#entry-example').textContent = valid ? money(limit) : '—';
  $('#entry-meter').value = valid ? limit : 0;
}

function feedback(message, error = false) {
  $('#settings-feedback').hidden = !message;
  $('#settings-feedback').classList.toggle('loss', error);
  $('#settings-feedback').textContent = message;
}

function fill(settings) {
  $('#years').value = settings.years;
  $('#return').value = percent(settings.required_return);
  $('#margin').value = percent(settings.margin_of_safety);
  feedback('');
  example();
}

function values() {
  return {
    years: $('#years').valueAsNumber,
    required_return: ratio('#return'),
    margin_of_safety: ratio('#margin'),
  };
}

export function setupDCF({ current, recalculate, refresh, save }) {
  let busy = false;
  let target;

  function update() {
    const { report, status } = current();
    if (!status) return;
    $('#configure').disabled = false;
    $('#assumptions').textContent = assumptionSummary(
      report?.assumptions || status.active || status.defaults,
    );
    $('#restore').hidden = !report?.original_assumptions;
    $('#saved-dcf').textContent = assumptionSummary(status.defaults);
    $('#recalculate').disabled = busy || !target;
    $('#fetch-data').disabled = busy || status.running || !current().mayRefresh;
    $('#save-dcf').disabled = busy;
    $('#reset-dcf').disabled = busy;
    $('#cancel-dcf').disabled = busy;
    for (const input of form.querySelectorAll('input')) input.readOnly = busy;
  }

  $('#configure').onclick = () => {
    const { report, status } = current();
    target = report?.id;
    fill(report?.assumptions || status.active || status.defaults);
    $('#calc-help').textContent = target
      ? `Recalculate using the ${date(report.session)} close, or fetch fresh data to create a new report.`
      : 'Fetch fresh data to create a report. Recalculation is available once a report is complete.';
    update();
    dialog.showModal();
  };
  $('#cancel-dcf').onclick = () => dialog.close();
  dialog.oncancel = (e) => {
    if (busy) e.preventDefault();
  };
  $('#reset-dcf').onclick = () => fill(current().status.standard);
  form.oninput = () => {
    feedback('');
    example();
  };

  async function apply(action) {
    if (busy || !form.reportValidity()) return;
    const settings = values();
    busy = true;
    update();
    try {
      if (action === 'save') {
        feedback('Saving…');
        await save(settings);
        feedback('Saved for future scheduled runs. The current report is unchanged.');
      } else {
        const fresh = action === 'refresh';
        feedback(fresh ? 'Starting a new screen…' : 'Recalculating the saved report…');
        if (fresh) await refresh(settings);
        else await recalculate(target, settings);
        dialog.close();
      }
    } catch (e) {
      feedback(e.message, true);
    } finally {
      busy = false;
      update();
    }
  }

  $('#save-dcf').onclick = () => apply('save');
  form.onsubmit = (e) => {
    e.preventDefault();
    const action = e.submitter?.value;
    if (action === 'refresh' || target) apply(action);
  };
  return update;
}
