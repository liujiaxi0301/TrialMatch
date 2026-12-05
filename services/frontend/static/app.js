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
const retrievalNames = { gemini: 'Gemini', finetuned: 'Fine-tuned BioClinical', bm25: 'BM25' };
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
  } catch (error) {
    if (version === state.selection) {
      $('patientCard').textContent = 'Patient could not be loaded.';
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
  try {
    const [health, list, metadata] = await Promise.all([
      api('/health'),
      api('/patients'),
      api('/metadata'),
    ]);
    state.patients = list.patients;
    state.metadata = metadata;
    $('retrievalModelField').hidden = health.mode !== 'live';
    $('connection').textContent = `${health.mode.toUpperCase()} · connected`;
    $('connection').className = `demo-dot mode-${health.mode}`;
    $('modeBanner').textContent =
      health.mode === 'live'
        ? 'Live mode · Choose a retrieval model. Gemini assesses criteria for both choices. Historical data; results require review.'
        : 'Offline preview · BM25 retrieval + rules. No LLM is called; unsupported criteria stay unknown.';
    const first = patientOptions();
    await selectPatient(first);
  } catch (error) {
    $('connection').textContent = 'Backend unavailable';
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
function evidence(ids, ledger, title) {
  if (!ids?.length) return `<p class="small muted">${title}: none cited.</p>`;
  return `<details class="compact-details"><summary>${title} · ${ids.length} fact(s)</summary>${ids.map((id) => `<div class="evidence"><strong>${esc(id)}</strong><pre>${esc(JSON.stringify(ledger[id] || { warning: 'Source fact missing from response' }, null, 2))}</pre></div>`).join('')}</details>`;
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
function renderScreen(data) {
  $('results').innerHTML =
    `<div class="result-heading"><div><h2>Screening results</h2><div class="result-caption">${esc(data.mode.toUpperCase())} · ${esc(data.result_status)} · ${esc(retrievalNames[data.provenance?.retrieval_model] || data.provenance?.embedding_model || 'BM25')} retrieval · Reference ${esc(data.patient_reference_date)}</div></div><button class="quiet" id="responseJson">Export / view JSON</button></div><p class="question-echo">${esc(data.candidate_trials.length)} candidate trial(s) · Patient ${esc(data.patient_id.slice(0, 8))}…</p>${warnings(data.errors, true)}<details class="run-summary"><summary>Screening summary</summary><div class="answer-summary"><p class="question-response">${esc(data.answer)}</p></div></details>${warnings(data.warnings)}${data.candidate_trials.length ? '' : '<div class="empty-state"><h3>No candidate trials returned</h3><p>This does not establish ineligibility for all trials.</p></div>'}${data.candidate_trials.map((t) => `<article class="trial-card"><div class="trial-top"><div class="trial-id">${esc(t.trial_id)} · ${esc(t.recruitment_status)}</div><div class="trial-title-row"><h3>${esc(t.brief_title || t.trial_id)}</h3><span class="status ${t.screening_status === 'SCREENING_BARRIER' ? 'bad' : t.screening_status === 'NEEDS_MORE_INFORMATION' ? 'warn' : 'ok'}">${esc(statusNames[t.screening_status] || t.screening_status)}</span></div><p>Snapshot: ${esc(t.trial_snapshot_date)} · ${sourceLink(t.source_url)}</p><div class="trial-stats"><span><strong>${t.assessment_coverage.known}</strong>known</span><span><strong>${t.assessment_coverage.unknown}</strong>unknown</span><span><strong>${t.assessment_coverage.screening_barriers}</strong>barriers</span></div>${warnings(t.warnings)}</div><details><summary>Criteria & evidence · ${t.criteria_assessments.length}</summary><div class="criteria">${t.criteria_assessments.map((a) => `<div class="criterion"><div class="criterion-head"><span><span class="criterion-type">${esc(a.criterion_type.toUpperCase())}</span>${esc(a.criterion_text)}</span><span class="status ${tone(a)}">${esc(a.decision)}${a.criterion_type === 'exclusion' && a.decision === 'MET' ? ' · exclusion triggered' : ''}</span></div><p>${esc(a.reason)}</p><p class="small-code">${esc(a.criterion_id)} · method: ${esc(a.method)}</p>${warnings(a.validation_warnings)}${evidence(a.evidence_fact_ids, t.evidence, 'Supporting evidence')}${evidence(a.context_fact_ids, t.evidence, 'Context considered (not proof of the decision)')}${a.missing_information.length ? `<p><strong>Needed:</strong> ${a.missing_information.map(esc).join('; ')}</p>` : ''}</div>`).join('')}</div></details><details><summary>Missing information & screening concerns</summary><div class="criteria">${[...t.missing_information, ...t.screening_concerns].map((x) => `<p>${esc(x)}</p>`).join('') || '<p>None listed by the backend.</p>'}</div></details><details><summary>Technical details</summary><div class="criteria"><p class="small">Criterion satisfaction score: ${esc(t.match_score ?? '—')} / 100. Not an enrollment probability; it does not override a screening barrier.</p><pre>${esc(JSON.stringify(t.retrieval, null, 2))}</pre></div></details></article>`).join('')}<div class="result-end">Inclusion MET is favorable. Exclusion MET is a barrier. UNKNOWN must not be interpreted as absence.<br>All results require review. Data and model failures are not patient ineligibility.</div>`;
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
