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
  for (const [criterion_type, decision, expected, label] of [
    ['inclusion', 'MET', 'ok', 'Requirement met'],
    ['inclusion', 'NOT_MET', 'bad', 'Requirement not met'],
    ['exclusion', 'MET', 'bad', 'Exclusion applies · barrier'],
    ['exclusion', 'NOT_MET', 'ok', 'Exclusion not met'],
    ['inclusion', 'UNKNOWN', 'warn', 'More information needed'],
    ['exclusion', 'UNKNOWN', 'warn', 'More information needed'],
  ]) {
    assert.equal(window.tone({ criterion_type, decision }), expected);
    assert.equal(window.decisionLabel({ criterion_type, decision }), label);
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
  output.innerHTML = window.evidence(['fact-a', 'missing'], { 'fact-a': fact });
  assert.equal(output.querySelectorAll('img, script').length, 0);
  assert.deepEqual(JSON.parse(output.querySelector('pre').textContent), fact);
  assert.match(output.textContent, /Unavailable: source fact missing from response/);
  assert.equal(output.querySelectorAll('.evidence').length, 2);
  assert.match(window.evidence([], {}), /No supporting fact cited/);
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

test('connect leaves normal inputs unchanged without a demo preset', async (t) => {
  const { window, document } = await loadApp(t);
  const question = document.getElementById('question');
  const topK = document.getElementById('topK');
  assert.equal(
    question.value.trim(),
    'Which type 2 diabetes trials may suit this patient, and what information needs review?',
  );
  assert.equal(topK.value, '3');
  question.value = 'My screening question';
  topK.value = '2';
  await window.connect();
  assert.equal(question.value, 'My screening question');
  assert.equal(topK.value, '2');
});

test('connect initializes a demo preset once and preserves edits on reconnect', async (t) => {
  const { window, document, state } = await loadApp(t);
  const preset = { question: 'Find trials with age and BMI requirements', top_k: 1 };
  const startup = {
    '/health': { mode: 'offline' },
    '/patients': { patients: [] },
    '/metadata': { mode: 'offline', product_demo: preset },
  };
  window.fetch = async (url) => {
    assert.ok(url in startup, `Unexpected request: ${url}`);
    return response(200, startup[url]);
  };
  state.metadata = null;
  await window.connect();
  const question = document.getElementById('question');
  const topK = document.getElementById('topK');
  assert.equal(question.value, preset.question);
  assert.equal(topK.value, '1');
  question.value = 'A different question';
  topK.value = '4';
  await window.connect();
  assert.equal(question.value, 'A different question');
  assert.equal(topK.value, '4');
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
  assert.equal(document.getElementById('patientHint').textContent, 'Patient ready.');
});

test('supporting facts show supplied values, units and dates with original records collapsed', async (t) => {
  const { window, document } = await loadApp(t);
  const fact = {
    label: 'Body Mass Index',
    resource_type: 'Observation',
    event_date: '2021-08-13T06:41:40-04:00',
    value: { type: 'Quantity', data: { value: 26.67, unit: 'kg/m2' } },
  };
  const output = document.createElement('div');
  output.innerHTML = window.evidence(['bmi'], { bmi: fact });
  assert.equal(output.querySelector('.evidence-fact-label').closest('details'), null);
  assert.equal(output.querySelector('.evidence-fact-label').textContent, 'Body Mass Index');
  assert.equal(output.querySelector('.evidence-fact-value').textContent, '26.67 kg/m2');
  assert.equal(output.querySelector('.evidence-fact-date').textContent, 'Recorded: 2021-08-13');
  assert.equal(output.querySelector('.source-record').open, false);
  assert.deepEqual(JSON.parse(output.querySelector('pre').textContent), fact);
  output.innerHTML = window.renderCriterion(
    {
      criterion_id: 'criterion-a',
      criterion_type: 'inclusion',
      criterion_text: 'Original requirement',
      decision: 'UNKNOWN',
      reason: 'No supporting fact cited.',
      method: 'rule',
      evidence_fact_ids: [],
      context_fact_ids: ['bmi'],
      missing_information: [],
      validation_warnings: [],
    },
    { bmi: fact },
  );
  const context = output.querySelector('.context-evidence');
  assert.equal(context.open, false);
  assert.match(context.querySelector('summary').textContent, /not supporting evidence/);
  assert.equal(output.querySelector('.criterion-patient .evidence'), null);
  assert.equal(context.querySelector('.source-record').open, false);
  assert.deepEqual(JSON.parse(context.querySelector('pre').textContent), fact);
});

test('fact summaries preserve zero values, coded answers and separate blood pressure components', async (t) => {
  const { window, document } = await loadApp(t);
  assert.equal(window.factValue({ type: 'Quantity', data: { value: 0, unit: 'mg' } }), '0 mg');
  assert.equal(window.factValue({ type: 'boolean', data: false }), 'false');
  assert.equal(
    window.factValue({ type: 'CodeableConcept', data: { coding: [{ display: 'Never smoker' }] } }),
    'Never smoker',
  );
  const output = document.createElement('div');
  output.innerHTML = window.factSummary({
    label: 'Blood pressure',
    event_date: null,
    components: [
      {
        code: { text: 'Systolic' },
        value: { type: 'Quantity', data: { value: 120, unit: 'mm[Hg]' } },
      },
      {
        code: { text: 'Diastolic' },
        value: { type: 'Quantity', data: { value: 80, unit: 'mm[Hg]' } },
      },
    ],
  });
  assert.deepEqual(
    Array.from(output.querySelectorAll('.evidence-fact-value'), (item) => item.textContent),
    ['Systolic: 120 mm[Hg]', 'Diastolic: 80 mm[Hg]'],
  );
  assert.equal(output.querySelector('.evidence-fact-date').textContent, 'No event date supplied');
});

test('demographic evidence shows the supplied reference age without inventing an event date', async (t) => {
  const { window, document } = await loadApp(t);
  const output = document.createElement('div');
  output.innerHTML = window.factSummary({
    resource_type: 'Patient',
    age_years_at_reference: 52,
    gender: 'male',
    birth_date: '1969-01-03',
  });
  assert.match(output.textContent, /Age at reference date: 52 years/);
  assert.match(output.textContent, /Recorded gender: male/);
  assert.match(output.textContent, /Birth date: 1969-01-03/);
  assert.doesNotMatch(output.textContent, /Recorded:|2026/);
});

test('missing evidence is explicitly unavailable rather than inferred from its identifier', async (t) => {
  const { window, document } = await loadApp(t);
  const output = document.createElement('div');
  output.innerHTML = window.evidence(['__proto__', '<img src=x>'], {});
  assert.equal(output.querySelectorAll('.evidence-unavailable').length, 2);
  assert.equal(output.querySelectorAll('.evidence-fact-value, pre, img').length, 0);
  assert.match(output.textContent, /No original record was returned/);
});

test('trial summaries keep barriers within definite answers and preserve criterion order and source decisions', async (t) => {
  const { window, document } = await loadApp(t);
  const assessment = (criterion_type, decision, criterion_id) => ({
    criterion_id,
    criterion_type,
    decision,
    criterion_text: 'Original <requirement>',
    reason: 'Backend reason, unchanged.',
    method: 'rule',
    evidence_fact_ids: [],
    context_fact_ids: [],
    missing_information: [],
    validation_warnings: [],
  });
  const trial = {
    trial_id: 'trial-a',
    brief_title: 'Trial title',
    recruitment_status: 'RECRUITING',
    screening_status: 'SCREENING_BARRIER',
    trial_snapshot_date: '2026-10-11',
    source_url: 'https://clinicaltrials.gov/study/trial-a',
    assessment_coverage: { total: 11, known: 2, unknown: 9, screening_barriers: 1 },
    criteria_assessments: [
      assessment('exclusion', 'MET', 'a'),
      assessment('inclusion', 'UNKNOWN', 'b'),
    ],
    evidence: {},
    missing_information: [],
    screening_concerns: [],
    warnings: [],
    retrieval: {},
  };
  trial.criteria_assessments[0].missing_information = [
    'Backend reason, unchanged.',
    'Confirm the medication date.',
  ];
  trial.criteria_assessments[1].missing_information = ['Backend reason, unchanged.'];
  const output = document.createElement('div');
  output.innerHTML = window.renderTrial(trial);
  assert.equal(
    output.querySelector('.trial-outcome').textContent,
    '1 screening barrier · 9 criteria need more information',
  );
  assert.equal(
    output.querySelector('.trial-coverage').textContent,
    '2 of 11 criteria have definite answers, including 1 screening barrier.',
  );
  const technicalDetails = output.querySelector('.trial-coverage').closest('details');
  assert.equal(technicalDetails.open, false);
  assert.equal(technicalDetails.querySelector('summary').textContent, 'Technical details');
  assert.equal(output.querySelector('.trial-stats'), null);
  assert.equal(output.querySelector('.trial-criteria').open, true);
  const later = document.createElement('div');
  later.innerHTML = window.renderTrial(trial, 1);
  assert.equal(later.querySelector('.trial-criteria').open, false);
  const rows = output.querySelectorAll('.criterion');
  assert.equal(rows.length, 2);
  assert.equal(rows[0].querySelector('.status').textContent, 'Exclusion applies · barrier');
  assert.equal(rows[0].querySelector('.status').title, 'MET');
  assert.equal(rows[1].querySelector('.status').textContent, 'More information needed');
  assert.equal(rows[1].querySelector('.status').title, 'UNKNOWN');
  assert.equal(
    rows[0].querySelector('.criterion-reason').textContent,
    'Backend reason, unchanged.',
  );
  assert.equal(
    rows[0].querySelector('.criterion-needed').textContent,
    'Needed: Confirm the medication date.',
  );
  assert.equal(rows[1].querySelector('.criterion-needed'), null);
  assert.deepEqual(trial.criteria_assessments[0].missing_information, [
    'Backend reason, unchanged.',
    'Confirm the medication date.',
  ]);
  assert.match(
    rows[0].querySelector('.criterion-requirement').textContent,
    /Trial requirement.*Original <requirement>/,
  );
  assert.match(
    rows[1].querySelector('.criterion-patient').textContent,
    /Patient facts.*No supporting fact cited/,
  );
  assert.equal(output.querySelector('requirement'), null);
});

test('patient hints track loading, missing selection and a failed patient read', async (t) => {
  const { window, document } = await loadApp(t);
  const hint = document.getElementById('patientHint');
  await window.selectPatient('');
  assert.equal(hint.textContent, 'Choose a patient to begin.');
  let finish;
  window.fetch = () =>
    new Promise((resolve) => {
      finish = resolve;
    });
  const loading = window.selectPatient('missing');
  assert.equal(hint.textContent, 'Loading the selected patient…');
  finish(response(404, { detail: 'Patient missing' }));
  await loading;
  assert.match(hint.textContent, /Patient unavailable/);
  assert.equal(document.getElementById('runBtn').disabled, true);
});
