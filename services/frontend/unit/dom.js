const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { JSDOM } = require('jsdom');

const source = (file) => readFileSync(path.join(__dirname, '../static', file), 'utf8');

function createDom(t, html) {
  const dom = new JSDOM(html, { url: 'http://localhost/', runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  return {
    window: dom.window,
    document: dom.window.document,
    load: (file) =>
      new vm.Script(source(file), { filename: file }).runInContext(dom.getInternalVMContext()),
    evaluate: (code) => vm.runInContext(code, dom.getInternalVMContext()),
  };
}

function response(status, body) {
  return { status, ok: status >= 200 && status < 300, json: async () => body };
}

async function loadApp(t) {
  const app = createDom(t, source('index.html'));
  const startup = {
    '/health': { mode: 'offline' },
    '/patients': { patients: [] },
    '/metadata': { mode: 'offline' },
  };
  app.window.fetch = async (url) => {
    if (!(url in startup)) throw new Error(`Unexpected unit-test request: ${url}`);
    return response(200, startup[url]);
  };
  app.load('app.js');
  // Let the script's normal startup finish against the in-memory responses.
  await new Promise(setImmediate);
  app.state = app.evaluate('state');
  return app;
}

module.exports = { createDom, loadApp, response };
