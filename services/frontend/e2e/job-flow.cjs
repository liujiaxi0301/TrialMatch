const { expect } = require('@playwright/test');

// Submit through the browser and verify the shared task state through the exposed API.
async function screenResponse(page) {
  const pending = page.waitForResponse(
    (response) => response.url().endsWith('/screen/jobs') && response.request().method() === 'POST',
  );
  await page.locator('#runBtn').click();
  const response = await pending;
  expect(response.status()).toBe(202);
  expect(response.headers()['x-request-id']).toMatch(/^[a-f0-9]{32}$/);
  let job = await response.json();
  expect(job.job_id).toBeTruthy();
  await expect
    .poll(
      async () => {
        const status = await page.request.get(`/screen/jobs/${job.job_id}`);
        expect(status.status()).toBe(200);
        job = await status.json();
        return job.status;
      },
      { timeout: 30000 },
    )
    .toBe('succeeded');
  await expect(page.locator('#results')).toBeVisible();
  return job.result;
}

module.exports = { screenResponse };
