import assert from 'node:assert/strict';
import { File } from 'node:buffer';
import { createHash, randomUUID, webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createContext, runInContext } from 'node:vm';

const pdf = Array.from(Buffer.from('%PDF-1.7 synthetic materials'));
const reviewedFile = { name: 'reviewed.pdf', mediaType: 'application/pdf', size: pdf.length,
  sha256: createHash('sha256').update(Buffer.from(pdf)).digest('hex') };
const evaluatorSource = readFileSync(new URL('../src/browser-portal-page.mjs', import.meta.url), 'utf8')
  .replace('export function createPortalFormEvaluator', 'function createPortalFormEvaluator');

function installFixture(intent) {
  const url = 'https://portal.example/opportunity';
  const route = { pageUrl: url, destination: `https://portal.example/${intent}`, intent,
    formId: 'reviewed-form', context: { id: 'context', text: 'Synthetic opportunity' },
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

function fixture(intent) {
  let hook;
  const context = createContext({ URL, File, Event,
    crypto: { randomUUID, subtle: { async digest(...args) { await hook?.(); return webcrypto.subtle.digest(...args); } } } });
  const run = script => runInContext(script, context);
  run(`(${installFixture})(${JSON.stringify(intent)});\n${evaluatorSource}\nconst evaluate = createPortalFormEvaluator();`);
  const plain = value => JSON.parse(JSON.stringify(value));
  const action = async arguments_ => plain(await run(`evaluate(site.route, ${JSON.stringify(arguments_)})`));
  const inspect = async () => {
    const result = await action({ kind: 'inspect' });
    assert.equal(result.outcome, 'observed');
    return result.witness;
  };
  return { run, action, inspect, effects: () => plain(run('site.effects')), onDigest: callback => { hook = callback; } };
}

const email = { controlId: 'email', value: 'applicant@example.invalid' };
const activate = (kind, witness, approved = [email]) => ({ kind, controlId: 'activate', witness, approved });
const upload = witness => ({ kind: 'upload', controlId: 'document', witness, file: reviewedFile, bytes: pdf });

test('inspection reads no values and registration uses its own reviewed single activation', async () => {
  const f = fixture('register');
  const witness = await f.inspect();
  assert.equal(f.run('site.state.valueReads'), 0);
  assert.deepEqual(await f.action(activate('submit', witness)), { outcome: 'unsupported' });
  assert.deepEqual(f.effects(), []);
  f.run('site.state.target = site.email');
  assert.deepEqual(await f.action({ kind: 'place', witness, ...email }), { outcome: 'placement_attempted' });
  f.run('site.state.target = site.button');
  assert.deepEqual(await f.action(activate('register', witness)), { outcome: 'uncertain' });
  assert.deepEqual(await f.action(activate('register', witness)), { outcome: 'stale' });
  assert.deepEqual(f.effects(), [['email', 'input'], ['email', 'change'], ['activate', 'register']]);
});

test('approved upload checks the digest and application invokes the exact reviewed button once', async () => {
  const f = fixture('submit');
  const witness = await f.inspect();
  f.run(`site.email.value = ${JSON.stringify(email.value)}; site.state.target = site.attachment`);
  assert.deepEqual(await f.action({ ...upload(witness), bytes: pdf.map(() => 0) }), { outcome: 'unsupported' });
  assert.deepEqual(f.effects(), []);
  assert.deepEqual(await f.action(upload(witness)), { outcome: 'placement_attempted' });
  assert.deepEqual(await f.action(upload(witness)), { outcome: 'unsupported' });
  f.run('site.state.target = site.button');
  const approved = [email, { controlId: 'document', file: reviewedFile }];
  assert.deepEqual(await f.action(activate('submit', witness, approved)), { outcome: 'uncertain' });
  assert.deepEqual(f.effects(), [['document', 'input'], ['document', 'change'], ['activate', 'submit']]);
});

test('wrong document, obscured button, changed action and changed answer dispatch nothing', async () => {
  for (const [change, outcome] of [
    ["location.href = 'https://portal.example/elsewhere'", 'stale'],
    ['site.state.obscured = true', 'unsupported'],
    ["site.form.action = 'https://elsewhere.example/register'", 'unsupported'],
    ["site.button.attributes.value = 'changed'", 'unsupported'],
    ["site.email.value = 'changed@example.invalid'", 'stale'],
    ["site.nodes.get('email').push(site.email)", 'unsupported'],
  ]) {
    const f = fixture('register');
    const witness = await f.inspect();
    f.run(`site.email.value = ${JSON.stringify(email.value)}`);
    f.run(change);
    assert.deepEqual(await f.action(activate('register', witness)), { outcome }, change);
    assert.deepEqual(f.effects(), [], change);
  }
});

test('password, one-time code and declared challenges stop inspection and never read answers', async () => {
  for (const change of ["site.email.type = 'password'", "site.email.autocomplete = 'one-time-code'", "site.node('human-check')"]) {
    const f = fixture('register');
    const witness = await f.inspect();
    f.run(change);
    assert.deepEqual(await f.action({ kind: 'inspect' }), { outcome: 'awaiting_person' });
    assert.deepEqual(await f.action(activate('register', witness)), { outcome: 'awaiting_person' });
    assert.equal(f.run('site.state.valueReads'), 0);
    assert.deepEqual(f.effects(), []);
  }
});

test('same-markup form replacement during hashing cannot inherit the upload', async () => {
  const f = fixture('submit');
  const witness = await f.inspect();
  f.run('site.state.target = site.attachment');
  f.onDigest(() => f.run(`const replacement = { ...site.form }; site.nodes.set(site.form.id, [replacement]);
    for (const control of site.form.elements) control.form = replacement;`));
  assert.deepEqual(await f.action(upload(witness)), { outcome: 'stale' });
  assert.deepEqual(f.effects(), []);
});

test('a same-markup replacement before dispatch and a re-observation each invalidate the old witness', async () => {
  const f = fixture('register');
  const witness = await f.inspect();
  f.run("site.email.labels = [site.node('new-label', { innerText: 'Contact email' })]");
  assert.deepEqual(await f.action(activate('register', witness)), { outcome: 'stale' });
  const first = await f.inspect();
  const second = await f.inspect();
  assert.notEqual(first, second);
  assert.deepEqual(await f.action(activate('register', first)), { outcome: 'stale' });
  assert.deepEqual(f.effects(), []);
});

test('a concurrent operation cannot reuse the witness while upload hashing is pending', async () => {
  const f = fixture('submit');
  const witness = await f.inspect();
  f.run('site.state.target = site.attachment');
  let release;
  f.onDigest(() => new Promise(resolve => { release = resolve; }));
  const first = f.action(upload(witness));
  try {
    assert.deepEqual(await f.action(upload(witness)), { outcome: 'busy' });
  } finally {
    release();
  }
  assert.deepEqual(await first, { outcome: 'placement_attempted' });
  assert.deepEqual(f.effects(), [['document', 'input'], ['document', 'change']]);
});

test('a different file with the same name and size cannot be sent', async () => {
  const f = fixture('submit');
  const witness = await f.inspect();
  f.run(`site.email.value = ${JSON.stringify(email.value)};
    site.attachment.files = [new File([new Uint8Array(${pdf.length})], 'reviewed.pdf', { type: 'application/pdf' })];`);
  const approved = [email, { controlId: 'document', file: reviewedFile }];
  assert.deepEqual(await f.action(activate('submit', witness, approved)), { outcome: 'stale' });
  assert.deepEqual(f.effects(), []);
});

test('a file replaced by the input handler prevents a second notification', async () => {
  const f = fixture('submit');
  const witness = await f.inspect();
  f.run(`site.state.target = site.attachment; const dispatch = site.attachment.dispatchEvent;
    site.attachment.dispatchEvent = function (event) { dispatch.call(this, event); this.files = []; };`);
  assert.deepEqual(await f.action(upload(witness)), { outcome: 'uncertain' });
  assert.deepEqual(await f.action(upload(witness)), { outcome: 'stale' });
  assert.deepEqual(f.effects(), [['document', 'input']]);
});

test('an exception after activation is uncertain and emits no retry', async () => {
  const f = fixture('register');
  const witness = await f.inspect();
  f.run(`site.email.value = ${JSON.stringify(email.value)}; const click = site.button.click;
    site.button.click = () => { click(); throw new Error('acknowledgment lost'); };`);
  assert.deepEqual(await f.action(activate('register', witness)), { outcome: 'uncertain' });
  assert.deepEqual(f.effects(), [['activate', 'register']]);
});
