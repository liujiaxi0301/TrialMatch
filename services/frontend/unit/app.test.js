const assert = require('node:assert/strict');
const { test } = require('node:test');
const { loadApp, response } = require('./dom');

test('HTML escaping preserves text and handles missing values', async (t) => {
  const app = await loadApp(t);
  const esc = app.evaluate('esc');
  assert.equal(esc('<img title="x"> & \'y\''), '&lt;img title=&quot;x&quot;&gt; &amp; &#39;y&#39;');
  assert.equal(esc(null), '');
  assert.equal(esc(undefined), '');
  assert.equal(esc(0), '0');
});

test('criterion tones distinguish inclusion, exclusion and uncertainty', async (t) => {
  const { window } = await loadApp(t);
  for (const [criterion_type, decision, expected] of [
    ['inclusion', 'MET', 'ok'],
    ['inclusion', 'NOT_MET', 'bad'],
    ['exclusion', 'MET', 'bad'],
    ['exclusion', 'NOT_MET', 'ok'],
    ['inclusion', 'UNKNOWN', 'warn'],
    ['exclusion', 'UNKNOWN', 'warn'],
  ]) {
    assert.equal(window.tone({ criterion_type, decision }), expected);
  }
});

test('source links allow only HTTPS ClinicalTrials.gov URLs', async (t) => {
  const { window, document } = await loadApp(t);
  const output = document.createElement('div');
  output.innerHTML = window.sourceLink('https://clinicaltrials.gov/study/NCT00000001');
  assert.equal(output.querySelector('a').hostname, 'clinicaltrials.gov');
  assert.equal(output.querySelector('a').rel, 'noopener');
  for (const url of [
    'http://clinicaltrials.gov/',
    'https://clinicaltrials.gov.evil.test/',
    'javascript:alert(1)',
    'not a URL',
  ]) {
    assert.equal(window.sourceLink(url), '');
  }
});

test('evidence rendering escapes source text and identifies absent facts', async (t) => {
  const { window, document } = await loadApp(t);
  const output = document.createElement('div');
  const fact = { value: '<img src=x onerror=alert(1)>', patient_id: 'patient-a' };
  output.innerHTML = window.evidence(
    ['fact-a', 'missing'],
    { 'fact-a': fact },
    'Supporting evidence',
  );
  assert.equal(output.querySelectorAll('img, script').length, 0);
  assert.deepEqual(JSON.parse(output.querySelector('pre').textContent), fact);
  assert.match(output.textContent, /Source fact missing from response/);
  assert.match(window.evidence([], {}, 'Supporting evidence'), /none cited/);
});

test('GET retries transient HTTP and network failures before returning JSON', async (t) => {
  const { window } = await loadApp(t);
  const delays = [];
  t.mock.method(window, 'setTimeout', (resolve, delay) => {
    delays.push(delay);
    resolve();
  });
  let attempts = 0;
  const fetch = t.mock.fn(async () => {
    attempts++;
    if (attempts === 1) return response(503, { detail: 'Not ready' });
    if (attempts === 2) throw new window.TypeError('Network failure');
    return response(200, { ready: true });
  });
  window.fetch = fetch;
  assert.deepEqual(await window.api('/ready'), { ready: true });
  assert.equal(fetch.mock.callCount(), 3);
  assert.deepEqual(delays, [2000, 4000]);
  assert.equal(fetch.mock.calls[0].arguments[1].credentials, 'same-origin');
});

test('GET stops after three transient failures', async (t) => {
  const { window } = await loadApp(t);
  t.mock.method(window, 'setTimeout', (resolve) => resolve());
  window.fetch = t.mock.fn(async () => response(504, { detail: 'Timed out' }));
  await assert.rejects(window.api('/patients'), { status: 504, message: 'Timed out' });
  assert.equal(window.fetch.mock.callCount(), 3);
});

test('screening POST is never retried and retains the backend error body', async (t) => {
  const { window } = await loadApp(t);
  const body = { detail: 'Provider unavailable', result_status: 'ERROR' };
  window.fetch = t.mock.fn(async () => response(503, body));
  await assert.rejects(window.api('/screen', { method: 'POST', body: '{}' }), (error) => {
    assert.equal(error.status, 503);
    assert.strictEqual(error.body, body);
    return true;
  });
  assert.equal(window.fetch.mock.callCount(), 1);
});

test('validation and authorization failures are not retried', async (t) => {
  const { window } = await loadApp(t);
  for (const status of [401, 403, 404, 422]) {
    window.fetch = t.mock.fn(async () => response(status, { detail: 'Rejected' }));
    await assert.rejects(window.api('/patients'), (error) => error.status === status);
    assert.equal(window.fetch.mock.callCount(), 1);
  }
});

test('a cancelled GET does not schedule a retry', async (t) => {
  const { window } = await loadApp(t);
  const controller = new window.AbortController();
  window.fetch = t.mock.fn(async () => {
    controller.abort();
    throw new window.TypeError('Cancelled');
  });
  const timer = t.mock.method(window, 'setTimeout', () => assert.fail('Unexpected retry'));
  await assert.rejects(window.api('/patients', { signal: controller.signal }), /Cancelled/);
  assert.equal(window.fetch.mock.callCount(), 1);
  assert.equal(timer.mock.callCount(), 0);
});

test('malformed JSON is reported as unreadable, not a successful response', async (t) => {
  const { window } = await loadApp(t);
  window.fetch = t.mock.fn(async () => ({
    status: 200,
    ok: true,
    json: async () => {
      throw new SyntaxError('Invalid JSON');
    },
  }));
  await assert.rejects(window.api('/patients'), /unreadable response \(HTTP 200\)/);
  assert.equal(window.fetch.mock.callCount(), 1);
});

test('controls require a loaded patient and an idle request; model choice requires live mode', async (t) => {
  const { window, document, state } = await loadApp(t);
  const run = document.getElementById('runBtn');
  const model = document.getElementById('retrievalModel');
  assert.equal(run.disabled, true);
  state.patient = { patient_id: 'patient-a' };
  window.setControls();
  assert.equal(run.disabled, false);
  assert.equal(model.disabled, true);
  state.metadata.mode = 'live';
  window.setControls();
  assert.equal(model.disabled, false);
  state.busy = true;
  window.setControls();
  assert.equal(run.disabled, true);
  assert.equal(model.disabled, true);
});

test('patient filtering preserves the selected match and returns empty for no matches', async (t) => {
  const { window, document, state } = await loadApp(t);
  state.patients = [
    { patient_id: 'patient-a', gender: 'female' },
    { patient_id: 'patient-b', gender: 'male' },
  ];
  state.selected = 'patient-b';
  document.getElementById('patientSearch').value = ' PATIENT ';
  assert.equal(window.patientOptions(), 'patient-b');
  document.getElementById('patientSearch').value = 'missing';
  assert.equal(window.patientOptions(), '');
  assert.equal(document.getElementById('patientCount').textContent, '0 of 2 patients');
});

test('a late patient response cannot replace the more recent selection', async (t) => {
  const { window, document, state } = await loadApp(t);
  const pending = {};
  window.fetch = (url) =>
    new Promise((resolve) => {
      pending[url] = resolve;
    });
  const first = window.selectPatient('patient-a');
  const second = window.selectPatient('patient-b');
  const patient = (id) => ({
    patient_id: id,
    reference_date: '2021-11-30',
    demographics: { age_years_at_reference: 50, gender: 'female' },
  });
  pending['/patients/patient-b'](response(200, patient('patient-b')));
  await second;
  pending['/patients/patient-a'](response(200, patient('patient-a')));
  await first;
  assert.equal(state.patient.patient_id, 'patient-b');
  assert.match(document.getElementById('patientCard').textContent, /patient-b/);
});
