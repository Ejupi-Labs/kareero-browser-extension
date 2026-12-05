import assert from 'node:assert/strict';
import { randomBytes, randomUUID, webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createContext, runInContext } from 'node:vm';

const credentialSource = readFileSync(new URL('../src/browser-portal-credentials.mjs', import.meta.url), 'utf8')
  .replace('export function createPortalCredentialEvaluator', 'function createPortalCredentialEvaluator');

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
  let monotonicOffset = 0;
  const context = createContext({ URL, Event, TextEncoder, structuredClone, performance: { now: () => performance.now() + monotonicOffset },
    crypto: webcrypto });
  const run = script => runInContext(script, context);
  run(`(${installFixture})(${JSON.stringify(intent)})`);
  return { run, effects: () => JSON.parse(JSON.stringify(run('site.effects'))),
    expire: () => { monotonicOffset = 31_000; } };
}

const email = { value: 'applicant@example.invalid' };
async function credentialFixture() {
  const f = fixture('register');
  const identity = { origin: 'https://portal.example', realm: { kind: 'tenant', key: 'synthetic' }, account: email.value };
  const session = { sessionId: randomUUID(), grantRevision: 7, pageRef: randomUUID() };
  const route = { pageUrl: 'https://portal.example/opportunity', destination: 'https://portal.example/register',
    purpose: 'registration', identity, formId: 'reviewed-form', accountMarkerId: 'portal-account',
    realmMarkerId: 'portal-realm', realmLabel: 'Synthetic tenant', accountInputId: 'email',
    passwordInputId: 'password', passwordLabel: 'Password', checkpoints: [{ id: 'human-check', reason: 'mfa' }] };
  f.run(credentialSource);
  f.run('const broker = createPortalCredentialEvaluator()');
  f.run('site.email.value = ' + JSON.stringify(identity.account));
  f.run('site.node("portal-account", { innerText: ' + JSON.stringify(identity.account) + ' })');
  f.run('site.realm = site.node("portal-realm", { innerText: "Synthetic tenant" });'
    + 'site.label = site.node("password-label", { innerText: "Password" });'
    + 'site.password = site.node("password", { tagName: "INPUT", type: "password", form: site.form,'
    + ' autocomplete: "new-password", labels: [site.label] });'
    + 'site.form.elements.push(site.password); site.state.target = site.password;'
    + 'Object.defineProperty(site.password, "value", { get() { throw new Error("Unexpected password read"); },'
    + 'set() { site.effects.push(["password", "write"]); } });');
  const observed = JSON.parse(JSON.stringify(await f.run('broker.observe(' + JSON.stringify(route) + ', ' + JSON.stringify(session) + ')')));
  assert.equal(observed.outcome, 'observed');
  assert.match(observed.witness.formDigest, /^[a-f0-9]{64}$/u);
  const challenge = { ...session, type: 'credential_preflight', seq: 3, actionId: randomUUID(),
    attemptRef: randomUUID(), witnessRef: observed.witness.witnessRef, identity, purpose: route.purpose,
    deadline: Date.now() + 10_000 };
  const preflight = fields => f.run('broker.preflight(' + JSON.stringify({ ...challenge, ...fields }) + ')');
  const fill = (ready, fields) => f.run('broker.fill(' + JSON.stringify({ type: 'credential_fill',
    sessionId: session.sessionId, grantRevision: session.grantRevision, seq: 4, actionId: challenge.actionId,
    readyRef: ready.readyRef, password: randomBytes(32).toString('base64url'), ...fields }) + ')');
  return { ...f, preflight, fill };
}

test('the broker-compatible browser control consumes one readiness with no password read or activation', async () => {
  const f = await credentialFixture();
  const ready = f.preflight();
  assert.equal(ready.type, 'credential_ready');
  assert.deepEqual(Object.keys(ready), ['type', 'sessionId', 'seq', 'actionId', 'readyRef']);
  const result = f.fill(ready);
  assert.equal(result.outcome, 'filled');
  assert.deepEqual(Object.keys(result), ['type', 'sessionId', 'seq', 'actionId', 'outcome']);
  assert.equal(f.fill(ready), null);
  assert.deepEqual(f.effects(), [['password', 'write'], ['password', 'input'], ['password', 'change']]);
});

test('credential release refuses cross-scope preflight, stale form, challenge and late release', async () => {
  const wrong = await credentialFixture();
  assert.equal(wrong.preflight({ grantRevision: 8 }), null);
  assert.deepEqual(wrong.effects(), []);
  for (const [change, outcome, reason] of [
    [f => f.run("site.realm.innerText = 'Different realm'"), 'no_effect', 'scope_mismatch'],
    [f => f.run("site.password.labels = [site.node('new-label', { innerText: 'Password' })]"), 'no_effect', 'stale_page'],
    [f => f.run("site.node('human-check')"), 'awaiting_person', 'mfa'],
    [f => f.expire(), 'no_effect', 'revoked'],
  ]) {
    const f = await credentialFixture();
    const ready = f.preflight();
    change(f);
    const result = f.fill(ready);
    assert.equal(result.outcome, outcome);
    assert.equal(result.reason, reason);
    assert.deepEqual(f.effects(), []);
  }
});
