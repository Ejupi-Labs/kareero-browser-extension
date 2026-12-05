import assert from 'node:assert/strict';
import { File } from 'node:buffer';
import { createHash, randomBytes, randomUUID, webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createContext, runInContext } from 'node:vm';

const hostedSource = readFileSync(new URL('../src/browser-hosted-application.mjs', import.meta.url), 'utf8')
  .replace('export function hostedApplicationRoute', 'function hostedApplicationRoute');
const evaluatorSource = hostedSource + readFileSync(new URL('../src/browser-portal-page.mjs', import.meta.url), 'utf8')
  .replace("import { hostedApplicationRoute } from './browser-hosted-application.mjs';", '')
  .replace('export function createPortalFormEvaluator', 'function createPortalFormEvaluator');
const isolatedSource = readFileSync(new URL('../src/browser-portal-isolated.js', import.meta.url), 'utf8');

function installFixture(intent, url, title) {
  const route = { pageUrl: url, destination: new URL('/' + intent, url).href, intent,
    formId: 'reviewed-form', context: { id: 'context', text: title },
    controls: [{ kind: 'email', id: 'email', name: 'email', label: 'Contact email' }], checkpoints: ['human-check'] };
  if (intent === 'submit') route.controls.push({ kind: 'file', id: 'document', name: 'document',
    label: 'Supporting document', mediaType: 'application/pdf' });
  route.controls.push({ kind: 'activate', id: 'activate', name: 'operation', label: 'Continue', submitValue: intent });
  const nodes = new Map();
  const effects = [];
  const state = { focus: true, obscured: false, valueReads: 0 };
  function node(id, attributes = {}) {
    const element = {
      id, attributes: {}, isConnected: true, parentElement: null, hidden: false,
      closest() { return this.hidden ? this : null; },
      getBoundingClientRect: () => ({ left: 10, top: 10, width: 20, height: 20, right: 30, bottom: 30 }),
      contains: candidate => candidate === (state.obscured ? null : state.target),
      getAttribute(name) { return this.attributes[name] ?? null; },
      matches(selector) { return selector.split(', ').some(part => this.blockers?.includes(part)); },
      dispatchEvent(event) { effects.push([this.id, event.type]); },
      ...attributes,
    };
    nodes.set(id, [element]);
    return element;
  }
  const form = node(route.formId, {
    tagName: 'FORM', attributes: { action: route.destination }, action: route.destination, method: 'post',
    enctype: intent === 'submit' ? 'multipart/form-data' : 'application/x-www-form-urlencoded',
    target: '', elements: [],
  });
  node('context', { innerText: route.context.text });
  function input(rule) {
    const label = node(`${rule.id}-label`, { innerText: rule.label });
    const element = node(rule.id, { form, name: rule.name, tagName: 'INPUT', type: rule.kind,
      labels: [label], accept: rule.mediaType, files: [] });
    let value = '';
    Object.defineProperty(element, 'value', { get() { state.valueReads++; return value; }, set(next) { value = next; } });
    return element;
  }
  const email = input(route.controls[0]);
  form.elements.push(email);
  const attachment = intent === 'submit' ? input(route.controls[1]) : null;
  if (attachment) form.elements.push(attachment);
  const button = node('activate', { tagName: 'BUTTON', name: 'operation', type: 'submit', form,
    attributes: { value: intent }, innerText: 'Continue', click() { effects.push(['activate', intent]); } });
  form.elements.push(button);
  state.target = button;
  globalThis.document = {
    visibilityState: 'visible', querySelectorAll: selector => nodes.get(selector.slice(1)) ?? [],
    hasFocus: () => state.focus, elementFromPoint: () => state.obscured ? {} : state.target,
  };
  globalThis.window = globalThis;
  window.top = window;
  globalThis.location = { href: url };
  globalThis.innerWidth = globalThis.innerHeight = 600;
  globalThis.getComputedStyle = () => ({ display: 'block', visibility: 'visible', opacity: '1' });
  globalThis.DataTransfer = class {
    files = [];
    items = { add: file => this.files.push(file) };
  };
  globalThis.site = { route, state, form, email, attachment, button, effects, nodes, node };
}

function fixture(intent, url = 'https://portal.example/opportunity', title = 'Synthetic opportunity') {
  let hook;
  let monotonicOffset = 0;
  const context = createContext({ URL, File, Event, TextEncoder, structuredClone, atob, btoa, clearTimeout,
    setTimeout: (callback, delay) => setTimeout(callback, delay).unref(),
    performance: { now: () => performance.now() + monotonicOffset },
    crypto: { randomUUID, subtle: { async digest(...args) { await hook?.(); return webcrypto.subtle.digest(...args); } } } });
  const run = script => runInContext(script, context);
  run(`(${installFixture})(...${JSON.stringify([intent, url, title])});\n${evaluatorSource}\nconst evaluate = createPortalFormEvaluator();`);
  const plain = value => JSON.parse(JSON.stringify(value));
  const action = async arguments_ => plain(await run(`evaluate(site.route, ${JSON.stringify(arguments_)})`));
  return { run, effects: () => plain(run('site.effects')) };
}
const email = { value: 'applicant@example.invalid' };

const hostedPage = 'https://jobs.lever.co/example/11111111-1111-4111-8111-111111111111/apply?source=public#form';
const hostedPost = hostedPage.split('?')[0];

function hostedFixture(url = hostedPage) {
  const f = fixture('submit', url);
  f.run(
    "const hosted = { adapter: 'lever_hosted', pageUrl: " + JSON.stringify(hostedPage)
      + ", destination: " + JSON.stringify(hostedPost) + ", title: 'Synthetic opportunity' };"
    + "const h = site.nodes.get('context')[0]; const q = document.querySelectorAll;"
    + "document.querySelectorAll = selector => selector === 'form' ? [site.form] : selector.startsWith('h1') ? [h] : q(selector);"
    + "site.form.action = hosted.destination; site.form.contains = node => site.form.elements.includes(node);"
    + "site.email.validity = site.attachment.validity = { valid: true }; site.email.required = site.attachment.required = true;"
    + "site.button.name = ''; site.attachment.accept = '.pdf,.docx';"
    + "for (const node of site.form.elements) node.scrollIntoView = () => { site.state.target = node; };"
  );
  return { ...f, perform: async command => JSON.parse(JSON.stringify(await f.run(
    'evaluate(hosted, ' + JSON.stringify(command) + ')'))) };
}

test('hosted form binds actual fields, approved bytes and one click without claiming a receipt', async () => {
  const f = hostedFixture();
  const first = await f.perform({ kind: 'inspect_application' });
  assert.equal(first.outcome, 'observed');
  assert.equal(first.destination, hostedPost);
  assert.deepEqual(first.controls, [
    { id: 'field-1', kind: 'email', label: 'Contact email', required: true, acceptedMediaTypes: [] },
    { id: 'field-2', kind: 'file', label: 'Supporting document', required: true,
      acceptedMediaTypes: ['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'] },
    { id: 'field-3', kind: 'activate', label: 'Continue', required: false, acceptedMediaTypes: [] },
  ]);
  assert.equal(f.run('site.state.valueReads'), 0);
  const witness = first.witness;
  const check = () => f.perform({ kind: 'check_application', witness, formDigest: first.formDigest });
  assert.deepEqual(await check(), first);
  const contact = { controlId: 'field-1', value: email.value };
  const docx = Buffer.from('synthetic DOCX bytes');
  const file = { name: 'reviewed.docx', mediaType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    size: docx.length, sha256: createHash('sha256').update(docx).digest('hex') };
  assert.deepEqual(await f.perform({ kind: 'place', witness, ...contact }), { outcome: 'placement_attempted' });
  assert.deepEqual(await f.perform({ kind: 'upload_transfer', witness, controlId: 'field-2', file, bytes: [] }),
    { outcome: 'unsupported' });
  const transfer = { kind: 'upload_transfer', witness, controlId: 'field-2', file, bytes: [...docx] };
  assert.deepEqual(JSON.parse(JSON.stringify(await f.run(
    '((command) => evaluate(hosted, {...command, bytes: Uint8Array.from(command.bytes)}))(' + JSON.stringify(transfer) + ')'))),
  { outcome: 'placement_attempted' });
  assert.deepEqual(Buffer.from(await f.run('site.attachment.files[0].arrayBuffer()')), docx);
  assert.deepEqual(await check(), first);
  const submit = { kind: 'submit', witness, controlId: 'field-3', approved: [contact, { controlId: 'field-2', file }] };
  f.run('site.email.validity.valid = false');
  assert.deepEqual(await f.perform(submit), { outcome: 'unsupported' });
  f.run('site.email.validity.valid = true');
  assert.deepEqual(await f.perform(submit), { outcome: 'uncertain' });
  assert.deepEqual(await f.perform(submit), { outcome: 'stale' });
  assert.deepEqual(await f.perform({ kind: 'inspect_application' }), { outcome: 'stale' });
  assert.deepEqual(f.effects(), [['email', 'input'], ['email', 'change'], ['document', 'input'],
    ['document', 'change'], ['activate', 'submit']]);
});

test('hosted form refuses a different document, form or challenge without reading applicant values', async () => {
  for (const wrong of [hostedPage.replace('source=public', 'source=other'), hostedPage.replace('example', 'another'),
    hostedPage.replace('#form', '#other'), hostedPage.replace('jobs.lever.co', 'jobs.lever.co.invalid')]) {
    const f = hostedFixture(wrong);
    assert.deepEqual(await f.perform({ kind: 'inspect_application' }), { outcome: 'stale' });
    assert.deepEqual(f.effects(), []);
  }
  for (const [change, outcome] of [
    ["site.email.required = false", 'stale'],
    ["site.form.action = hosted.destination.replace('example', 'another')", 'unsupported'],
    ["site.form.elements.push(site.node('secret', { type:'hidden', form:site.form }))", 'unsupported'],
    ["document.querySelectorAll = selector => selector.startsWith('input') ? [site.email] : []", 'awaiting_person'],
  ]) {
    const f = hostedFixture();
    const first = await f.perform({ kind: 'inspect_application' });
    f.run(change);
    assert.deepEqual(await f.perform({ kind: 'check_application', witness: first.witness, formDigest: first.formDigest }), { outcome });
    assert.equal(f.run('site.state.valueReads'), 0);
    assert.deepEqual(f.effects(), []);
  }
});

test('the isolated runtime transfers the chosen PDF in chunks and rejects a different transfer', async () => {
  const f = hostedFixture();
  f.run(isolatedSource);
  const scope = { sessionId: randomUUID(), grantRevision: 1, deadline: Date.now() + 20000, url: hostedPage };
  const declared = Buffer.from('%PDF-1.7 synthetic bytes');
  const file = { name: 'reviewed.pdf', mediaType: 'application/pdf', size: declared.length,
    sha256: createHash('sha256').update(declared).digest('hex') };
  const execute = async action => JSON.parse(JSON.stringify(await f.run(
    '__kareeroPortalDocument(' + JSON.stringify(scope) + ', {' + 'route:hosted, ...' + JSON.stringify(action) + '})')));
  const form = await execute({ kind: 'form', command: { kind: 'inspect_application' } });
  assert.equal(form.outcome, 'observed');
  const transferId = randomUUID();
  const begin = { kind: 'file_begin', transferId, controlId: 'field-2', witness: form.witness, file };
  assert.deepEqual(await execute(begin), { outcome: 'transfer_started' });
  assert.deepEqual(await execute({ kind: 'file_chunk', transferId: randomUUID(), offset: 0, data: declared.toString('base64') }),
    { outcome: 'stale' });
  assert.deepEqual(f.effects(), []);
  assert.deepEqual(await execute(begin), { outcome: 'transfer_started' });
  assert.deepEqual(await execute({ kind: 'file_chunk', transferId, offset: 0, data: declared.toString('base64') }),
    { outcome: 'chunk_received', bytes: declared.length });
  assert.deepEqual(await execute({ kind: 'file_finish', transferId }), { outcome: 'placement_attempted' });
  assert.deepEqual(Buffer.from(await f.run('site.attachment.files[0].arrayBuffer()')), declared);
});
