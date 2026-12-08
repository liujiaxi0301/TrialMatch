const assert = require('node:assert/strict');
const { test } = require('node:test');
const { createDom } = require('./dom');

function setup(t) {
  const dom = createDom(t, '<section id="results"><div class="result-heading"></div></section>');
  const response = {
    run_id: 'run-a',
    patient_id: 'patient-a',
    patient_reference_date: '2021-11-30',
    candidate_trials: ['trial-a', 'trial-b'].map((trial_id) => ({
      trial_id,
      criteria_assessments: [
        { criterion_id: 'criterion-1', criterion_type: 'inclusion', decision: 'UNKNOWN' },
      ],
    })),
  };
  const container = dom.document.getElementById('results');
  for (let i = 0; i < 2; i++) {
    container.insertAdjacentHTML(
      'beforeend',
      '<article class="trial-card"><div class="trial-top"></div><div class="criterion"></div></article>',
    );
  }
  dom.load('review.js');
  const showJson = t.mock.fn();
  dom.window.TrialMatchReview.mount(response, container, showJson);
  const rows = [...container.querySelectorAll('.human-review')];
  return {
    ...dom,
    response,
    container,
    showJson,
    rows,
    exportButton: container.querySelector('.human-review-banner button'),
    apply: (row, reason, decision = 'MET') => {
      row.querySelector('textarea').value = reason;
      row.querySelector('select').value = decision;
      row.querySelector('button').click();
    },
  };
}

test('review rejects a whitespace-only reason without enabling export', (t) => {
  const view = setup(t);
  view.apply(view.rows[0], '   ');
  assert.equal(view.rows[0].querySelector('textarea').getAttribute('aria-invalid'), 'true');
  assert.match(view.rows[0].querySelector('[role="alert"]').textContent, /Add a reason/);
  assert.equal(view.exportButton.disabled, true);
  assert.equal(view.container.querySelector('.human-review-count').textContent, 'No human edits');
  assert.equal(view.container.querySelector('.human-review-count').hidden, true);
  assert.equal(view.container.querySelector('.trial-review-count').hidden, true);
});

test('export keeps source identity, separates trial criteria and leaves the original response unchanged', (t) => {
  const view = setup(t);
  const original = structuredClone(view.response);
  view.apply(view.rows[0], '  <img src=x onerror=alert(1)>  ');
  view.apply(view.rows[1], 'Contradicting source fact', 'NOT_MET');
  assert.equal(view.container.querySelector('.human-review-count').hidden, false);
  assert.equal(
    view.container.querySelector('.human-review-count').textContent,
    '2 criterion review(s) applied locally',
  );
  for (const count of view.container.querySelectorAll('.trial-review-count')) {
    assert.equal(count.hidden, false);
  }
  view.exportButton.click();
  const [, payload, filename] = view.showJson.mock.calls[0].arguments;
  assert.equal(payload.source_run_id, 'run-a');
  assert.equal(payload.patient_id, 'patient-a');
  assert.equal(filename, 'human-review-run-a.json');
  assert.equal(payload.criterion_reviews.length, 2);
  assert.deepEqual(
    Array.from(payload.criterion_reviews, (item) => item.trial_id),
    ['trial-a', 'trial-b'],
  );
  assert.deepEqual(
    Array.from(payload.criterion_reviews, (item) => item.reviewed_decision),
    ['MET', 'NOT_MET'],
  );
  assert.equal(payload.criterion_reviews[0].reason, '<img src=x onerror=alert(1)>');
  assert.equal(view.container.querySelectorAll('img').length, 0);
  assert.deepEqual(view.response, original);
});

test('restoring removes the annotation and retains apply/restore history', (t) => {
  const view = setup(t);
  view.apply(view.rows[0], 'Supported by a source fact');
  view.rows[0].querySelectorAll('button')[1].click();
  assert.equal(view.rows[0].querySelector('select').value, 'UNKNOWN');
  assert.equal(view.rows[0].querySelector('textarea').value, '');
  assert.equal(view.container.querySelector('.human-review-count').hidden, true);
  assert.equal(view.container.querySelector('.trial-review-count').hidden, true);
  assert.equal(view.exportButton.disabled, false);
  view.exportButton.click();
  const payload = view.showJson.mock.calls[0].arguments[1];
  assert.equal(payload.criterion_reviews.length, 0);
  assert.deepEqual(
    Array.from(payload.review_history, (item) => item.action),
    ['apply', 'restore'],
  );
  assert.equal(payload.review_history[1].trial_id, 'trial-a');
});

test('clearing a session prevents stale controls from editing or exporting it', (t) => {
  const view = setup(t);
  view.apply(view.rows[0], 'Initial review');
  view.window.TrialMatchReview.clear();
  view.apply(view.rows[0], 'Stale edit', 'NOT_MET');
  view.exportButton.click();
  assert.equal(view.showJson.mock.callCount(), 0);
  assert.match(view.rows[0].querySelector('.human-review-status').textContent, /Initial review/);
});

test('mounting another response starts a new session and invalidates the old export', (t) => {
  const view = setup(t);
  view.apply(view.rows[0], 'Previous review');
  const next = view.document.createElement('section');
  next.innerHTML = '<div class="result-heading"></div>';
  view.window.TrialMatchReview.mount(
    { ...view.response, run_id: 'run-b', candidate_trials: [] },
    next,
    view.showJson,
  );
  assert.equal(next.querySelector('button').disabled, true);
  assert.equal(next.querySelector('.human-review-count').textContent, 'No human edits');
  assert.equal(next.querySelector('.human-review-count').hidden, true);
  view.exportButton.click();
  assert.equal(view.showJson.mock.callCount(), 0);
});
