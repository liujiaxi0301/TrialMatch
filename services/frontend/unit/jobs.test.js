const assert = require('node:assert/strict');
const { test } = require('node:test');
const { loadApp, response } = require('./dom');

const envelope = (status, result = null, error = null) => ({
  job_id: 'screen-job',
  status,
  result,
  error,
});
const tick = () => new Promise(setImmediate);

async function setup(t) {
  const app = await loadApp(t);
  app.state.patient = { patient_id: 'synthetic-patient' };
  app.document.getElementById('question').value = 'Find diabetes trials.';
  app.window.renderScreen = t.mock.fn();
  const setTimeout = app.window.setTimeout.bind(app.window);
  t.mock.method(app.window, 'setTimeout', (callback, delay) =>
    delay === 1000 ? setTimeout(callback, 0) : setTimeout(callback, delay),
  );
  return app;
}

test('screening submits once, polls queued/running jobs, and preserves PARTIAL results', async (t) => {
  const { window, document, state } = await setup(t);
  const result = { result_status: 'PARTIAL', run_id: 'response-run' };
  const statuses = ['running', 'succeeded'];
  const requests = [];
  window.fetch = async (url, options) => {
    requests.push([url, options.method || 'GET']);
    if (url === '/screen/jobs') return response(202, envelope('queued'));
    return response(200, envelope(statuses.shift(), result));
  };
  await window.run();
  assert.deepEqual(requests, [
    ['/screen/jobs', 'POST'],
    ['/screen/jobs/screen-job', 'GET'],
    ['/screen/jobs/screen-job', 'GET'],
  ]);
  assert.strictEqual(window.renderScreen.mock.calls[0].arguments[0], result);
  assert.equal(document.getElementById('results').hidden, false);
  assert.equal(document.getElementById('error').textContent, '');
  assert.equal(state.busy, false);
  assert.equal(state.job, null);
});

test('cancellation during submission waits for the ID and cancels on the server', async (t) => {
  const { window, document } = await setup(t);
  let submitted;
  const pending = new Promise((resolve) => {
    submitted = resolve;
  });
  const requests = [];
  window.fetch = async (url) => {
    requests.push(url);
    return url === '/screen/jobs' ? pending : response(200, envelope('cancelled'));
  };
  const running = window.run();
  await window.cancelScreen();
  assert.deepEqual(requests, ['/screen/jobs']);
  assert.equal(document.getElementById('runBtn').disabled, true);
  submitted(response(202, envelope('queued')));
  await running;
  assert.deepEqual(requests, ['/screen/jobs', '/screen/jobs/screen-job/cancel']);
  assert.match(document.getElementById('error').textContent, /Screening cancelled/);
  assert.equal(window.renderScreen.mock.callCount(), 0);
  assert.equal(document.getElementById('runBtn').disabled, false);
});

test('cancel acknowledgement is not completion until the backend confirms cancelled', async (t) => {
  const { window, document } = await setup(t);
  let polled;
  const waiting = new Promise((resolve) => {
    polled = resolve;
  });
  window.fetch = async (url) => {
    if (url === '/screen/jobs') return response(202, envelope('running'));
    if (url.endsWith('/cancel')) return response(202, envelope('cancelling'));
    return waiting;
  };
  const running = window.run();
  await tick();
  await window.cancelScreen();
  assert.equal(document.getElementById('runBtn').disabled, true);
  assert.match(document.getElementById('progressText').textContent, /Cancelling/);
  assert.doesNotMatch(document.getElementById('error').textContent, /cancelled/);
  polled(response(200, envelope('cancelled')));
  await running;
  assert.match(document.getElementById('error').textContent, /Screening cancelled/);
});

test('a completed job wins a cancellation race and its actual result is displayed', async (t) => {
  const { window, document } = await setup(t);
  const result = { result_status: 'OK', run_id: 'finished-first' };
  window.fetch = async (url) =>
    response(
      url.endsWith('/cancel') ? 200 : 202,
      url.endsWith('/cancel') ? envelope('succeeded', result) : envelope('running'),
    );
  const running = window.run();
  await tick();
  await window.cancelScreen();
  await running;
  assert.strictEqual(window.renderScreen.mock.calls[0].arguments[0], result);
  assert.equal(document.getElementById('error').textContent, '');
});

test('failed cancellation is reported honestly and normal polling can still finish', async (t) => {
  const { window, document } = await setup(t);
  let finished;
  const waiting = new Promise((resolve) => {
    finished = resolve;
  });
  window.fetch = async (url) => {
    if (url === '/screen/jobs') return response(202, envelope('running'));
    if (url.endsWith('/cancel')) throw new window.TypeError('Connection lost');
    return waiting;
  };
  const running = window.run();
  await tick();
  await window.cancelScreen();
  assert.match(document.getElementById('error').textContent, /Cancellation could not be confirmed/);
  assert.equal(document.getElementById('cancelBtn').disabled, false);
  assert.equal(document.getElementById('runBtn').disabled, true);
  finished(response(200, envelope('succeeded', { result_status: 'OK' })));
  await running;
  assert.equal(document.getElementById('error').textContent, '');
});

test('a failed backend task preserves its failure status instead of showing eligibility', async (t) => {
  const { window, document } = await setup(t);
  window.fetch = async () =>
    response(
      200,
      envelope('failed', null, {
        code: 'SCREENING_TIMEOUT',
        message: 'Screening timed out.',
        status_code: 504,
      }),
    );
  await window.run();
  assert.match(document.getElementById('error').textContent, /HTTP 504.*Screening timed out/);
  assert.equal(window.renderScreen.mock.callCount(), 0);
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('runBtn').disabled, false);
});

test('expired job state makes no eligibility conclusion and restores controls', async (t) => {
  const { window, document } = await setup(t);
  window.fetch = async (url) =>
    url === '/screen/jobs'
      ? response(202, envelope('queued'))
      : response(404, { detail: 'Job unavailable' });
  await window.run();
  assert.match(document.getElementById('error').textContent, /unavailable or has expired/);
  assert.match(document.getElementById('error').textContent, /No eligibility conclusion/);
  assert.equal(document.getElementById('runBtn').disabled, false);
});

test('submission failure is never retried and restores controls', async (t) => {
  const { window, document } = await setup(t);
  window.fetch = t.mock.fn(async () => response(503, { detail: 'Queue unavailable' }));
  await window.run();
  assert.equal(window.fetch.mock.callCount(), 1);
  assert.match(document.getElementById('error').textContent, /HTTP 503.*Queue unavailable/);
  assert.equal(document.getElementById('runBtn').disabled, false);
});

test('a late polling failure cannot replace confirmed server cancellation', async (t) => {
  const { window, document } = await setup(t);
  let arrived;
  const polling = new Promise((resolve) => {
    arrived = resolve;
  });
  let fail;
  const waiting = new Promise((resolve, reject) => {
    fail = reject;
  });
  window.fetch = async (url) => {
    if (url === '/screen/jobs') return response(202, envelope('running'));
    if (url.endsWith('/cancel')) return response(200, envelope('cancelled'));
    arrived();
    return waiting;
  };
  const running = window.run();
  await polling;
  await window.cancelScreen();
  fail(new Error('Late status failure'));
  await running;
  assert.match(document.getElementById('error').textContent, /Screening cancelled/);
  assert.doesNotMatch(document.getElementById('error').textContent, /Late status failure/);
});
