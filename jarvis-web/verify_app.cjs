const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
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

// Identify values that differ only in their decimal separator.
function decimalDifference(expected, texts, operation, count) {
  if (typeof expected !== 'string') return null;
  for (const [wanted, observed] of [['.', ','], [',', '.']]) {
    const escaped = wanted === '.' ? '\\.' : ',';
    const variant = expected.replace(new RegExp('(\\d)' + escaped + '(\\d{2})(?!\\d)', 'g'),
      (_, whole, fraction) => whole + observed + fraction);
    if (variant === expected) continue;
    const matches = texts.filter(text => operation === 'text' ? text === variant : text.includes(variant)).length;
    if (count === undefined ? matches > 0 : count > 0 && matches === count) return { expected: wanted, observed };
  }
  return null;
}

function numericScale(expected, actual, operation) {
  const numbers = [...expected.matchAll(/-?\d+(?:\.\d+)?/g)];
  if (numbers.length !== 1 || Number(numbers[0][0]) === 0) return null;
  const match = numbers[0], before = expected.slice(0, match.index), after = expected.slice(match.index + match[0].length);
  for (const found of actual.matchAll(/-?\d+(?:\.\d+)?/g)) {
    const value = Number(found[0]), ratio = value / Number(match[0]);
    const alternative = before + found[0] + after;
    if ((operation === 'text' ? actual === alternative : actual.includes(alternative)) &&
        (Math.abs(ratio - 100) < 0.000001 || Math.abs(ratio - 0.01) < 0.000001)) {
      return ratio > 1 ? 100 : 0.01;
    }
  }
  return null;
}

function allocationRounding(expected, texts, count) {
  if (typeof expected !== 'string' || count <= 0 || !texts.length) return false;
  const target = expected.match(/([$€£])\s*(-?\d+\.\d{2})(?!\d)/);
  if (!target) return false;
  const values = texts.map(text => {
    const amounts = [...text.matchAll(/([$€£])\s*(-?\d+\.\d{2})(?!\d)/g)];
    return amounts.length === 1 && amounts[0][1] === target[1] ? Number(amounts[0][2]) : null;
  });
  const amount = Number(target[2]);
  return values.every(value => value !== null && Math.abs(value - amount) <= 0.010001) &&
    values.some(value => Math.abs(value - amount) > 0.000001);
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
  if (operation === 'count' || operation === 'at_least') {
    const visible = element.filter({ visible: true });
    const matches = filter === undefined ? visible : visible.filter({ hasText: filter });
    const count = await matches.count();
    if (operation === 'at_least' ? count < value : count !== value) {
      const texts = (await visible.allInnerTexts()).map(text => text.replace(/\s+/g, ' ').trim());
      const sample = texts.slice(0, 6).map(text => text.slice(0, 70));
      const error = Error('Expected ' + value + ' matches, found ' + count + '. Visible text: ' + JSON.stringify(sample));
      error.decimalSeparator = decimalDifference(filter, texts, 'contains', value);
      error.allocationRounding = allocationRounding(filter, texts, value);
      throw error;
    }
    return;
  }
  if (operation === 'valid') {
    const valid = await element.evaluate(input => input.validity?.valid);
    if (valid !== value) throw Error(`Expected validity ${value}, found ${valid}`);
    return;
  }
  await element.waitFor({ state: 'visible' });
  // Read the displayed value of controls and the rendered text of other elements.
  const actual = (await element.evaluate(node => /^(INPUT|TEXTAREA|SELECT)$/.test(node.tagName)
    ? node.value : node.innerText)).replace(/\s+/g, ' ').trim();
  const equalHex = /^#[0-9a-f]{6}$/i.test(actual) && /^#[0-9a-f]{6}$/i.test(value) &&
    actual.toLowerCase() === value.toLowerCase();
  if ((operation === 'text' || operation === 'value') && (actual === value || equalHex)) return;
  if (operation === 'contains' && actual.includes(value)) return;
  const error = Error('Expected ' + JSON.stringify(value) + ', found ' + JSON.stringify(actual.slice(0, 240)));
  error.decimalSeparator = decimalDifference(value, [actual], operation);
  error.numericScale = numericScale(value, actual, operation);
  throw error;
}

// Use the browser's parsed script contents so HTML parsing matches the preview.
async function scriptDiagnostic(page, html) {
  const scripts = await page.locator('script').evaluateAll(nodes => nodes.map(node => ({
    text: node.textContent, type: (node.getAttribute('type') || '').split(';')[0].trim().toLowerCase(),
    external: node.hasAttribute('src'),
  })));
  const source = html.replace(/\r\n?/g, '\n');
  let cursor = 0;
  for (const [index, script] of scripts.entries()) {
    const at = script.text ? source.indexOf(script.text, cursor) : -1;
    if (at >= 0) cursor = at + script.text.length;
    if (script.external || !script.text.trim() ||
        !['', 'text/javascript', 'application/javascript', 'text/ecmascript', 'application/ecmascript'].includes(script.type)) continue;
    try {
      new vm.Script(script.text, { filename: 'jarvis-inline.js' });
    } catch (error) {
      const stack = String(error.stack).split('\n');
      const scriptLine = Number((stack[0].match(/jarvis-inline\.js:(\d+)/) || [])[1]) || 1;
      const column = Math.max(1, (stack[2] || '').indexOf('^') + 1);
      const line = at < 0 ? null : source.slice(0, at).split('\n').length + scriptLine - 1;
      return { kind: 'javascript-syntax', script_index: index, line, script_line: scriptLine,
        column, message: String(error.message).slice(0, 200) };
    }
  }
  return null;
}

async function run({ html, csp, cases, document_path = '/index.html', assets = {} }) {
  const origin = 'http://jarvis-app.invalid';
  const url = origin + document_path;
  const browser = await chromium.launch({ ...browserOptions(), headless: true, chromiumSandbox: true, timeout: 8000 });
  async function runCase([name, steps]) {
    const context = await browser.newContext({ acceptDownloads: false, serviceWorkers: 'block' });
    const errors = [], blocked = [];
    let command, page;
    try {
      await context.route('**/*', route => {
        const request = route.request(), target = new URL(request.url());
        if (request.method() === 'GET' && target.origin === origin) {
          if (target.pathname === document_path) return route.fulfill({
            contentType: 'text/html; charset=utf-8', body: html, headers: { 'content-security-policy': csp }
          });
          const asset = assets[target.pathname];
          if (asset) return route.fulfill({ contentType: asset.type, body: Buffer.from(asset.body, 'base64'),
            headers: { 'access-control-allow-origin': '*' } });
        }
        if (blocked.length < 3) blocked.push(target.pathname.slice(0, 160));
        return route.abort();
      });
      page = await context.newPage();
      page.setDefaultTimeout(1800);
      page.on('pageerror', error => { if (errors.length < 3) errors.push(error.message.slice(0, 250)); });
      await page.goto(url, { waitUntil: 'load', timeout: 4000 });
      const diagnostic = await scriptDiagnostic(page, html);
      if (diagnostic) return { diagnostic };
      for (command of steps) await step(page, command);
      if (errors.length) throw Error(errors.join(' | '));
      if (blocked.length) throw Error('Unavailable resource: ' + blocked.join(' | '));
      return { name, passed: true };
    } catch (error) {
      let detail = errors.length ? errors.join(' | ') : blocked.length ? 'Unavailable resource: ' + blocked.join(' | ')
        : String(error.message).split('\n')[0];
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
      let missingAction = false;
      if (page && command && ['fill', 'click', 'select', 'check', 'press'].includes(command[0])) {
        missingAction = await page.locator(command[1]).count().then(count => count === 0).catch(() => false);
      }
      return { name, passed: false, missing_action: missingAction,
        ...(error.decimalSeparator ? { decimal_separator: error.decimalSeparator } : {}),
        ...(error.numericScale ? { numeric_scale: error.numericScale } : {}),
        ...(error.allocationRounding ? { allocation_rounding: true } : {}),
        error: `${JSON.stringify(command) || 'Load'}: ${detail.slice(0, 280)}` };
    } finally {
      await context.close();
    }
  }
  try {
    // Independent cases each use their own browser context.
    const results = await Promise.all(cases.map(runCase));
    const diagnostic = results.find(result => result.diagnostic)?.diagnostic;
    if (diagnostic) {
      const location = diagnostic.line ? 'HTML line ' + diagnostic.line : 'script ' + (diagnostic.script_index + 1);
      return { diagnostic, cases: cases.map(([name]) => ({ name, passed: false,
        error: 'JavaScript syntax error at ' + location + ', column ' + diagnostic.column + ': ' + diagnostic.message })) };
    }
    return { cases: results };
  } finally {
    await browser.close();
  }
}

run(JSON.parse(fs.readFileSync(0, 'utf8'))).then(
  result => process.stdout.write(JSON.stringify(result)),
  error => process.stdout.write(JSON.stringify({ error: String(error.message).split('\n')[0].slice(0, 300) }))
);
