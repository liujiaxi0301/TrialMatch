'use strict';
const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const state = {
  patients: [],
  patient: null,
  metadata: null,
  selected: '',
  busy: false,
  job: null,
  json: null,
  filename: 'response.json',
  selection: 0,
};
const statusNames = {
  SCREENING_BARRIER: 'Screening barrier',
  NEEDS_MORE_INFORMATION: 'More information needed',
  POTENTIAL_MATCH_FOR_REVIEW: 'Potential match · review required',
};
function setControls() {
  const ready = Boolean(state.patient) && !state.busy;
  ['question', 'topK', 'runBtn', 'patientJsonBtn'].forEach((id) => ($(id).disabled = !ready));
  document.querySelectorAll('[data-question]').forEach((button) => (button.disabled = !ready));
  $('retrievalModel').disabled = !ready || state.metadata?.mode !== 'live';
  $('patientSelect').disabled = state.busy || !state.patients.length;
  $('patientSearch').disabled = state.busy || !state.patients.length;
  $('metadataBtn').disabled = !state.metadata;
}
async function api(path, options = {}) {
  // Retry temporary read failures, never a screening submission or cancelled request.
  const attempts = (options.method || 'GET').toUpperCase() === 'GET' ? 3 : 1;
  for (let attempt = 1; ; attempt++) {
    try {
      const response = await fetch(path, {
        credentials: 'same-origin',
        ...options,
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'XMLHttpRequest',
          ...options.headers,
        },
      });
      if (response.status === 401 || response.status === 403) {
        const error = new Error(
          response.status === 401
            ? 'Your login has expired. Refresh this page to sign in again.'
            : 'This account does not have access. Use an approved team account.',
        );
        error.status = response.status;
        throw error;
      }
      let body;
      try {
        body = await response.json();
      } catch {
        const error = new Error(
          `Backend returned an unreadable response (HTTP ${response.status}).`,
        );
        error.status = response.status;
        throw error;
      }
      if (!response.ok) {
        const error = new Error(
          typeof body.detail === 'string'
            ? body.detail
            : JSON.stringify(body.detail || body.errors || body),
        );
        error.body = body;
        error.status = response.status;
        throw error;
      }
      return body;
    } catch (error) {
      const temporary = error instanceof TypeError || [502, 503, 504].includes(error.status);
      if (!temporary || attempt >= attempts || options.signal?.aborted) throw error;
      await new Promise((resolve) => setTimeout(resolve, attempt * 2000));
    }
  }
}
function jsonDialog(
  title,
  data,
  filename,
  note = 'Actual backend data. All patient records in this demonstration are synthetic.',
) {
  state.json = data;
  state.filename = filename;
  $('dialogTitle').textContent = title;
  $('dialogNote').textContent = note;
  $('jsonPreview').textContent = JSON.stringify(data, null, 2);
  $('dataDialog').showModal();
}
function clearResults() {
  window.TrialMatchReview?.clear();
  $('results').hidden = true;
  $('results').innerHTML = '';
  $('emptyState').hidden = false;
  $('error').textContent = '';
}
function patientOptions() {
  const search = $('patientSearch').value.trim().toLowerCase();
  const matches = state.patients.filter((p) => p.patient_id.toLowerCase().includes(search));
  $('patientSelect').innerHTML =
    matches
      .map(
        (p) =>
          `<option value="${esc(p.patient_id)}">${esc(p.patient_id.slice(0, 8))}… · ${esc(p.age_years_at_reference ?? '?')} years · ${esc(p.gender)}</option>`,
      )
      .join('') || '<option value="">No matching patients</option>';
  $('patientCount').textContent = `${matches.length} of ${state.patients.length} patients`;
  if (matches.some((p) => p.patient_id === state.selected))
    $('patientSelect').value = state.selected;
  return $('patientSelect').value;
}
async function selectPatient(id) {
  const version = ++state.selection;
  state.selected = id;
  state.patient = null;
  clearResults();
  $('reconnect').hidden = true;
  setControls();
  $('patientCard').textContent = id ? 'Loading patient record…' : 'No patient matches your search.';
  $('contextPill').textContent = 'No patient selected';
  $('patientHint').textContent = id
    ? 'Loading the selected patient…'
    : 'Choose a patient to begin.';
  if (!id) return;
  try {
    const p = await api(`/patients/${encodeURIComponent(id)}`);
    if (version !== state.selection) return;
    state.patient = p;
    const d = p.demographics;
    $('patientCard').innerHTML =
      `<div class="patient-heading"><div class="patient-avatar">S</div><div><h3>Synthetic patient</h3><p>${esc(d.age_years_at_reference)} years · ${esc(d.gender)}</p></div></div><details class="patient-id-details"><summary>Patient ID</summary><code class="small-code">${esc(p.patient_id)}</code></details><div class="panel-note"><span class="mini-label">Reference date</span><strong>${esc(p.reference_date)}</strong><p>Historical record; this is not a current enrollment assessment.</p></div>${d.deceased_date ? `<p class="warning-list">Source death date: ${esc(d.deceased_date)}. Review relative to the reference date.</p>` : ''}<details class="source-records"><summary>Source records</summary><div class="source-records-body">${[
        ['Conditions', p.conditions?.length],
        ['Observations', p.observations?.length],
        ['Medication requests', p.medications?.requests?.length],
        ['Procedures', p.procedures?.length],
      ]
        .map(
          ([name, count]) =>
            `<div class="record-count"><span>${name}</span><strong>${count ?? 0}</strong></div>`,
        )
        .join(
          '',
        )}<p class="source-tiny">A record count is not evidence that a trial criterion is met. Use the linked facts in each assessment.</p></div></details>`;
    $('contextPill').textContent = `Patient ${id.slice(0, 8)}… attached`;
    $('patientHint').textContent = 'Patient ready.';
  } catch (error) {
    if (version === state.selection) {
      $('patientCard').textContent = 'Patient could not be loaded.';
      $('patientHint').textContent =
        'Patient unavailable. Retry the connection or choose another patient.';
      $('error').textContent = error.message;
      $('reconnect').hidden = false;
    }
  }
  if (version === state.selection) setControls();
}
async function connect() {
  $('reconnect').hidden = true;
  $('error').textContent = '';
  $('connection').textContent = 'Connecting…';
  $('patientHint').textContent = 'Loading patients…';
  try {
    const [health, list, metadata] = await Promise.all([
      api('/health'),
      api('/patients'),
      api('/metadata'),
    ]);
    state.patients = list.patients;
    if (!state.metadata && metadata.product_demo) {
      $('question').value = metadata.product_demo.question;
      $('topK').value = String(metadata.product_demo.top_k);
    }
    state.metadata = metadata;
    $('retrievalModelField').hidden = health.mode !== 'live';
    $('connection').textContent = `${health.mode.toUpperCase()} · connected`;
    $('connection').className = `demo-dot mode-${health.mode}`;
    $('modeBanner').textContent =
      health.mode === 'live'
        ? 'Live screening · Gemini assesses criteria for both retrieval options.'
        : 'Offline preview · Rules only; no AI screening.';
    const first = patientOptions();
    await selectPatient(first);
  } catch (error) {
    $('connection').textContent = 'Backend unavailable';
    $('patientHint').textContent = 'Patients unavailable. Retry the backend connection.';
    $('error').textContent = `Cannot connect: ${error.message}`;
    $('reconnect').hidden = false;
    setControls();
  }
}
function warnings(items, error = false) {
  return items?.length
    ? `<details class="warning-list ${error ? 'error-list' : ''}" ${error ? 'open' : ''}><summary>${error ? 'Run errors' : 'Scope & warnings'}</summary><div>${items.map((x) => `<p>${esc(typeof x === 'string' ? x : `${x.code}: ${x.message}`)}</p>`).join('')}</div></details>`
    : '';
}
function tone(a) {
  return a.decision === 'UNKNOWN'
    ? 'warn'
    : (a.criterion_type === 'exclusion') === (a.decision === 'MET')
      ? 'bad'
      : 'ok';
}
function decisionLabel(assessment) {
  if (assessment.decision === 'UNKNOWN') return 'More information needed';
  if (assessment.criterion_type === 'exclusion')
    return assessment.decision === 'MET' ? 'Exclusion applies · barrier' : 'Exclusion not met';
  return assessment.decision === 'MET' ? 'Requirement met' : 'Requirement not met';
}
function codeLabel(code) {
  return code?.text || code?.coding?.find((item) => item.display)?.display || '';
}
function factValue(value) {
  if (value == null) return '';
  const data = typeof value === 'object' && 'data' in value ? value.data : value;
  if (data == null) return '';
  if (typeof data !== 'object') return String(data);
  if (data.value != null)
    return [data.comparator, data.value, data.unit || data.code]
      .filter((part) => part != null && part !== '')
      .join(' ');
  return codeLabel(data);
}
function factSummary(fact) {
  const label = fact.label || codeLabel(fact.code) || fact.resource_type || 'Patient fact';
  const values = [];
  const value = factValue(fact.value);
  if (value) values.push(value);
  for (const component of fact.components || []) {
    const value = factValue(component.value);
    if (value) values.push([codeLabel(component.code), value].filter(Boolean).join(': '));
  }
  if (fact.resource_type === 'Patient') {
    if (fact.age_years_at_reference != null)
      values.push(`Age at reference date: ${fact.age_years_at_reference} years`);
    if (fact.gender) values.push(`Recorded gender: ${fact.gender}`);
  }
  const date = fact.event_date
    ? `Recorded: ${fact.event_date.slice(0, 10)}`
    : fact.resource_type === 'Patient' && fact.birth_date
      ? `Birth date: ${fact.birth_date}`
      : 'No event date supplied';
  return `<div class="evidence-fact-label">${esc(label)}</div>${values.map((text) => `<div class="evidence-fact-value">${esc(text)}</div>`).join('')}<p class="evidence-fact-date">${esc(date)}</p>`;
}
function evidence(ids, ledger) {
  if (!ids?.length) return '<p class="small muted">No supporting fact cited.</p>';
  const facts = ids
    .map((id) => {
      const fact = Object.hasOwn(ledger, id) ? ledger[id] : null;
      const summary = fact
        ? factSummary(fact)
        : '<p class="evidence-unavailable">Unavailable: source fact missing from response.</p>';
      return `<div class="evidence">${summary}<details class="source-record"><summary>View original record</summary><p class="small-code">${esc(id)}</p>${fact ? `<pre>${esc(JSON.stringify(fact, null, 2))}</pre>` : '<p>No original record was returned for this citation.</p>'}</details></div>`;
    })
    .join('');
  return `<div class="evidence-list">${facts}</div>`;
}
function sourceLink(url) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'https:' && parsed.hostname === 'clinicaltrials.gov')
      return `<a class="source-link" href="${esc(parsed.href)}" target="_blank" rel="noopener">ClinicalTrials.gov source</a>`;
  } catch {
    // Invalid source URLs are not rendered as links.
  }
  return '';
}
function renderCriterion(assessment, ledger) {
  const missing = assessment.missing_information.filter(
    (item) => item.trim() !== assessment.reason.trim(),
  );
  return `<div class="criterion">
    <div class="criterion-comparison">
      <section class="criterion-requirement"><h4>Trial requirement <span class="criterion-type">${esc(assessment.criterion_type.toUpperCase())}</span></h4><p>${esc(assessment.criterion_text)}</p></section>
      <section class="criterion-patient"><h4>Patient facts</h4>${evidence(assessment.evidence_fact_ids, ledger)}</section>
    </div>
    <div class="criterion-assessment">
      <div class="criterion-head"><h4>Assessment</h4><span class="status ${tone(assessment)}" title="${esc(assessment.decision)}">${esc(decisionLabel(assessment))}</span></div>
      <p class="criterion-reason">${esc(assessment.reason)}</p>
    </div>
    ${warnings(assessment.validation_warnings)}
    ${missing.length ? `<p class="criterion-needed"><strong>Needed:</strong> ${missing.map(esc).join('; ')}</p>` : ''}
    ${assessment.context_fact_ids.length ? `<details class="context-evidence"><summary>Context only (not supporting evidence)</summary>${evidence(assessment.context_fact_ids, ledger)}</details>` : ''}
    <details class="criterion-details"><summary>Details</summary><p class="small-code">${esc(assessment.criterion_id)} · method: ${esc(assessment.method)}</p></details>
  </div>`;
}
function renderTrial(trial, index = 0) {
  const coverage = trial.assessment_coverage;
  const barriers = coverage.screening_barriers;
  return `<article class="trial-card">
    <div class="trial-top">
      <div class="trial-id">${esc(trial.trial_id)} · ${esc(trial.recruitment_status)}</div>
      <div class="trial-title-row"><h3>${esc(trial.brief_title || trial.trial_id)}</h3><span class="status ${trial.screening_status === 'SCREENING_BARRIER' ? 'bad' : trial.screening_status === 'NEEDS_MORE_INFORMATION' ? 'warn' : 'ok'}">${esc(statusNames[trial.screening_status] || trial.screening_status)}</span></div>
      <p class="trial-outcome">${esc(barriers)} screening barrier${barriers === 1 ? '' : 's'} · ${esc(coverage.unknown)} ${coverage.unknown === 1 ? 'criterion needs' : 'criteria need'} more information</p>
      <p>Snapshot: ${esc(trial.trial_snapshot_date)} · ${sourceLink(trial.source_url)}</p>
      ${warnings(trial.warnings)}
    </div>
    <details class="trial-criteria" ${index === 0 ? 'open' : ''}><summary>Criteria & evidence · ${trial.criteria_assessments.length}</summary><div class="criteria">${trial.criteria_assessments.map((assessment) => renderCriterion(assessment, trial.evidence)).join('')}</div></details>
    <details><summary>Missing information & screening concerns</summary><div class="criteria">${[...trial.missing_information, ...trial.screening_concerns].map((text) => `<p>${esc(text)}</p>`).join('') || '<p>None listed by the backend.</p>'}</div></details>
    <details><summary>Technical details</summary><div class="criteria"><p class="trial-coverage">${esc(coverage.known)} of ${esc(coverage.total)} criteria have definite answers${barriers ? `, including ${esc(barriers)} screening barrier${barriers === 1 ? '' : 's'}` : ''}.</p><p class="small">Criterion satisfaction score: ${esc(trial.match_score ?? '—')} / 100. Not an enrollment probability; it does not override a screening barrier.</p><pre>${esc(JSON.stringify(trial.retrieval, null, 2))}</pre></div></details>
  </article>`;
}
function renderScreen(data) {
  $('results').innerHTML = `
    <div class="result-heading"><div><h2>Screening results</h2><div class="result-caption">${data.mode === 'live' ? 'Live screening' : 'Offline preview'} · Patient reference date: ${esc(data.patient_reference_date)}${data.result_status === 'PARTIAL' ? ' · Partial results' : data.result_status === 'ERROR' ? ' · Screening failed' : ''}</div></div><button class="quiet" id="responseJson">Export / view JSON</button></div>
    <p class="question-echo">${esc(data.candidate_trials.length)} candidate trial(s) · Patient ${esc(data.patient_id.slice(0, 8))}…</p>
    ${warnings(data.errors, true)}
    <details class="run-summary"><summary>Screening summary</summary><div class="answer-summary"><p class="question-response">${esc(data.answer)}</p></div></details>
    ${warnings(data.warnings)}
    ${data.candidate_trials.length ? data.candidate_trials.map(renderTrial).join('') : '<div class="empty-state"><h3>No candidate trials returned</h3><p>This does not establish ineligibility for all trials.</p></div>'}`;
  $('responseJson').addEventListener('click', () =>
    jsonDialog('Actual screening response', data, `screen-${data.run_id}.json`),
  );
  window.TrialMatchReview.mount(data, $('results'), jsonDialog);
}
const terminalJobStates = new Set(['succeeded', 'failed', 'cancelled']);
function updateJobProgress(job) {
  const label = job.cancelRequested
    ? 'Cancelling'
    : { queued: 'Queued', running: 'Screening', cancelling: 'Cancelling' }[job.response?.status] ||
      'Submitting';
  $('progressText').textContent = `${label} · ${Math.floor((Date.now() - job.started) / 1000)}s`;
}
async function cancelScreen(reason = 'user') {
  const job = state.job;
  if (!job || job.cancelling || terminalJobStates.has(job.response?.status)) return;
  job.cancelRequested = true;
  job.cancelReason = reason;
  updateJobProgress(job);
  // A cancellation during submission is sent as soon as the server returns its job ID.
  if (!job.id) return;
  job.cancelling = true;
  $('cancelBtn').disabled = true;
  try {
    const response = await api(`/screen/jobs/${encodeURIComponent(job.id)}/cancel`, {
      method: 'POST',
    });
    if (!terminalJobStates.has(job.response?.status)) job.response = response;
  } catch (error) {
    if (state.job === job) {
      job.cancelRequested = false;
      $('error').textContent =
        `Cancellation could not be confirmed: ${error.message}. You can try Cancel again; the task may still be running.`;
    }
  } finally {
    job.cancelling = false;
    if (state.job === job) $('cancelBtn').disabled = false;
  }
}
async function run() {
  if (state.busy || !state.patient) return;
  const question = $('question').value.trim();
  if (!question) {
    $('error').textContent = 'Enter a screening question.';
    return;
  }
  clearResults();
  $('emptyState').hidden = true;
  state.busy = true;
  setControls();
  const job = { id: null, response: null, started: Date.now(), cancelRequested: false };
  state.job = job;
  $('progress').hidden = false;
  $('cancelBtn').disabled = false;
  let outcome = 'error';
  window.dispatchEvent(new CustomEvent('trialmatch:activity', { detail: 'start' }));
  updateJobProgress(job);
  const timer = setInterval(() => updateJobProgress(job), 1000);
  // The server limits queue waiting and execution to five minutes each.
  const timeout = setTimeout(() => cancelScreen('timeout'), 610000);
  try {
    job.response = await api('/screen/jobs', {
      method: 'POST',
      body: JSON.stringify({
        patient_id: state.patient.patient_id,
        question,
        top_k: Number($('topK').value),
        ...(state.metadata.mode === 'live' ? { retrieval_model: $('retrievalModel').value } : {}),
      }),
    });
    job.id = job.response.job_id;
    if (job.cancelRequested) await cancelScreen(job.cancelReason);
    while (!terminalJobStates.has(job.response.status)) {
      updateJobProgress(job);
      await new Promise((resolve) => setTimeout(resolve, 1000));
      if (terminalJobStates.has(job.response.status)) break;
      try {
        const response = await api(`/screen/jobs/${encodeURIComponent(job.id)}`);
        // Cancellation may finish while this status request is still in flight.
        if (!terminalJobStates.has(job.response.status)) job.response = response;
      } catch (error) {
        if (!terminalJobStates.has(job.response.status)) throw error;
      }
    }
    const { status, result, error } = job.response;
    $('error').textContent = '';
    if (status === 'cancelled') {
      outcome = 'cancelled';
      $('error').textContent =
        job.cancelReason === 'timeout'
          ? 'Screening timed out and the backend task was cancelled. No eligibility conclusion was made.'
          : 'Screening cancelled. No eligibility conclusion was made.';
      $('emptyState').hidden = false;
    } else {
      if (result) {
        renderScreen(result);
        $('results').hidden = false;
      }
      if (status === 'failed') {
        $('error').textContent =
          `Screening failed${error?.status_code ? ` (HTTP ${error.status_code})` : ''}: ${error?.message || 'No eligibility conclusion was made.'}`;
        if (!result) $('emptyState').hidden = false;
      } else outcome = 'complete';
    }
  } catch (error) {
    $('error').textContent =
      error.status === 404 && job.id
        ? 'This screening task is unavailable or has expired. No eligibility conclusion was made.'
        : `Request failed${error.status ? ` (HTTP ${error.status})` : ''}: ${error.message}${job.id ? ` The status of job ${job.id} could not be confirmed; it may still be running.` : ''}`;
    $('emptyState').hidden = false;
  } finally {
    window.dispatchEvent(new CustomEvent('trialmatch:activity', { detail: outcome }));
    clearInterval(timer);
    clearTimeout(timeout);
    state.busy = false;
    state.job = null;
    $('progress').hidden = true;
    setControls();
  }
}
$('retrievalModel').addEventListener('change', clearResults);
$('queryForm').addEventListener('submit', (event) => {
  event.preventDefault();
  run();
});
$('cancelBtn').addEventListener('click', () => cancelScreen());
$('patientSearch').addEventListener('input', () => {
  const id = patientOptions();
  if (id !== state.selected) selectPatient(id);
});
$('patientSelect').addEventListener('change', (event) => selectPatient(event.target.value));
document.querySelectorAll('[data-question]').forEach((button) =>
  button.addEventListener('click', () => {
    $('question').value = button.dataset.question;
  }),
);
$('patientJsonBtn').addEventListener('click', () =>
  jsonDialog(
    'Normalized patient record',
    state.patient,
    `patient-${state.patient.patient_id}.json`,
  ),
);
$('metadataBtn').addEventListener('click', () =>
  jsonDialog('Dataset versions and scope', state.metadata, 'data-versions.json'),
);
$('reconnect').addEventListener('click', connect);
$('closeDialog').addEventListener('click', () => $('dataDialog').close());
$('downloadBtn').addEventListener('click', () => {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(state.json, null, 2)], { type: 'application/json' }),
  );
  const a = document.createElement('a');
  a.href = url;
  a.download = state.filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
connect();
