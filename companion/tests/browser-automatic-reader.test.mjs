import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { test } from 'node:test';
import { automaticReader, publicationDigest } from '../src/browser-automatic-reader.mjs';
import { HOST_NAME } from '../src/browser-session-wire.mjs';

const readId = '11111111-1111-4111-8111-111111111111';
const goalId = '22222222-2222-4222-8222-222222222222';
const context = { version: 2, readId, goalId, grantRevision: 3 };
const origin = 'https://workshop.example';
const safe = origin + '/jobs/42';
const exact = safe + '?utm_source=public#responsibilities';
const selectionDigest = createHash('sha256').update(['kareero-retained-tab-v1', readId, exact].join('\0')).digest('hex');
const span = (value, block) => ({ value, source: { kind: 'text_span', block, start: 0, end: Buffer.byteLength(value) } });
const evidence = { blocks: ['Pâtissier', 'Expérience du fournil.', 'Genève'], title: span('Pâtissier', 0),
  description: span('Expérience du fournil.', 1), complete: false,
  requirements: [], location: span('Genève', 2), identity: null, channels: [] };
const approval = () => ({ ...context, type: 'automatic_reader_offer', origin, selectionDigest,
  expiresAt: Math.floor(Date.now() / 1000) + 60 });
const navigate = (url = exact) => ({ ...context, type: 'automatic_reader_navigate', url, selectionDigest, sequence: 1 });

function event() {
  const callbacks = [];
  return { addListener: fn => callbacks.push(fn), fire: (...args) => callbacks.forEach(fn => fn(...args)) };
}
function fixture({
  granted = true, replace = false, redirect = false, changeBeforeLaunch = false, observation,
  focusDelay = 0, grantLookup, offerOverride,
} = {}) {
  const frames = [];
  const open = [];
  const captured = [];
  const inspections = [];
  let tab = { id: 8, windowId: 2, url: 'https://unrelated.example/', status: 'complete', active: true };
  let doc = 'original';
  let waits = [];
  let permissionReads = 0;
  let offerDeadline;
  const onMessage = event(), onDisconnect = event(), onUpdated = event();
  const port = { onMessage, onDisconnect, disconnect: () => onDisconnect.fire(),
    postMessage: value => { frames.push(value); for (const resolve of waits.splice(0)) resolve(value); } };
  const window = { id: 2, type: 'normal', focused: true };
  const api = {
    tabs: { onUpdated, onRemoved: event(), onActivated: event(), query: async () => [tab],
      create: async input => {
        open.push(input);
        tab = { ...tab, id: 10, url: input.url };
        if (redirect) onUpdated.fire(tab.id, { url: safe + '/other' }, tab);
        return tab;
      } },
    windows: { getLastFocused: async () => window, get: async () => window, onFocusChanged: event() },
    permissions: { contains: async value => {
      permissionReads++;
      assert.deepEqual(value, { origins: [origin + '/*'] });
      return grantLookup ? grantLookup(permissionReads) : granted;
    } },
    runtime: { connectNative: name => { assert.equal(name, HOST_NAME); return port; } },
    scripting: { executeScript: async ({ target, args, func }) => {
      inspections.push({ target, kind: func?.name === 'publicationFocused' ? 'focus' : args ? 'read' : 'document' });
      if (func?.name === 'publicationFocused') return [{ frameId: 0, documentId: doc, result: focusDelay-- <= 0 }];
      if (!args) return [{ frameId: 0, documentId: doc, result: tab.url }];
      captured.push(target);
      if (replace) doc = 'replaced';
      return [{ frameId: 0, documentId: doc, result: observation ?? { ...evidence, outcome: 'publication_candidate' } }];
    } },
  };
  const reader = automaticReader(api, { delay: async () => {} });
  const wait = () => new Promise(resolve => { waits.push(resolve); });
  async function start(purpose) {
    const hello = wait();
    const reply = reader.start();
    assert.deepEqual(await hello, { type: 'automatic_reader_hello', version: 2 });
    const offer = offerOverride?.() ?? approval();
    offerDeadline = offer.expiresAt * 1000;
    onMessage.fire(purpose ? { ...offer, purpose } : offer);
    const response = await reply;
    if (changeBeforeLaunch) granted = false;
    return response;
  }
  const switchTab = () => { tab = { id: 77, windowId: 2, url: 'https://replacement.example/', status: 'complete', active: true }; api.tabs.onActivated.fire({ tabId: 77, windowId: 2 }); };
  return { reader, start, wait, frames, open, captured, inspections, switchTab, onMessage, onDisconnect,
    permissionReads: () => permissionReads, offerDeadline: () => offerDeadline, grant: () => { granted = true; } };
}

test('publication digest matches the native UTF-8 vector', async () => {
  const vector = { blocks: ['Pâtissier', 'Genève'], title: span('Pâtissier', 0),
    description: { value: 'Expérience du fournil.', source: { kind: 'semantic_field', field: 'description' } },
    complete: true, requirements: [], location: span('Genève', 1), identity: null, channels: [] };
  assert.equal(await publicationDigest({ ...context, selectionDigest: 'a'.repeat(64) }, safe, vector),
    'c592e52285985d847d29b2ca7248d72a9bd32678bf37eea57b8c05ccdb4a44be');
  vector.blocks.push(vector.description.value);
  assert.equal(await publicationDigest({ ...context, selectionDigest: 'a'.repeat(64) }, safe, vector),
    '3fff8c7ba5f95d87c0bb57a42d6d31fa3b60c57613c85bf9399957735e9517f6');
  const semantic = (value, field) => ({ value, source: { kind: 'semantic_field', field } });
  const channel = (kind, label, url, block) => ({ kind, label, url, source: span(label, block).source });
  const full = {
    blocks: ['Pâtissier', 'Expérience du fournil.', 'Maîtrise du levain', 'Genève',
      'Équipe du Rhône', 'POST-42', 'Candidater', 'Déposer', 'Contact général'],
    title: span('Pâtissier', 0),
    description: semantic('Expérience du fournil.', 'description'),
    complete: true,
    requirements: [semantic('Maîtrise du levain', 'qualifications')],
    location: span('Genève', 3),
    identity: { organization: semantic('Équipe du Rhône', 'hiringOrganization'), postingId: semantic('POST-42', 'identifier') },
    channels: [
      channel('application_link', 'Candidater', origin + '/apply/42', 6),
      channel('application_control', 'Déposer', null, 7),
      channel('contact_hint', 'Contact général', null, 8),
    ],
  };
  assert.equal(await publicationDigest({ ...context, selectionDigest: 'a'.repeat(64) }, safe, full),
    'e766eb6500fe778bd1b69fa6a137ecaa61a871438ea0de8658bd1b523b7e16e5');
});

test('an approved exact address opens once and the result binds a rendered candidate', async () => {
  const f = fixture({ focusDelay: 3 });
  try {
    assert.deepEqual(await f.start(), { state: 'waiting_for_read' });
    assert.deepEqual(f.open, []);
    assert.deepEqual(f.frames[1], { ...context, type: 'automatic_reader_ready', state: 'ready' });
    const reply = f.wait();
    f.onMessage.fire(navigate());
    const result = await reply;
    assert.deepEqual(f.open, [{ windowId: 2, active: true, url: exact }]);
    assert.deepEqual(f.captured, [{ tabId: 10, documentIds: ['original'] }]);
    assert.equal(result.outcome, 'publication_candidate');
    assert.deepEqual(f.reader.recovery(), { state: 'none' });
    assert.equal(result.evidenceDigest, await publicationDigest({ ...context, selectionDigest }, safe, evidence));
    assert.equal(result.url, safe);
    assert.doesNotMatch(JSON.stringify(result), /utm_source|#responsibilities/u);
    f.onMessage.fire(navigate());
    assert.equal(f.open.length, 1);
    assert.equal(f.reader.isOpen(), false);
  } finally { f.reader.end(); }
});

test('a later tab switch cannot redirect the approved site read', async () => {
  const f = fixture({ granted: false });
  try {
    assert.deepEqual(await f.start(), { state: 'permission_required', origin, readId });
    f.switchTab();
    assert.deepEqual(f.open, []);
    assert.deepEqual(f.inspections, []);
    f.grant();
    assert.deepEqual(await f.reader.approve(readId, true), { state: 'waiting_for_read' });
    assert.equal(f.permissionReads(), 2);
    assert.deepEqual(f.open, []);
    const reply = f.wait();
    f.onMessage.fire(navigate());
    assert.equal((await reply).outcome, 'publication_candidate');
    assert.deepEqual(f.open, [{ windowId: 2, active: true, url: exact }]);
    assert.deepEqual(f.captured, [{ tabId: 10, documentIds: ['original'] }]);
    assert.ok(f.inspections.some(item => item.kind === 'document'));
    assert.ok(f.inspections.some(item => item.kind === 'focus'));
    assert.ok(f.inspections.every(item => item.target.tabId === 10));
    assert.ok(f.inspections.filter(item => item.kind === 'read').every(item =>
      JSON.stringify(item.target.documentIds) === JSON.stringify(['original'])));
  } finally { f.reader.end(); }
});

test('an origin approval must be positive in Chrome and a revoked grant prevents any navigation', async () => {
  const denied = fixture({ granted: false });
  try {
    assert.deepEqual(await denied.start(), { state: 'permission_required', origin, readId });
    const frame = denied.wait();
    assert.deepEqual(await denied.reader.approve(readId, true), { state: 'unavailable' });
    assert.equal((await frame).state, 'permission_required');
    assert.equal(denied.open.length, 0);
  } finally { denied.reader.end(); }
  const revoked = fixture({ changeBeforeLaunch: true });
  try {
    await revoked.start();
    const frame = revoked.wait();
    revoked.onMessage.fire(navigate());
    assert.equal((await frame).outcome, 'permission_required');
    assert.equal(revoked.open.length, 0);
  } finally { revoked.reader.end(); }
});

test('wrong selection, redirect and document replacement cannot emit a publication', async () => {
  const wrong = fixture();
  try {
    await wrong.start();
    wrong.onMessage.fire(navigate(exact.replace('responsibilities', 'overview')));
    for (let attempt = 0; attempt < 100 && wrong.reader.isOpen(); attempt++) {
      await new Promise(resolve => setTimeout(resolve, 1));
    }
    assert.equal(wrong.reader.isOpen(), false);
    assert.equal(wrong.open.length, 0);
  } finally { wrong.reader.end(); }
  for (const control of [{ replace: true }, { redirect: true }, { focusDelay: Infinity },
    { observation: { outcome: 'needs_navigation' } }]) {
    const f = fixture(control);
    try {
      await f.start();
      const frame = f.wait();
      f.onMessage.fire(navigate());
      const result = await frame;
      assert.equal(result.outcome, control.observation ? 'needs_navigation' : 'wrong_document');
      assert.equal(result.evidence, null);
      assert.equal(f.open.length, 1);
      if (control.focusDelay) assert.equal(f.captured.length, 0);
    } finally { f.reader.end(); }
  }
});

const form = { action: `${origin}/jobs/42/application`, fields: [
  { kind: 'email', required: true }, { kind: 'file', required: true }, { kind: 'textarea', required: false },
] };

test('application form uses the normal paired reader and keeps the full destination out of its result', async () => {
  const f = fixture({ observation: { outcome: 'observed', form } });
  try {
    assert.deepEqual(await f.start('application_form'), { state: 'waiting_for_form' });
    const reply = f.wait();
    f.onMessage.fire(navigate());
    const result = await reply;
    assert.deepEqual(f.open, [{ windowId: 2, active: true, url: exact }]);
    assert.deepEqual(f.captured, [{ tabId: 10, documentIds: ['original'] }]);
    assert.deepEqual(result, { type: 'application_form_result', ...context, sequence: 1,
      selectionDigest, outcome: 'observed', form });
    assert.doesNotMatch(JSON.stringify(result), /utm_source|#responsibilities/u);
    f.onMessage.fire(navigate());
    assert.equal(f.open.length, 1);
  } finally { f.reader.end(); }
});

test('application form keeps ambiguity and rejects an unbound or externally directed result', async () => {
  for (const [options, outcome] of [
    [{ observation: { outcome: 'ambiguous', form: null } }, 'ambiguous'],
    [{ observation: { outcome: 'observed', form: { ...form, action: 'https://foreign.example/submit' } } }, 'ambiguous'],
    [{ observation: { outcome: 'observed', form: { ...form, fields: [{ kind: 'email', value: 'sample@example.invalid' }] } } }, 'ambiguous'],
    [{ observation: { outcome: 'observed', form }, replace: true }, 'wrong_document'],
    [{ observation: { outcome: 'observed', form }, redirect: true }, 'wrong_document'],
  ]) {
    const f = fixture(options);
    try {
      await f.start('application_form');
      const reply = f.wait();
      f.onMessage.fire(navigate());
      assert.deepEqual(await reply, { type: 'application_form_result', ...context, sequence: 1,
        selectionDigest, outcome, form: null });
    } finally { f.reader.end(); }
  }
});

test('passive recovery reports only the current explicit site decision', async () => {
  for (const granted of [false, true]) {
    const f = fixture({ granted: false });
    try {
      assert.deepEqual(f.reader.recovery(), { state: 'none' });
      await f.start();
      assert.deepEqual(f.reader.recovery(), { state: 'permission_pending' });
      assert.equal(f.permissionReads(), 1);
      assert.equal(f.frames.length, 1);
      assert.deepEqual(await f.reader.approve(goalId, granted), { state: 'unavailable' });
      assert.deepEqual(f.reader.recovery(), { state: 'permission_pending' });
      assert.deepEqual(await f.reader.approve(readId, granted), { state: 'unavailable' });
      assert.deepEqual(f.reader.recovery(), { state: 'access_unconfirmed' });
      assert.equal(f.permissionReads(), granted ? 2 : 1);
      assert.equal(f.frames.length, 2);
      assert.deepEqual(f.open, []);
      assert.deepEqual(f.captured, []);
      f.reader.end();
      assert.deepEqual(f.reader.recovery(), { state: 'none' });
    } finally { f.reader.end(); }
  }
});

test('recovery cannot expose an unchecked, positive or expired offer', async () => {
  let releaseLookup, admittedLookup;
  const enteredLookup = new Promise(resolve => { admittedLookup = resolve; });
  const f = fixture({ grantLookup: () => new Promise(resolve => {
    releaseLookup = resolve;
    admittedLookup();
  }) });
  try {
    const started = f.start();
    await enteredLookup;
    assert.deepEqual(f.reader.recovery(), { state: 'none' });
    assert.deepEqual(await f.reader.approve(readId, false), { state: 'unavailable' });
    releaseLookup(true);
    assert.deepEqual(await started, { state: 'waiting_for_read' });
    assert.deepEqual(f.reader.recovery(), { state: 'none' });
  } finally { f.reader.end(); }

  const clock = Date.now;
  const begin = clock();
  const expiresAt = Math.floor(begin / 1000) + 60;
  const expired = fixture({ granted: false, offerOverride: () => ({ ...approval(), expiresAt }) });
  try {
    await expired.start();
    Date.now = () => expiresAt * 1000;
    assert.deepEqual(expired.reader.recovery(), { state: 'none' });
    assert.equal(expired.permissionReads(), 1);
  } finally {
    Date.now = clock;
    expired.reader.end();
  }
});

test('a late grant cannot restore an ended decision or be requested twice', async () => {
  let complete;
  const f = fixture({ grantLookup: count => count === 1 ? false : new Promise(resolve => { complete = resolve; }) });
  try {
    await f.start();
    const observer = decisionPort();
    f.reader.observeDecision(observer);
    observer.onMessage.fire({ readId, origin });
    assert.equal(observer.messages.length, 1);
    observer.disconnect();
    const pending = f.reader.approve(readId, true);
    assert.deepEqual(f.reader.recovery(), { state: 'permission_pending' });
    assert.deepEqual(await f.reader.approve(readId, false), { state: 'unavailable' });
    assert.equal(f.permissionReads(), 2);
    f.reader.end();
    complete(true);
    assert.deepEqual(await pending, { state: 'unavailable' });
    assert.deepEqual(f.reader.recovery(), { state: 'none' });
    assert.equal(f.frames.length, 1);
    assert.deepEqual(f.open, []);
  } finally { f.reader.end(); }
});

function decisionPort() {
  const messages = [];
  let closed = 0;
  return { messages, closed: () => closed, onMessage: event(), onDisconnect: event(),
    postMessage: value => messages.push(value),
    disconnect() { closed++; this.onDisconnect.fire(); } };
}

test('one live decision observer binds the exact offer and retires without affecting another visit', async () => {
  const f = fixture({ granted: false });
  try {
    const offer = await f.start();
    const message = { readId: offer.readId, origin: offer.origin };
    for (const bad of [{ ...message, extra: true }, { ...message, readId: goalId },
      { ...message, origin: origin + '/jobs' }]) {
      const wrong = decisionPort();
      f.reader.observeDecision(wrong);
      wrong.onMessage.fire(bad);
      assert.equal(wrong.closed(), 1);
      assert.deepEqual(wrong.messages, []);
    }

    const first = decisionPort();
    f.reader.observeDecision(first);
    first.onMessage.fire(message);
    assert.equal(first.messages.length, 1);
    assert.deepEqual(first.messages[0], { state: 'current', deadline: f.offerDeadline() });
    const conflict = decisionPort();
    f.reader.observeDecision(conflict);
    conflict.onMessage.fire(message);
    assert.equal(conflict.closed(), 1);
    assert.deepEqual(conflict.messages, []);
    assert.equal(first.closed(), 0);
    first.onMessage.fire(message);
    assert.equal(first.closed(), 1);
    assert.equal(first.messages.length, 1);

    const departed = decisionPort();
    f.reader.observeDecision(departed);
    departed.onMessage.fire(message);
    departed.disconnect();
    assert.deepEqual(f.reader.recovery(), { state: 'permission_pending' });
    f.reader.end();

    await f.start();
    const later = decisionPort();
    f.reader.observeDecision(later);
    departed.onDisconnect.fire();
    departed.onMessage.fire(message);
    later.onMessage.fire(message);
    assert.equal(later.messages.length, 1);
    f.onDisconnect.fire();
    assert.equal(later.closed(), 1);
    assert.deepEqual(await f.reader.approve(readId, true), { state: 'unavailable' });
    assert.equal(f.permissionReads(), 2);
    assert.deepEqual(f.open, []);
  } finally { f.reader.end(); }
});

test('observer closes on approval, End, or expiry even before a delayed timeout callback', async () => {
  const clock = Date.now;
  const start = clock();
  const expiresAt = Math.floor(start / 1000) + 60;
  const f = fixture({ granted: false, offerOverride: () => ({ ...approval(), expiresAt }) });
  try {
    await f.start();
    const expired = decisionPort();
    f.reader.observeDecision(expired);
    Date.now = () => expiresAt * 1000;
    expired.onMessage.fire({ readId, origin });
    assert.equal(expired.closed(), 1);
    assert.deepEqual(expired.messages, []);
    const afterExpiry = decisionPort();
    f.reader.observeDecision(afterExpiry);
    assert.equal(afterExpiry.closed(), 1);
    assert.deepEqual(await f.reader.approve(readId, true), { state: 'unavailable' });
    assert.equal(f.permissionReads(), 1);
  } finally {
    Date.now = clock;
    f.reader.end();
  }

  for (const finish of ['end', 'approve']) {
    const active = fixture({ granted: false });
    try {
      await active.start();
      const observer = decisionPort();
      active.reader.observeDecision(observer);
      observer.onMessage.fire({ readId, origin });
      assert.equal(observer.messages.length, 1);
      if (finish === 'end') active.reader.end();
      else assert.deepEqual(await active.reader.approve(readId, false), { state: 'unavailable' });
      assert.equal(observer.closed(), 1);
      assert.deepEqual(active.open, []);
    } finally { active.reader.end(); }
  }
});

test('the effective offer timer closes an acknowledged observer', async () => {
  const clock = Date.now;
  const timer = globalThis.setTimeout;
  const start = clock();
  const expiresAt = Math.floor(start / 1000) + 60;
  const f = fixture({ granted: false, offerOverride: () => ({ ...approval(), expiresAt }) });
  try {
    await f.start();
    Date.now = () => expiresAt * 1000 - 20;
    let expire;
    globalThis.setTimeout = (callback, delay) => {
      assert.equal(delay, 20);
      expire = callback;
      return timer(callback, 60_000);
    };
    const observer = decisionPort();
    f.reader.observeDecision(observer);
    globalThis.setTimeout = timer;
    observer.onMessage.fire({ readId, origin });
    assert.deepEqual(observer.messages, [{ state: 'current', deadline: expiresAt * 1000 }]);
    Date.now = () => expiresAt * 1000;
    expire();
    assert.equal(observer.closed(), 1);
    assert.deepEqual(f.reader.recovery(), { state: 'none' });
    assert.equal(f.permissionReads(), 1);
  } finally {
    globalThis.setTimeout = timer;
    Date.now = clock;
    f.reader.end();
  }
});
