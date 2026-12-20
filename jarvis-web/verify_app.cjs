const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');

function browserOptions() {
  if (process.env.JARVIS_BROWSER_EXECUTABLE) return { executablePath: process.env.JARVIS_BROWSER_EXECUTABLE };
  if (process.platform !== 'win32') return {};
  for (const root of [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA].filter(Boolean)) {
    for (const relative of ['Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe']) {
      const executablePath = path.join(root, relative);
      if (fs.existsSync(executablePath)) return { executablePath };
    }
  }
  return {};
}

async function step(page, [operation, selector, value, filter]) {
  if (operation === 'wait') {
    await new Promise(resolve => setTimeout(resolve, selector));
    return;
  }
  const element = page.locator(selector);
  if (operation === 'fill') return element.fill(value);
  if (operation === 'click') return element.click();
  if (operation === 'select') return element.selectOption(value);
  if (operation === 'check') return element.setChecked(value);
  if (operation === 'press') return element.press(value);
  if (operation === 'count') {
    const visible = element.filter({ visible: true });
    const matches = filter === undefined ? visible : visible.filter({ hasText: filter });
    const count = await matches.count();
    if (count !== value) throw Error(`Expected ${value} matches, found ${count}`);
    return;
  }
  if (operation === 'valid') {
    const valid = await element.evaluate(input => input.validity?.valid);
    if (valid !== value) throw Error(`Expected validity ${value}, found ${valid}`);
    return;
  }
  await element.waitFor({ state: 'visible' });
  const actual = (await element.innerText()).replace(/\s+/g, ' ').trim();
  if (operation === 'text' && actual === value) return;
  if (operation === 'contains' && actual.includes(value)) return;
  throw Error(`Expected ${JSON.stringify(value)}, found ${JSON.stringify(actual.slice(0, 240))}`);
}

async function run({ html, csp, cases }) {
  const url = 'http://jarvis-app.invalid/index.html';
  const browser = await chromium.launch({ ...browserOptions(), headless: true, chromiumSandbox: true, timeout: 8000 });
  const results = [];
  try {
    for (const [name, steps] of cases) {
      const context = await browser.newContext({ acceptDownloads: false, serviceWorkers: 'block' });
      const errors = [];
      let command, page;
      try {
        await context.route('**/*', route => route.request().url() === url && route.request().method() === 'GET'
          ? route.fulfill({ contentType: 'text/html; charset=utf-8', body: html, headers: { 'content-security-policy': csp } })
          : route.abort());
        page = await context.newPage();
        page.setDefaultTimeout(1800);
        page.on('pageerror', error => { if (errors.length < 3) errors.push(error.message.slice(0, 250)); });
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 4000 });
        for (command of steps) await step(page, command);
        if (errors.length) throw Error(errors.join(' | '));
        results.push({ name, passed: true });
      } catch (error) {
        let detail = errors.length ? errors.join(' | ') : String(error.message).split('\n')[0];
        if (page) {
          const invalid = await page.locator('input:invalid').evaluateAll(inputs => inputs.slice(0, 4).map(
            input => `#${input.id || input.name}: ${input.validationMessage}`)).catch(() => []);
          if (invalid.length) detail += '. Invalid inputs: ' + invalid.join(' | ');
          if (/Timeout/.test(detail)) {
            const controls = await page.locator('input, button, select, output').evaluateAll(nodes => nodes.slice(0, 10)
              .map(node => `${node.tagName.toLowerCase()}#${node.id || '(no id)'}`)).catch(() => []);
            detail += '. Controls found: ' + (controls.join(', ') || 'none');
          }
        }
        results.push({ name, passed: false, error: `${JSON.stringify(command) || 'Load'}: ${detail.slice(0, 280)}` });
      } finally {
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
  return { cases: results };
}

run(JSON.parse(fs.readFileSync(0, 'utf8'))).then(
  result => process.stdout.write(JSON.stringify(result)),
  error => process.stdout.write(JSON.stringify({ error: String(error.message).split('\n')[0].slice(0, 300) }))
);
