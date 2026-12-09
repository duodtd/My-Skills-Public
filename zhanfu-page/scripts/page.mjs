#!/usr/bin/env node
import { mkdir, readFile, stat } from 'node:fs/promises';
import path from 'node:path';
import { loadPlaywright } from './dependencies.mjs';
import { createSelectionState } from './page_state.mjs';
import { takeSnapshot, resolveRef } from './page_snapshot.mjs';

const actions = new Set(['list', 'select', 'visit', 'content', 'query', 'extract', 'click', 'input', 'move', 'scroll', 'exec', 'snapshot', 'screenshot', 'upload', 'captcha', 'wait-element', 'wait-nav']);
const flags = new Set(['new-tab', 'submit', 'full-page', 'stdin', 'wait-nav']);
const values = new Set(['port', 'target-id', 'url', 'wait-until', 'selector', 'ref', 'text', 'script', 'base64', 'path', 'timeout', 'frame-url', 'max-chars', 'format', 'state', 'ms', 'state-dir', 'x', 'y', 'selectors', 'selectors-file', 'limit', 'max-items', 'file']);
const mutations = new Set(['visit', 'click', 'input', 'move', 'scroll', 'upload', 'exec']);
const handles = [];
let browser;
let action;
let targetId;
let actionMayHaveOccurred = false;

function fail(status, message) {
  throw Object.assign(new Error(message), { status });
}
function integer(value, name, fallback, max = 300000) {
  if (value === undefined) return fallback;
  const n = Number(value);
  if (!Number.isInteger(n) || n < 1 || n > max) fail('invalid_args', `Invalid --${name}`);
  return n;
}
function required(opts, name) {
  if (opts[name] === undefined || opts[name] === '') fail('invalid_args', `Missing --${name}`);
  return opts[name];
}
function coordinate(value, name, fallback = 0) {
  if (value === undefined) return fallback;
  const n = Number(value);
  if (!Number.isFinite(n)) fail('invalid_args', `Invalid --${name}`);
  return n;
}
function parse(argv) {
  const opts = {};
  for (let i = 0; i < argv.length; i++) {
    const equals = argv[i].indexOf('=');
    const key = argv[i].startsWith('--') ? argv[i].slice(2, equals < 0 ? undefined : equals) : '';
    if (!flags.has(key) && !values.has(key)) fail('invalid_args', `Unknown argument: ${argv[i]}`);
    if (Object.hasOwn(opts, key) && key !== 'file') fail('invalid_args', `Repeated --${key}`);
    if (flags.has(key)) {
      if (equals >= 0) fail('invalid_args', `Flag --${key} does not accept a value`);
      opts[key] = true;
    }
    else {
      if (equals < 0 && (i + 1 >= argv.length || argv[i + 1].startsWith('--'))) fail('invalid_args', `Missing value for --${key}`);
      const value = equals < 0 ? argv[++i] : argv[i].slice(equals + 1);
      if (key === 'file') (opts.file ??= []).push(value); else opts[key] = value;
    }
  }
  return opts;
}
function emit(value) {
  console.log('RESULT_JSON=' + JSON.stringify(value, (_key, v) => typeof v === 'bigint' ? { valueType: 'bigint', value: v.toString() } : v));
}
async function pageInfo(context, page) {
  const session = await context.newCDPSession(page);
  try {
    const { targetInfo } = await session.send('Target.getTargetInfo');
    const url = page.url();
    return { page, targetId: targetInfo.targetId, url, title: await page.title(), operable: /^(https?:|about:blank|data:)/.test(url) };
  } finally {
    await session.detach();
  }
}
async function unique(frame, selector) {
  const locator = frame.locator(selector);
  const count = await locator.count();
  if (count !== 1) fail('selector_not_unique', `Selector matched ${count} elements: ${selector}`);
  return locator;
}
async function resolveControl(frame, opts) {
  if (opts.ref) {
    const element = await resolveRef(frame, opts.ref);
    handles.push(element);
    return element;
  }
  return unique(frame, required(opts, 'selector'));
}
async function run() {
  const argv = process.argv.slice(2);
  if (argv.length === 0 || argv.includes('--help')) {
    emit({ ok: true, status: 'help', actions: [...actions], aliases: { wait: 'legacy element wait/delay' }, captcha: 'Known challenge detection and human handoff; no automated solver', usage: 'node page.mjs <action> --port <port> [--target-id <id>] [options]', reference: '../references/commands.md' });
    return;
  }
  action = argv.shift();
  if (!actions.has(action) && action !== 'wait') fail('unsupported_action', `Unknown action: ${action}; AI may use task-specific Playwright for unsupported ordinary page actions`);
  const opts = parse(argv);
  const port = integer(required(opts, 'port'), 'port', undefined, 65535);
  const timeout = integer(opts.timeout, 'timeout', 30000);
  // Validate arguments before any browser mutation.
  if (opts.ref && opts.selector) fail('invalid_args', '--selector and --ref are mutually exclusive');
  if (['click', 'input', 'upload'].includes(action) && !opts.ref) required(opts, 'selector');
  if (action === 'query') required(opts, 'selector');
  if (action === 'select') required(opts, 'target-id');
  if (action === 'input' && opts.text === undefined) fail('invalid_args', 'Missing --text');
  if (action === 'screenshot') required(opts, 'path');
  if (opts['new-tab'] && action !== 'visit') fail('invalid_args', '--new-tab requires visit');
  if (opts['new-tab'] && opts['target-id']) fail('invalid_args', '--new-tab and --target-id are mutually exclusive');
  if (opts['new-tab'] && opts['frame-url'] !== undefined) fail('invalid_args', '--new-tab and --frame-url are mutually exclusive');
  if (opts['wait-until'] !== undefined && !['domcontentloaded', 'load', 'networkidle', 'commit'].includes(opts['wait-until'])) fail('invalid_args', 'Invalid --wait-until');
  if (action === 'visit') {
    let url;
    const input = required(opts, 'url');
    try { url = new URL(input); }
    catch { fail('invalid_args', 'Invalid --url'); }
    if (!['http:', 'https:', 'about:'].includes(url.protocol) || (url.protocol === 'about:' && url.href !== 'about:blank')) fail('invalid_args', 'Use http(s) URL or about:blank');
    if (!['domcontentloaded', 'load', 'networkidle', 'commit'].includes(opts['wait-until'] ?? 'domcontentloaded')) fail('invalid_args', 'Invalid --wait-until');
  }
  if (action === 'content' && !['text', 'html', 'structured'].includes(opts.format ?? 'text')) fail('invalid_args', 'Invalid --format');
  const maxChars = integer(opts['max-chars'], 'max-chars', 12000, 1000000);
  const limit = integer(opts.limit, 'limit', 100, 1000);
  let script;
  if (action === 'exec') {
    if (['script', 'stdin', 'base64'].filter(k => opts[k] !== undefined).length !== 1) fail('invalid_args', 'Use exactly one of --script/--stdin/--base64');
    if (opts.stdin) {
      const chunks = [];
      for await (const chunk of process.stdin) chunks.push(Buffer.from(chunk));
      script = Buffer.concat(chunks).toString('utf8');
    } else if (opts.base64 !== undefined) {
      const encoded = opts.base64.replace(/\s/g, '');
      if (!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded) || encoded.length % 4 === 1 || (encoded.includes('=') && encoded.length % 4 !== 0)) fail('invalid_args', 'Invalid --base64');
      const decoded = Buffer.from(encoded, 'base64');
      if (decoded.toString('base64').replace(/=+$/, '') !== encoded.replace(/=+$/, '')) fail('invalid_args', 'Invalid --base64');
      try { script = new TextDecoder('utf-8', { fatal: true }).decode(decoded); }
      catch { fail('invalid_args', '--base64 must contain UTF-8 JavaScript'); }
    } else script = opts.script;
    if (!script?.trim()) fail('invalid_args', 'Empty script');
  }
  if (action === 'wait' || action === 'wait-element') {
    if (action === 'wait-element') required(opts, 'selector');
    else if ((opts.selector !== undefined) === (opts.ms !== undefined)) fail('invalid_args', 'Use exactly one of --selector/--ms');
    if (opts.ms !== undefined) integer(opts.ms, 'ms');
    if (!['visible', 'attached', 'hidden', 'detached'].includes(opts.state ?? 'visible')) fail('invalid_args', 'Invalid --state');
  }
  if (action === 'move') {
    const control = !!(opts.selector || opts.ref);
    const point = opts.x !== undefined || opts.y !== undefined;
    if (control === point) fail('invalid_args', 'Use a selector/ref or both --x/--y');
    if (point && (opts.x === undefined || opts.y === undefined || coordinate(opts.x, 'x') < 0 || coordinate(opts.y, 'y') < 0)) fail('invalid_args', 'Viewport coordinates require nonnegative x and y');
  }
  let extraction;
  if (action === 'extract') {
    if ((opts.selectors !== undefined) === (opts['selectors-file'] !== undefined)) fail('invalid_args', 'Use exactly one of --selectors/--selectors-file');
    let source;
    try { source = opts.selectors ?? await readFile(opts['selectors-file'], 'utf8'); }
    catch (error) { fail('invalid_args', `Cannot read --selectors-file: ${error.message}`); }
    try { extraction = JSON.parse(source.replace(/^\uFEFF/, '')); }
    catch { fail('invalid_args', 'Selectors must contain valid JSON'); }
    if (!extraction || typeof extraction !== 'object' || Array.isArray(extraction)) fail('invalid_args', 'Selectors must be a field-to-selector object');
    for (const field of Object.values(extraction)) {
      if (!(typeof field === 'string' && field) && !(field && typeof field.selector === 'string' && field.selector)) fail('invalid_args', 'Each field needs a CSS selector');
      if (typeof field === 'object') {
        for (const key of ['all', 'html', 'required']) if (field[key] !== undefined && typeof field[key] !== 'boolean') fail('invalid_args', `Extraction ${key} must be a boolean`);
        if (field.attribute !== undefined && (typeof field.attribute !== 'string' || !field.attribute.trim())) fail('invalid_args', 'Extraction attribute must be a nonempty string');
      }
    }
  }
  let files;
  if (action === 'upload') {
    if (!opts.file?.length) fail('invalid_args', 'Provide at least one --file');
    files = opts.file.map(file => path.resolve(file));
    for (const file of files) {
      let info;
      try { info = await stat(file); }
      catch (error) { fail('invalid_args', `Cannot read upload file: ${error.message}`); }
      if (!info.isFile()) fail('invalid_args', `Not a regular file: ${file}`);
    }
  }
  const { chromium } = await loadPlaywright();
  const selection = await createSelectionState(port, Math.min(timeout, 15000), opts['state-dir']);
  // Connect only; never launch a replacement browser.
  browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`, { timeout: Math.min(timeout, 15000) });
  const contexts = browser.contexts();
  const infos = [];
  for (const context of contexts) for (const page of context.pages()) infos.push(await pageInfo(context, page));
  const selectedId = await selection.read();
  const validSelected = infos.find(info => info.targetId === selectedId && info.operable);
  if (action === 'list') {
    emit({ ok: true, status: 'listed', action, port, data: infos.map(({ page, ...info }) => ({ ...info, selected: info.targetId === validSelected?.targetId })) });
    return;
  }
  let page;
  if (opts['new-tab']) {
    if (contexts.length !== 1) fail('ambiguous_page', 'Expected one store browser context');
    actionMayHaveOccurred = true;
    page = await contexts[0].newPage();
    targetId = (await pageInfo(contexts[0], page)).targetId;
  } else {
    const candidates = opts['target-id'] ? infos.filter(p => p.targetId === opts['target-id']) : validSelected ? [validSelected] : infos.filter(p => p.operable);
    if (candidates.length === 0) fail('target_not_found', 'No matching page; run list and specify --target-id');
    if (candidates.length !== 1) fail('ambiguous_page', 'Multiple pages; run list and specify --target-id');
    ({ page, targetId } = candidates[0]);
    if (action === 'select' && !candidates[0].operable) fail('invalid_target', 'Select an ordinary business page rather than a browser-internal page');
  }
  await selection.select(targetId);
  if (action === 'select') {
    emit({ ok: true, status: 'selected', action, port, targetId, url: page.url(), title: await page.title(), data: { selected: true, activated: false } });
    return;
  }
  const frames = opts['frame-url'] !== undefined ? page.frames().filter(f => f.url() === opts['frame-url']) : [page.mainFrame()];
  if (frames.length !== 1) fail('ambiguous_frame', 'Frame URL must match exactly one frame');
  const frame = frames[0];
  let data;
  if (action === 'visit') {
    actionMayHaveOccurred = true;
    const response = await frame.goto(opts.url, { waitUntil: opts['wait-until'] ?? 'domcontentloaded', timeout });
    await page.bringToFront();
    data = { httpStatus: response?.status() ?? null, frameUrl: frame.url() };
  } else if (action === 'content') {
    const root = opts.selector ? await unique(frame, opts.selector) : frame.locator('body');
    const raw = opts.format === 'html' ? await root.innerHTML({ timeout }) : await root.innerText({ timeout });
    data = { format: opts.format ?? 'text', content: raw.slice(0, maxChars), totalChars: raw.length, truncated: raw.length > maxChars };
    if (opts.format !== 'html') data.elements = await root.locator('a,input,button,select,textarea,[role="button"]').evaluateAll(elements => elements.slice(0, 80).map(e => ({ tag: e.localName, text: (e.innerText || e.getAttribute('aria-label') || '').slice(0, 160), id: e.id, name: e.getAttribute('name'), type: e.getAttribute('type'), href: e.getAttribute('href') })));
  } else if (action === 'query') {
    const locator = frame.locator(opts.selector);
    const count = await locator.count();
    const candidates = [];
    for (let i = 0; i < Math.min(count, limit); i++) {
      const item = locator.nth(i);
      candidates.push({ ...await item.evaluate(e => ({ tag: e.localName, text: (e.innerText || e.textContent || '').slice(0, 200), id: e.id, name: e.getAttribute('name'), ariaLabel: e.getAttribute('aria-label') }), undefined, { timeout }), visible: await item.isVisible() });
    }
    data = { count, candidates, truncated: count > limit };
  } else if (action === 'click' || action === 'input') {
    const locator = await resolveControl(frame, opts);
    actionMayHaveOccurred = true;
    if (action === 'click') {
      if (opts['wait-nav']) await Promise.all([frame.waitForNavigation({ waitUntil: opts['wait-until'] ?? 'domcontentloaded', timeout }), locator.click({ timeout })]);
      else await locator.click({ timeout });
    }
    else {
      await locator.fill(opts.text, { timeout });
      if (opts.submit) await locator.press('Enter', { timeout });
    }
    data = { dispatched: true, submitted: action === 'input' && !!opts.submit };
  } else if (action === 'exec') {
    actionMayHaveOccurred = true;
    // A CDP evaluation may outlive a caller timeout; never automatically replay it.
    let timer;
    try {
      const result = await Promise.race([frame.evaluate(script), new Promise((_resolve, reject) => { timer = setTimeout(() => reject(new Error('Script evaluation timed out; execution may continue in browser')), timeout); })]);
      data = { result: result === undefined ? null : result, valueType: typeof result };
    } finally { clearTimeout(timer); }
  } else if (action === 'screenshot') {
    const output = path.resolve(opts.path);
    await mkdir(path.dirname(output), { recursive: true });
    // Some store kernels do not render inactive targets for captureScreenshot.
    await page.bringToFront();
    const shot = opts.selector || opts.ref ? await resolveControl(frame, opts) : page;
    await shot.screenshot({ path: output, type: 'png', timeout, ...(opts.selector || opts.ref ? {} : { fullPage: !!opts['full-page'] }) });
    data = { path: output };
  } else if (action === 'wait' || action === 'wait-element') {
    if (opts.selector) await frame.locator(opts.selector).waitFor({ state: opts.state ?? 'visible', timeout });
    else await new Promise(resolve => setTimeout(resolve, integer(opts.ms, 'ms')));
    data = { completed: true };
  } else if (action === 'extract') {
    const fields = {};
    for (const [name, raw] of Object.entries(extraction)) {
      const spec = typeof raw === 'string' ? { selector: raw } : raw;
      const locator = frame.locator(spec.selector);
      const count = await locator.count();
      if (!count && spec.required) fail('extraction_missing', `Required field not found: ${name}`);
      const results = [];
      for (let i = 0; i < Math.min(count, spec.all ? limit : 1); i++) {
        const item = locator.nth(i);
        results.push(spec.attribute ? await item.getAttribute(spec.attribute, { timeout }) : spec.html ? await item.innerHTML({ timeout }) : await item.innerText({ timeout }));
      }
      Object.defineProperty(fields, name, { value: spec.all ? results : results[0] ?? null, enumerable: true });
    }
    data = { fields };
  } else if (action === 'snapshot') {
    data = await takeSnapshot(frame, integer(opts['max-items'], 'max-items', 200, 2000));
  } else if (action === 'move') {
    const control = opts.selector || opts.ref ? await resolveControl(frame, opts) : null;
    actionMayHaveOccurred = true;
    if (control) await control.hover({ timeout });
    else await page.mouse.move(coordinate(opts.x, 'x'), coordinate(opts.y, 'y'));
    data = { dispatched: true };
  } else if (action === 'scroll') {
    const x = coordinate(opts.x, 'x'), y = coordinate(opts.y, 'y');
    if (!x && !y) fail('invalid_args', 'Provide a nonzero --x or --y scroll delta');
    actionMayHaveOccurred = true;
    if (opts.selector || opts.ref) await (await resolveControl(frame, opts)).hover({ timeout });
    else {
      const viewport = await page.evaluate(() => ({ width: innerWidth, height: innerHeight }));
      await page.mouse.move(viewport.width / 2, viewport.height / 2);
    }
    await page.mouse.wheel(x, y);
    data = { dispatched: true, deltaX: x, deltaY: y };
  } else if (action === 'upload') {
    const control = await resolveControl(frame, opts);
    actionMayHaveOccurred = true;
    await control.setInputFiles(files, { timeout });
    data = { attached: true, submitted: false, fileNames: files.map(file => path.basename(file)) };
  } else if (action === 'wait-nav') {
    const state = opts['wait-until'] === 'commit' ? 'domcontentloaded' : opts['wait-until'] ?? 'domcontentloaded';
    if (!['domcontentloaded', 'load', 'networkidle'].includes(state)) fail('invalid_args', 'Invalid --wait-until');
    if (opts.url) await frame.waitForURL(opts.url, { waitUntil: state, timeout });
    else await frame.waitForLoadState(state, { timeout });
    data = { completed: true, frameUrl: frame.url() };
  } else if (action === 'captcha') {
    const selectors = ['iframe[src*="recaptcha"]', 'iframe[src*="hcaptcha"]', 'iframe[src*="challenges.cloudflare.com"]', '.g-recaptcha', '.h-captcha', '#captcha', '[data-captcha]', '[id*="captcha-verify"]'];
    const visibleSelectors = [];
    for (const selector of selectors) {
      const locator = frame.locator(selector);
      for (let i = 0; i < Math.min(await locator.count(), 10); i++) if (await locator.nth(i).isVisible()) { visibleSelectors.push(selector); break; }
    }
    const found = visibleSelectors.length > 0;
    emit({ ok: !found, status: found ? 'needs_human' : 'not_found', action, port, targetId, url: page.url(), title: await page.title(), actionMayHaveOccurred: false, data: { challengeDetected: found, solved: false, requiresHuman: found ? true : null, visibleSelectors, reason: found ? 'No automated CAPTCHA solver is configured; preserve this page for the user.' : 'No known visible CAPTCHA selector found; this does not prove the page is verification-free.' } });
    if (found) process.exitCode = 2;
    return;
  }
  emit({ ok: true, status: 'completed', action, port, targetId, url: page.url(), title: await page.title(), data });
}

try {
  await run();
} catch (error) {
  emit({ ok: false, status: error.status ?? 'operation_failed', action, targetId, actionMayHaveOccurred: mutations.has(action) && actionMayHaveOccurred, message: error.message, dependency: error.dependency, install: error.install });
  process.exitCode = 1;
} finally {
  for (const handle of handles) await handle.dispose().catch(() => {});
  // For a CDP-connected browser this disconnects Playwright and keeps the store running.
  if (browser) await browser.close().catch(() => {});
}
