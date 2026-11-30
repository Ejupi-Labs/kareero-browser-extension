import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createController, mountPopup } from '../src/popup.mjs';
import { FIXTURE_URL } from '../src/listing.mjs';

const timestamp = '2026-11-30T12:00:00.000Z';
const observation = {schemaVersion: 1, source: {kind: 'odoo-recruitment', origin: 'http://127.0.0.1:18669', listingId: '1', originalUrl: FIXTURE_URL}, title: 'Kareero Fixture — Synthetic Research Associate', employer: null, excerpt: 'Synthetic vacancy for the local Kareero recruitment fixture.', observedAt: timestamp};
const tab = {id: 5, windowId: 7, active: true, url: FIXTURE_URL};
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return {promise, resolve}; };
const event = () => { const handlers = new Set(); return {addListener: fn => handlers.add(fn), removeListener: fn => handlers.delete(fn), emit: (...args) => { for (const fn of handlers) fn(...args); }, size: () => handlers.size}; };
function setup({query, execute, timeoutMs = 100} = {}) {
  const calls = [], states = [], events = {activated: event(), removed: event(), updated: event(), focus: event()};
  const api = {tabs: {onActivated: events.activated, onRemoved: events.removed, onUpdated: events.updated, query: async options => { calls.push(['query', options]); return query ? query(calls) : [tab]; }}, windows: {onFocusChanged: events.focus}, scripting: {executeScript: async request => { calls.push(['script', request]); if (execute) return execute(request, calls); return [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation} : true}]; }}};
  const controller = createController({api, view: {render: state => states.push(state)}, timeoutMs, now: () => new Date(timestamp)});
  return {api, calls, states, events, controller};
}
const scripts = calls => calls.filter(([kind]) => kind === 'script').map(([, request]) => request);
const flush = () => new Promise(resolve => setImmediate(resolve));

test('opening and dismissal perform no listing reads', () => {
  const f = setup(); assert.equal(f.states.at(-1).state, 'initial'); assert.equal(f.calls.length, 0); f.controller.dispose(); assert.equal(f.calls.length, 0); assert.equal(f.events.activated.size(), 0);
});
test('explicit Read targets the browser-issued document and rechecks before preview', async () => {
  const f = setup(); await f.controller.read(); assert.equal(f.states.at(-1).state, 'preview'); assert.deepEqual(f.states.at(-1).observation, observation);
  const requests = scripts(f.calls); assert.equal(requests.length, 3); assert.deepEqual(requests[0].target, {tabId: 5, frameIds: [0]}); assert.deepEqual(requests[1].target, {tabId: 5, documentIds: ['document-a']}); assert.deepEqual(requests[2].target, {tabId: 5, frameIds: [0]});
  assert.equal(f.calls.filter(([kind]) => kind === 'query').length, 3);
});
test('same URL with a replaced frame, another tab, permission refusal and unsupported pages do not preview', async () => {
  let count = 0; const replaced = setup({execute: request => [{frameId: 0, documentId: ++count === 3 ? 'document-b' : 'document-a', result: request.args ? {kind: 'preview', observation} : true}]}); await replaced.controller.read(); assert.equal(replaced.states.at(-1).state, 'changed');
  let n = 0; const changed = setup({query: () => [++n === 1 ? tab : {...tab, id: 8}]}); await changed.controller.read(); assert.equal(changed.states.at(-1).state, 'changed'); assert.equal(scripts(changed.calls).length, 2);
  const denied = setup({execute: () => { throw new Error('private browser error'); }}); await denied.controller.read(); assert.equal(denied.states.at(-1).state, 'inaccessible'); assert.doesNotMatch(denied.states.at(-1).message, /private/);
  const unsupported = setup({query: () => [{...tab, url: FIXTURE_URL + '?token=private'}]}); await unsupported.controller.read(); assert.equal(unsupported.states.at(-1).state, 'unsupported'); assert.equal(scripts(unsupported.calls).length, 0);
});
test('unverified or malformed data is never displayed as a preview', async () => {
  for (const result of [{kind: 'unverifiable'}, {kind: 'preview', observation: {...observation, extra: 'unexpected'}}, {kind: 'preview', observation: {...observation, observedAt: '2020-01-01'}}]) {
    const f = setup({execute: request => [{frameId: 0, documentId: 'document-a', result: request.args ? result : true}]}); await f.controller.read(); assert.equal(f.states.at(-1).state, 'unverifiable'); assert.equal(f.states.at(-1).observation, null);
  }
});
test('timeout or disposal during the post-extraction tab query starts no later witness', async () => {
  for (const end of ['timeout', 'dispose']) {
    const pending = deferred(); let queryCount = 0;
    const f = setup({timeoutMs: 15, query: () => ++queryCount === 2 ? pending.promise : [tab]});
    const task = f.controller.read(); while (queryCount < 2) await flush();
    if (end === 'dispose') f.controller.dispose(); else await task;
    pending.resolve([tab]); await flush(); await flush();
    if (end === 'timeout') assert.equal(f.states.at(-1).state, 'timeout');
    assert.equal(scripts(f.calls).length, 2);
  }
});
test('repeated activation, context change and late extraction cannot replace newer state', async () => {
  const pending = deferred(); let extracting = false;
  const f = setup({execute: request => { if (request.args) { extracting = true; return pending.promise; } return [{frameId: 0, documentId: 'document-a', result: true}]; }});
  const first = f.controller.read(); while (!extracting) await flush(); await f.controller.read(); assert.equal(scripts(f.calls).length, 2);
  f.events.activated.emit({windowId: 7, tabId: 8}); assert.equal(f.states.at(-1).state, 'changed');
  pending.resolve([{frameId: 0, documentId: 'document-a', result: {kind: 'preview', observation}}]); await first; assert.equal(f.states.at(-1).state, 'changed');
});
test('a later successful Read owns the view even when an older extraction finishes last', async () => {
  const pending = deferred(); let extractCount = 0;
  const f = setup({execute: request => { if (!request.args) return [{frameId: 0, documentId: 'document-a', result: true}]; if (++extractCount === 1) return pending.promise; return [{frameId: 0, documentId: 'document-a', result: {kind: 'preview', observation}}]; }});
  const first = f.controller.read(); while (extractCount < 1) await flush(); f.events.updated.emit(5, {status: 'loading'}); await f.controller.read(); assert.equal(f.states.at(-1).state, 'preview');
  pending.resolve([{frameId: 0, documentId: 'document-a', result: {kind: 'preview', observation: {...observation, title: 'Old result'}}}]); await first; assert.equal(f.states.at(-1).observation.title, observation.title);
  f.events.updated.emit(5, {status: 'loading'}); assert.equal(f.states.at(-1).state, 'changed'); assert.equal(f.states.at(-1).observation, null);
});
test('a late final witness after timeout or disposal starts no further query', async () => {
  for (const end of ['timeout', 'dispose']) {
    const pending = deferred(); let scriptCount = 0;
    const f = setup({timeoutMs: 15, execute: request => { scriptCount++; if (scriptCount === 3) return pending.promise; return [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation} : true}]; }});
    const task = f.controller.read(); while (scriptCount < 3) await flush(); if (end === 'dispose') f.controller.dispose(); else await task;
    pending.resolve([{frameId: 0, documentId: 'document-a', result: true}]); await flush(); await flush(); assert.equal(f.calls.filter(([kind]) => kind === 'query').length, 2);
  }
});
test('popup writes listing fields as text and leaves its Read control present', async () => {
  const f = setup(), elements = new Map();
  f.api.scripting.executeScript = async request => [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation: {...observation, observedAt: request.args[1]}} : true}];
  for (const id of ['read', 'status', 'preview', 'title', 'employer', 'source', 'url', 'time', 'excerpt']) elements.set(id, {textContent: '', hidden: false, attributes: {}, handlers: {}, setAttribute(k, v) { this.attributes[k] = v; }, addEventListener(k, fn) { this.handlers[k] = fn; }});
  const doc = {getElementById: id => elements.get(id), defaultView: {addEventListener() {}}};
  const controller = mountPopup(doc, f.api); assert.equal(elements.get('preview').hidden, true); assert.equal(elements.get('status').textContent, '');
  await elements.get('read').handlers.click({isTrusted: false}); assert.equal(elements.get('preview').hidden, true);
  await elements.get('read').handlers.click({isTrusted: true}); assert.equal(elements.get('preview').hidden, false); assert.equal(elements.get('title').textContent, observation.title); assert.equal(elements.get('employer').textContent, 'Employer not identified on this listing.'); assert.equal(elements.get('url').textContent, FIXTURE_URL); assert.equal(elements.get('read').attributes['aria-disabled'], 'false'); controller.dispose();
});
