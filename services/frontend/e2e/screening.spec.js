const { test, expect } = require('@playwright/test');
const path = require('node:path');
const { screenResponse } = require('./job-flow.cjs');

// Real browser -> Nginx -> FastAPI -> offline screening. No intercepted APIs.
test('patient selection, screening and evidence review', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.locator('#runBtn')).toBeEnabled();
  await expect(page.locator('#modeBanner')).toContainText(/offline/i);
  const patientId = await page.locator('#patientSelect').inputValue();
  expect(patientId).not.toBe('');
  await page.locator('#question').fill('Which type 2 diabetes trials may suit this patient?');
  await page.locator('#topK').selectOption('3');
  const body = await screenResponse(page);
  expect(body.mode).toBe('offline');
  expect(body.candidate_trials).toHaveLength(3);
  await expect(page.locator('#results')).toBeVisible();
  for (const trial of body.candidate_trials) {
    await expect(page.locator('#results')).toContainText(trial.trial_id);
    expect(trial.criteria_assessments.length).toBeGreaterThan(0);
  }
  const panels = page.locator('.trial-criteria');
  await expect(panels.first()).toHaveJSProperty('open', true);
  for (let i = 1; i < body.candidate_trials.length; i++) {
    await expect(panels.nth(i)).toHaveJSProperty('open', false);
  }
  await expect(page.locator('.criterion').first()).toBeVisible();
  const trialIndex = body.candidate_trials.findIndex((trial) =>
    trial.criteria_assessments.some((assessment) => assessment.evidence_fact_ids.length > 0),
  );
  expect(trialIndex).toBeGreaterThanOrEqual(0);
  const trial = body.candidate_trials[trialIndex];
  if (trialIndex > 0) await panels.nth(trialIndex).locator(':scope > summary').click();
  const citedIndex = trial.criteria_assessments.findIndex(
    (assessment) => assessment.evidence_fact_ids.length > 0,
  );
  expect(citedIndex).toBeGreaterThanOrEqual(0);
  const criterion = panels.nth(trialIndex).locator('.criterion').nth(citedIndex);
  const supporting = criterion.locator('.evidence-list').first();
  await expect(supporting).toBeVisible();
  await expect(supporting.locator('.evidence-fact-label').first()).toBeVisible();
  const originalRecord = supporting.locator('.source-record').first();
  await expect(originalRecord).toHaveJSProperty('open', false);
  await expect(originalRecord.locator('pre')).toBeHidden();
  await originalRecord.locator('summary').click();
  await expect(originalRecord.locator('pre')).toBeVisible();
  const factId = trial.criteria_assessments[citedIndex].evidence_fact_ids[0];
  expect(JSON.parse(await originalRecord.locator('pre').innerText())).toEqual(
    trial.evidence[factId],
  );
  await originalRecord.locator('summary').click();
  await page.locator('#responseJson').click();
  await expect(page.locator('#dataDialog')).toBeVisible();
  const exported = JSON.parse(await page.locator('#jsonPreview').innerText());
  expect(exported.run_id).toBe(body.run_id);
  expect(exported.candidate_trials).toEqual(body.candidate_trials);
  await page.locator('#closeDialog').click();
  await page.screenshot({
    path: path.join(process.env.REPORT_DIR || '/reports', 'screening.png'),
    fullPage: true,
  });
  expect(errors).toEqual([]);
});

test('empty question is explained before submitting', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('#runBtn')).toBeEnabled();
  let submissions = 0;
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().endsWith('/screen/jobs')) submissions++;
  });
  await page.locator('#question').fill('');
  await page.locator('#runBtn').click();
  await expect(page.locator('#error')).toHaveText('Enter a screening question.');
  expect(submissions).toBe(0);
});

test('a relevant question does not require a frontend keyword', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('#runBtn')).toBeEnabled();
  const question = 'Find studies about kidney function.';
  await page.locator('#question').fill(question);
  await page.locator('#topK').selectOption('1');
  const body = await screenResponse(page);
  expect(body.question).toBe(question);
  expect(body.result_status).toBe('OK');
  expect(body.candidate_trials).toHaveLength(1);
  await expect(page.locator('#results')).toContainText(body.candidate_trials[0].trial_id);
  await expect(page.locator('#error')).toBeEmpty();
});

test('a failed patient read can be retried without reloading the page', async ({ page }) => {
  let unavailable = true;
  await page.route('**/patients/*', (route) =>
    unavailable
      ? route.fulfill({ status: 503, json: { detail: 'Patient data temporarily unavailable' } })
      : route.continue(),
  );
  await page.goto('/');
  await expect(page.locator('#patientCard')).toHaveText('Patient could not be loaded.');
  await expect(page.locator('#runBtn')).toBeDisabled();
  await expect(page.locator('#reconnect')).toBeVisible();
  unavailable = false;
  await page.locator('#reconnect').click();
  await expect(page.locator('#runBtn')).toBeEnabled();
  await expect(page.locator('#patientCard')).toContainText('Synthetic patient');
  await expect(page.locator('#reconnect')).toBeHidden();
  await expect(page.locator('#error')).toBeEmpty();
});

test('frontend proxy preserves API validation errors', async ({ request }) => {
  const response = await request.post('/screen/jobs', {
    data: { patient_id: 'not-a-patient', question: 'Trial screening', top_k: 99 },
  });
  expect(response.status()).toBe(422);
  expect((await response.json()).detail).toBeTruthy();
});
