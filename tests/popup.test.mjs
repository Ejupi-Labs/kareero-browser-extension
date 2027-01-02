import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createController, mountPopup } from '../src/popup.mjs';
import { FIXTURE_URL } from '../src/listing.mjs';
import { hasFirefoxTransfer, mountFirefoxConsent } from '../src/firefox-transfer-permission.mjs';
import { captureIsCurrent, createDeliveryBroker } from '../src/listing-delivery-background.mjs';
import { canonicalListing, listingDigest } from '../src/listing-delivery-protocol.mjs';

const timestamp = '2026-11-30T12:00:00.000Z';
const observation = {schemaVersion: 1, source: {kind: 'odoo-recruitment', origin: 'http://127.0.0.1:18669', listingId: '1', originalUrl: FIXTURE_URL}, title: 'Kareero Fixture — Synthetic Research Associate', employer: null, excerpt: 'Synthetic vacancy for the local Kareero recruitment fixture.', observedAt: timestamp};
const tab = {id: 5, windowId: 7, active: true, url: FIXTURE_URL};
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return {promise, resolve}; };
const event = () => { const handlers = new Set(); return {addListener: fn => handlers.add(fn), removeListener: fn => handlers.delete(fn), emit: (...args) => { for (const fn of handlers) fn(...args); }, size: () => handlers.size}; };
function setup({query, execute, timeoutMs = 100, delivery = null, makeOperationId = () => operationId} = {}) {
  const calls = [], states = [], events = {activated: event(), removed: event(), updated: event(), focus: event()};
  const api = {tabs: {onActivated: events.activated, onRemoved: events.removed, onUpdated: events.updated, query: async options => { calls.push(['query', options]); return query ? query(calls) : [tab]; }}, windows: {onFocusChanged: events.focus}, scripting: {executeScript: async request => { calls.push(['script', request]); if (execute) return execute(request, calls); return [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation} : true}]; }}};
  const controller = createController({api, view: {render: state => states.push(state)}, delivery, timeoutMs, now: () => new Date(timestamp), makeOperationId});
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

const operationId = '123e4567-e89b-42d3-a456-426614174004';
const previousOperation = '123e4567-e89b-42d3-a456-426614174005';
const deliveryState = (outcome, changes = {}) => ({outcome, operationToken: outcome === 'EMPTY' ? null : operationId, currentSlot: null, received: false, priorReceived: false, canSend: false, canCheck: false, canRetry: false, retryToken: null, ...changes});
const checkedAt = '2026-11-30T12:01:00.000Z';
const retryToken = '123e4567-e89b-42d3-a456-426614174003';
function deliveryFixture(overrides = {}) {
  const calls = [];
  const client = {
    load: async () => { calls.push(['load']); return deliveryState('EMPTY', {canSend: true}); },
    send: async (capture, token) => { calls.push(['send', capture, token]); return deliveryState('UNCONFIRMED', {canCheck: true, operationToken: token}); },
    check: async token => { calls.push(['check', token]); return deliveryState('UNCONFIRMED', {canCheck: true, operationToken: token, currentSlot: {state: 'UNKNOWN', checkedAt: null}}); },
    retry: async (capture, token) => { calls.push(['retry', capture, token]); return deliveryState('UNCONFIRMED', {canCheck: true}); },
    ...overrides,
  };
  return {client, calls};
}

test('delivery loads only recovery metadata and sends the private successful Read capture once', async () => {
  const d = deliveryFixture(), f = setup({delivery: d.client}); await flush();
  assert.deepEqual(d.calls, [['load']]); assert.equal(f.calls.length, 0); assert.equal(f.states.at(-1).delivery.send, false);
  await f.controller.send(); assert.equal(d.calls.length, 1);
  await f.controller.read(); assert.equal(f.states.at(-1).delivery.send, true);
  await f.controller.send();
  assert.equal(d.calls.filter(([name]) => name === 'send').length, 1);
  assert.deepEqual(d.calls.find(([name]) => name === 'send')[1], {observation, binding: {tabId: 5, windowId: 7, documentId: 'document-a'}});
  assert.equal(d.calls.find(([name]) => name === 'send')[2], operationId);
  assert.equal(JSON.stringify(f.states).includes('document-a'), false);
  assert.equal(JSON.stringify(f.states).includes(operationId), false);
  assert.equal(f.states.at(-1).delivery.message, 'Couldn’t confirm this send. Check Kareero before trying again.');
  await f.controller.send(); assert.equal(d.calls.filter(([name]) => name === 'send').length, 1); f.controller.dispose();
});

test('receipt and fresh current-slot checks are reported separately', async () => {
  const d = deliveryFixture({
    send: async () => deliveryState('COMMITTED', {received: true, canCheck: true}),
    check: async () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, currentSlot: {state: 'MATCHING_CURRENT', checkedAt}}),
  });
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.send();
  assert.equal(f.states.at(-1).delivery.message, 'This send reached Kareero on this device.');
  assert.doesNotMatch(f.states.at(-1).delivery.message, /waiting/);
  await f.controller.check(); assert.match(f.states.at(-1).delivery.message, /waiting at the last check/);
  d.client.check = async () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}});
  await f.controller.check(); assert.match(f.states.at(-1).delivery.message, /No listing was waiting at the last check/);
  d.client.check = async () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, currentSlot: {state: 'OTHER', checkedAt}});
  await f.controller.check(); assert.match(f.states.at(-1).delivery.message, /A listing was waiting at the last check/); assert.doesNotMatch(f.states.at(-1).delivery.message, /Another listing/);
  d.client.check = async () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, currentSlot: {state: 'UNKNOWN', checkedAt: null}});
  await f.controller.check(); assert.match(f.states.at(-1).delivery.message, /can’t confirm whether a listing is waiting/); f.controller.dispose();
});

test('restoring a receipt does not reuse an old occupancy observation or old preview', async () => {
  const d = deliveryFixture({load: async () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'MATCHING_CURRENT', checkedAt}})});
  const f = setup({delivery: d.client}); await flush();
  assert.match(f.states.at(-1).delivery.message, /reached Kareero/); assert.doesNotMatch(f.states.at(-1).delivery.message, /waiting/);
  assert.equal(f.states.at(-1).delivery.retry, false); assert.equal(f.states.at(-1).delivery.send, false);
  await f.controller.retry(); assert.equal(d.calls.length, 0); f.controller.dispose();
});

test('retry requires the original current capture and a fresh verified empty check', async () => {
  const d = deliveryFixture({check: async () => { d.calls.push(['check']); return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {canCheck: true, canRetry: true, retryToken, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}}); }});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.send();
  await f.controller.retry(); assert.equal(d.calls.some(([name]) => name === 'retry'), false);
  await f.controller.check(); assert.equal(f.states.at(-1).delivery.retry, true); assert.equal(f.states.at(-1).delivery.send, false);
  await f.controller.retry(); const retry = d.calls.find(([name]) => name === 'retry');
  assert.equal(retry[1].observation.observedAt, timestamp); assert.equal(retry[1].binding.documentId, 'document-a'); assert.equal(retry[2], retryToken);
  assert.equal(JSON.stringify(f.states).includes(retryToken), false);
  f.controller.dispose();
});

test('a later Read cannot reuse an earlier retry grant even with equal fixture values', async () => {
  const d = deliveryFixture({check: async () => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {canCheck: true, canRetry: true, retryToken, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}})});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.send(); await f.controller.check();
  assert.equal(f.states.at(-1).delivery.retry, true); await f.controller.read(); assert.equal(f.states.at(-1).delivery.retry, false);
  await f.controller.retry(); assert.equal(d.calls.some(([name]) => name === 'retry'), false); f.controller.dispose();
});

test('late send belongs to the previous preview and late status cannot update a newer one', async () => {
  const pendingSend = deferred(), pendingCheck = deferred();
  const d = deliveryFixture({send: () => pendingSend.promise, check: () => pendingCheck.promise});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); const sending = f.controller.send();
  f.events.updated.emit(5, {status: 'loading'}); await f.controller.read();
  pendingSend.resolve(deliveryState('COMMITTED', {received: true, canCheck: true})); await sending;
  assert.equal(f.states.at(-1).state, 'preview'); assert.match(f.states.at(-1).delivery.message, /^Previous send: /);
  const checking = f.controller.check(); f.events.updated.emit(5, {status: 'loading'}); await f.controller.read();
  pendingCheck.resolve(deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, currentSlot: {state: 'MATCHING_CURRENT', checkedAt}})); await checking;
  assert.doesNotMatch(f.states.at(-1).delivery.message, /waiting at the last check/); assert.equal(f.states.at(-1).state, 'preview'); f.controller.dispose();
});

test('a later superseded Check clears the older retry grant immediately', async () => {
  const pending = deferred(); let count = 0;
  const d = deliveryFixture({check: () => ++count === 1
    ? Promise.resolve(deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {canCheck: true, canRetry: true, retryToken, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}}))
    : pending.promise});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.send(); await f.controller.check();
  assert.equal(f.states.at(-1).delivery.retry, true); const checking = f.controller.check(); assert.equal(f.states.at(-1).delivery.retry, false);
  assert.doesNotMatch(f.states.at(-1).delivery.message, /no listing was waiting/i);
  f.events.updated.emit(5, {status: 'loading'}); await f.controller.read();
  pending.resolve(deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {canCheck: true, canRetry: true, retryToken, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}}));
  await checking; assert.equal(f.states.at(-1).delivery.retry, false); assert.doesNotMatch(f.states.at(-1).delivery.message, /no listing was waiting/i); await f.controller.retry();
  assert.equal(d.calls.some(([name]) => name === 'retry'), false); f.controller.dispose();
});

test('a refused new preview cannot relabel a previous durable receipt as its own', async () => {
  const d = deliveryFixture({
    load: async () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true}),
    check: async () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}}),
    send: async () => deliveryState('STALE_PREVIEW', {operationToken: previousOperation, received: true, canCheck: true, canSend: true}),
  });
  const f = setup({delivery: d.client}); await flush(); await f.controller.check(); await f.controller.read(); await f.controller.send();
  assert.equal(f.states.at(-1).state, 'stale'); assert.match(f.states.at(-1).delivery.message, /^Previous send: This send reached Kareero/);
  assert.doesNotMatch(f.states.at(-1).message, /page changed/); assert.equal(f.states.at(-1).observation, null); f.controller.dispose();
});

test('a late stale reply for an earlier capture leaves a new preview eligible for Send', async () => {
  const pending = deferred(); const d = deliveryFixture({send: () => pending.promise});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); const sending = f.controller.send();
  f.events.updated.emit(5, {status: 'loading'}); await f.controller.read();
  pending.resolve(deliveryState('STALE_PREVIEW', {operationToken: null, canSend: true})); await sending;
  assert.equal(f.states.at(-1).state, 'preview'); assert.equal(f.states.at(-1).delivery.send, true);
  assert.match(f.states.at(-1).delivery.message, /^Previous send:/); assert.ok(f.states.at(-1).observation); f.controller.dispose();
});

test('an uncertain new send preserves an earlier proven receipt without attributing it to the new send', async () => {
  const checked = [];
  const d = deliveryFixture({
    load: async () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true}),
    check: async token => { checked.push(token); return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}}); },
    send: async () => { throw new Error('transport unavailable'); },
  });
  const f = setup({delivery: d.client}); await flush(); await f.controller.check(); await f.controller.read(); await f.controller.send();
  assert.match(f.states.at(-1).delivery.message, /^An earlier send reached Kareero on this device\./);
  assert.match(f.states.at(-1).delivery.message, /Couldn’t confirm this send/); assert.doesNotMatch(f.states.at(-1).delivery.message, /waiting/);
  assert.equal(f.states.at(-1).delivery.send, false); assert.equal(f.states.at(-1).delivery.retry, false); assert.equal(f.states.at(-1).delivery.check, true);
  await f.controller.check(); assert.deepEqual(checked, [previousOperation, operationId]);
  assert.match(f.states.at(-1).delivery.message, /earlier send reached/); assert.match(f.states.at(-1).delivery.message, /Couldn’t confirm this send/); f.controller.dispose();
});

test('a retry grant must be an opaque matching token and is never exposed to the view', async () => {
  const d = deliveryFixture({check: async () => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {canCheck: true, canRetry: true, currentSlot: {state: 'EMPTY', checkedAt}})});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.send(); await f.controller.check();
  assert.equal(f.states.at(-1).delivery.retry, false); await f.controller.retry(); assert.equal(d.calls.some(([name]) => name === 'retry'), false); f.controller.dispose();
});

test('one in-flight Send cannot be duplicated and a disposed popup cannot accept its late reply', async () => {
  const pending = deferred(); let sends = 0;
  const d = deliveryFixture({send: () => { sends++; return pending.promise; }});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); const first = f.controller.send();
  await f.controller.send(); assert.equal(sends, 1); const before = f.states.length; f.controller.dispose();
  pending.resolve(deliveryState('COMMITTED', {received: true, canCheck: true})); await first;
  assert.equal(f.states.length, before); assert.equal(sends, 1);
});

test('a timed-out Send stays unconfirmed and Check uses its pinned operation rather than dispatching again', async () => {
  const pending = deferred(), checks = []; let sends = 0;
  const d = deliveryFixture({send: () => { sends++; return pending.promise; }, check: async token => { checks.push(token); return deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true, currentSlot: {state: 'UNKNOWN', checkedAt: null}}); }});
  const f = setup({delivery: d.client, timeoutMs: 10}); await flush(); await f.controller.read(); await f.controller.send();
  assert.equal(sends, 1); assert.equal(f.states.at(-1).delivery.check, true); assert.equal(f.states.at(-1).delivery.send, false);
  await f.controller.check(); assert.deepEqual(checks, [operationId]);
  pending.resolve(deliveryState('COMMITTED', {operationToken: operationId, received: true, canCheck: true})); await flush();
  assert.doesNotMatch(f.states.at(-1).delivery.message, /reached Kareero/); assert.equal(sends, 1); f.controller.dispose();
});

test('a timed-out Check never publishes its late slot or retry grant', async () => {
  const pending = deferred();
  const d = deliveryFixture({check: () => pending.promise});
  const f = setup({delivery: d.client, timeoutMs: 10}); await flush(); await f.controller.read(); await f.controller.send(); await f.controller.check();
  assert.equal(f.states.at(-1).delivery.retry, false);
  pending.resolve(deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: operationId, canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}})); await flush();
  assert.equal(f.states.at(-1).delivery.retry, false); assert.doesNotMatch(f.states.at(-1).delivery.message, /no listing was waiting/i); f.controller.dispose();
});

test('a timed-out Check preserves a proven receipt while its current slot remains unknown', async () => {
  const pending = deferred();
  const d = deliveryFixture({
    load: async () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true}),
    check: () => pending.promise,
  });
  const f = setup({delivery: d.client, timeoutMs: 10}); await flush(); await f.controller.check();
  assert.match(f.states.at(-1).delivery.message, /reached Kareero/); assert.match(f.states.at(-1).delivery.message, /can’t confirm whether a listing is waiting/);
  pending.resolve(deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true, currentSlot: {state: 'MATCHING_CURRENT', checkedAt}}));
  await flush(); assert.doesNotMatch(f.states.at(-1).delivery.message, /waiting at the last check/); f.controller.dispose();
});

test('a stalled local recovery load cannot enable Send or read the listing', async () => {
  const pending = deferred(); const d = deliveryFixture({load: () => pending.promise});
  const f = setup({delivery: d.client, timeoutMs: 10}); await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(f.calls.length, 0); assert.match(f.states.at(-1).delivery.message, /delivery is unavailable/i); assert.equal(f.states.at(-1).delivery.send, false);
  const count = f.states.length; pending.resolve(deliveryState('EMPTY', {canSend: true})); await flush(); assert.equal(f.states.length, count); f.controller.dispose();
});

test('only a positively refused initial Send permits a new Read and separate new operation', async () => {
  for (const canSend of [true, false]) {
    const sent = [], checked = []; let sequence = 0;
    const d = deliveryFixture({
      send: async (_capture, token) => { sent.push(token); return deliveryState('BUSY_REFUSED', {operationToken: token, canCheck: true, canSend}); },
      check: async token => { checked.push(token); return deliveryState('BUSY_REFUSED', {operationToken: token, canCheck: true, canSend, currentSlot: {state: 'UNKNOWN', checkedAt: null}}); },
    });
    const f = setup({delivery: d.client, makeOperationId: () => [operationId, previousOperation][sequence++]});
    await flush(); await f.controller.read(); await f.controller.send();
    assert.equal(f.states.at(-1).delivery.send, false); assert.equal(f.states.at(-1).delivery.check, true);
    await f.controller.check(); assert.deepEqual(checked, [operationId]);
    await f.controller.read(); assert.equal(f.states.at(-1).delivery.send, canSend);
    if (canSend) { assert.doesNotMatch(f.states.at(-1).delivery.message, /Read the listing again/); await f.controller.send(); assert.deepEqual(sent, [operationId, previousOperation]); }
    else { assert.match(f.states.at(-1).delivery.message, /Check review status/); await f.controller.send(); assert.deepEqual(sent, [operationId]); }
    f.controller.dispose();
  }
});

test('a correlated previous-check refusal restores the earlier operation without consuming the current preview', async () => {
  const afterRestart = '123e4567-e89b-42d3-a456-426614174006';
  const checks = [], sends = []; let nextId = 0;
  const d = deliveryFixture({
    load: async () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true}),
    check: async token => { checks.push(token); return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: token, received: true, canCheck: true, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}}); },
    send: async (current, token) => {
      sends.push([current, token]);
      return sends.length === 1
        ? deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, received: true, canCheck: true})
        : deliveryState('COMMITTED', {operationToken: token, received: true, canCheck: true});
    },
  });
  const f = setup({delivery: d.client, makeOperationId: () => [operationId, afterRestart][nextId++]});
  await flush(); await f.controller.check(); await f.controller.read(); const preview = f.states.at(-1).observation;
  await f.controller.send();
  assert.equal(f.states.at(-1).observation, preview); assert.equal(f.states.at(-1).delivery.send, true); assert.equal(f.states.at(-1).delivery.sendDisabled, true);
  assert.match(f.states.at(-1).delivery.message, /Check the previous send/); assert.deepEqual(checks, [previousOperation]); assert.equal(sends.length, 1);
  assert.equal(JSON.stringify(f.states).includes(previousOperation), false); assert.equal(JSON.stringify(f.states).includes(operationId), false);
  await f.controller.send(); assert.equal(sends.length, 1);
  await f.controller.check(); assert.deepEqual(checks, [previousOperation, previousOperation]);
  assert.equal(f.states.at(-1).delivery.send, true); assert.equal(f.states.at(-1).delivery.sendDisabled, false);
  await f.controller.send(); assert.deepEqual(sends.map(([, token]) => token), [operationId, afterRestart]); assert.equal(sends[0][0], sends[1][0]);
  assert.match(f.states.at(-1).delivery.message, /^This send reached Kareero/); f.controller.dispose();
});

test('a late predecessor refusal fences an in-flight check and restores explicit checking of the prior send', async () => {
  const pendingSend = deferred(), pendingCheck = deferred(), checks = [];
  const d = deliveryFixture({
    load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
    send: () => pendingSend.promise,
    check: token => { checks.push(token); return checks.length === 1 ? pendingCheck.promise : Promise.resolve(deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true})); },
  });
  const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read();
  const preview = f.states.at(-1).observation; await f.controller.send();
  const checking = f.controller.check(); await flush();
  pendingSend.resolve(deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, canCheck: true})); await flush();
  assert.equal(f.states.at(-1).observation, preview); assert.equal(f.states.at(-1).delivery.sendDisabled, true);
  assert.match(f.states.at(-1).delivery.message, /Check the previous send/);
  pendingCheck.resolve(deliveryState('COMMITTED', {operationToken: operationId, received: true, canCheck: true})); await checking;
  assert.match(f.states.at(-1).delivery.message, /Check the previous send/); assert.doesNotMatch(f.states.at(-1).delivery.message, /reached Kareero/);
  await f.controller.check(); assert.deepEqual(checks, [operationId, previousOperation]); f.controller.dispose();
});

test('a predecessor rebind retains an observed receipt even when the cached response omits it', async () => {
  for (const route of ['send', 'late', 'check']) {
    const pending = deferred(), checking = deferred(), checks = [], sends = [];
    const marker = () => deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, canCheck: true});
    const d = deliveryFixture({
      load: async () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true, canSend: true}),
      send: (_capture, token) => { sends.push(token); return route === 'send' ? Promise.resolve(marker()) : pending.promise; },
      check: token => { checks.push(token); if (token === previousOperation) return Promise.resolve(deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true})); return route === 'late' ? checking.promise : Promise.resolve(marker()); },
    });
    const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); const preview = f.states.at(-1).observation;
    await f.controller.send();
    if (route === 'late') {
      const task = f.controller.check(); await flush(); pending.resolve(marker()); await flush();
      checking.resolve(deliveryState('UNCONFIRMED', {operationToken: operationId, canCheck: true})); await task;
    } else if (route === 'check') await f.controller.check();
    assert.equal(f.states.at(-1).observation, preview);
    assert.match(f.states.at(-1).delivery.message, /An earlier send reached Kareero/);
    assert.match(f.states.at(-1).delivery.message, /Check the previous send/);
    assert.equal(f.states.at(-1).delivery.sendDisabled, true); assert.equal(f.states.at(-1).delivery.retry, false);
    await f.controller.send(); assert.deepEqual(sends, [operationId]);
    await f.controller.check(); assert.equal(checks.at(-1), previousOperation);
    assert.match(f.states.at(-1).delivery.message, /An earlier send reached Kareero/);
    assert.equal(f.states.at(-1).delivery.send, false); f.controller.dispose();
  }
});

test('an explicit check can resolve the exact predecessor without losing the current preview', async () => {
  const pending = deferred(), checks = [];
  const d = deliveryFixture({
    load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
    send: () => pending.promise,
    check: async token => { checks.push(token); return checks.length === 1 ? deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, canCheck: true}) : deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true}); },
  });
  const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); await f.controller.send();
  const preview = f.states.at(-1).observation; await f.controller.check();
  assert.equal(f.states.at(-1).observation, preview); assert.match(f.states.at(-1).delivery.message, /Check the previous send/);
  await f.controller.check(); assert.deepEqual(checks, [operationId, previousOperation]); f.controller.dispose();
});

test('a later read survives a bound predecessor reply while Check is pending', async () => {
  for (const route of ['check-previous', 'check-stale', 'late-previous', 'late-stale']) {
    const pendingSend = deferred(), pendingCheck = deferred(), checks = [], sends = [];
    const d = deliveryFixture({
      load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
      send: (_capture, token) => { sends.push(token); return pendingSend.promise; },
      check: token => { checks.push(token); return token === operationId ? pendingCheck.promise : Promise.resolve(deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true})); },
    });
    const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); await f.controller.send();
    const check = f.controller.check(); await flush(); await f.controller.read(); const newerPreview = f.states.at(-1).observation;
    const result = route.endsWith('stale')
      ? deliveryState('STALE_PREVIEW', {operationToken: previousOperation, canCheck: true, canSend: true, currentSlot: {state: 'OTHER', checkedAt}})
      : deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, canCheck: true});
    if (route.startsWith('late-')) { pendingSend.resolve(result); await flush(); pendingCheck.resolve(deliveryState('UNCONFIRMED', {operationToken: operationId, canCheck: true})); }
    else pendingCheck.resolve(result);
    await check;
    assert.equal(f.states.at(-1).observation, newerPreview); assert.equal(f.states.at(-1).state, 'preview');
    assert.equal(f.states.at(-1).delivery.send && !f.states.at(-1).delivery.sendDisabled, false);
    assert.equal(f.states.at(-1).delivery.retry, false); assert.doesNotMatch(f.states.at(-1).delivery.message, /waiting at the last check/);
    await f.controller.send(); assert.deepEqual(sends, [operationId]);
    await f.controller.check(); assert.deepEqual(checks, [operationId, previousOperation]); f.controller.dispose();
  }
});

test('a later read still fences an unrelated pending status', async () => {
  const pending = deferred(), pendingSend = deferred();
  const d = deliveryFixture({
    load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
    send: () => pendingSend.promise, check: () => pending.promise,
  });
  const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); await f.controller.send();
  const check = f.controller.check(); await flush(); await f.controller.read(); const preview = f.states.at(-1).observation;
  pending.resolve(deliveryState('COMMITTED', {operationToken: operationId, received: true, canCheck: true})); await check;
  assert.equal(f.states.at(-1).observation, preview); assert.doesNotMatch(f.states.at(-1).delivery.message, /reached Kareero/);
  assert.equal(f.states.at(-1).delivery.send, false); f.controller.dispose();
});

test('a late bound stale result clears the original preview and fences Check', async () => {
  const pendingSend = deferred(), pendingCheck = deferred(), checks = [];
  const d = deliveryFixture({
    load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
    send: () => pendingSend.promise,
    check: token => { checks.push(token); return token === operationId ? pendingCheck.promise : Promise.resolve(deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true})); },
  });
  const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); await f.controller.send();
  const check = f.controller.check(); await flush();
  pendingSend.resolve(deliveryState('STALE_PREVIEW', {operationToken: previousOperation, canCheck: true, canSend: true})); await flush();
  assert.equal(f.states.at(-1).state, 'stale'); assert.equal(f.states.at(-1).observation, null);
  pendingCheck.resolve(deliveryState('COMMITTED', {operationToken: operationId, received: true, canCheck: true})); await check;
  assert.equal(f.states.at(-1).state, 'stale'); assert.doesNotMatch(f.states.at(-1).delivery.message, /reached Kareero/);
  await f.controller.check(); assert.deepEqual(checks, [operationId, previousOperation]); f.controller.dispose();
});

test('late and checked predecessor replies reject foreign identities and generic late results', async () => {
  for (const [outcome, foreign] of [['PREVIOUS_CHECK_REQUIRED', operationId], ['PREVIOUS_CHECK_REQUIRED', '123e4567-e89b-42d3-a456-426614174007'], ['STALE_PREVIEW', '123e4567-e89b-42d3-a456-426614174007'], ['COMMITTED', operationId]]) {
    const pending = deferred(), checking = deferred(), checks = [];
    const d = deliveryFixture({
      load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
      send: () => pending.promise,
      check: token => { checks.push(token); return checking.promise; },
    });
    const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); await f.controller.send();
    const task = f.controller.check(); await flush();
    pending.resolve(deliveryState(outcome, {operationToken: foreign, canCheck: true, received: outcome === 'COMMITTED'})); await flush();
    assert.doesNotMatch(f.states.at(-1).delivery.message, /Check the previous send|reached Kareero/);
    checking.resolve(deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: foreign, canCheck: true})); await task;
    assert.doesNotMatch(f.states.at(-1).delivery.message, /Check the previous send|reached Kareero/); assert.deepEqual(checks, [operationId]);
    f.controller.dispose();
  }
});

test('a predecessor stale result clears only its original preview, never a later read', async () => {
  for (const reread of [false, true]) {
    const pending = deferred();
    const d = deliveryFixture({
      load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
      send: () => pending.promise,
      check: async () => deliveryState('STALE_PREVIEW', {operationToken: previousOperation, canCheck: true, canSend: true}),
    });
    const f = setup({delivery: d.client, timeoutMs: 20}); await flush(); await f.controller.read(); await f.controller.send();
    if (reread) await f.controller.read();
    const preview = f.states.at(-1).observation; await f.controller.check();
    assert.equal(f.states.at(-1).observation, reread ? preview : null);
    assert.equal(f.states.at(-1).state, reread ? 'preview' : 'stale'); f.controller.dispose();
  }
});

test('previous-check refusal never attributes a missing, new or unrelated token to the old operation', async () => {
  for (const token of [null, operationId, '123e4567-e89b-42d3-a456-426614174007']) {
    const checks = [];
    const d = deliveryFixture({
      load: async () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
      send: async () => deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: token, priorReceived: true, canCheck: true}),
      check: async requested => { checks.push(requested); return deliveryState('UNCONFIRMED', {operationToken: requested, canCheck: true}); },
    });
    const f = setup({delivery: d.client}); await flush(); await f.controller.read(); const preview = f.states.at(-1).observation;
    await f.controller.send(); assert.equal(f.states.at(-1).observation, preview); assert.match(f.states.at(-1).delivery.message, /Couldn’t confirm/);
    assert.doesNotMatch(f.states.at(-1).delivery.message, /reached Kareero/); assert.equal(f.states.at(-1).delivery.send, false);
    await f.controller.check(); assert.deepEqual(checks, [operationId]); f.controller.dispose();
  }
});

test('a reopened unconfirmed operation retains separate earlier receipt and point-in-time slot facts', async () => {
  for (const slot of ['EMPTY', 'OTHER']) {
    const d = deliveryFixture({
      load: async () => deliveryState('UNCONFIRMED', {operationToken: operationId, priorReceived: true, canCheck: true}),
      check: async token => deliveryState('UNCONFIRMED', {operationToken: token, priorReceived: true, canCheck: true, canSend: true, canRetry: true, retryToken, currentSlot: {state: slot, checkedAt}}),
    });
    const f = setup({delivery: d.client}); await flush();
    assert.match(f.states.at(-1).delivery.message, /An earlier send reached Kareero/); assert.match(f.states.at(-1).delivery.message, /Couldn’t confirm this send/);
    await f.controller.check(); assert.match(f.states.at(-1).delivery.message, slot === 'EMPTY' ? /No listing was waiting at the last check/ : /A listing was waiting at the last check/);
    assert.equal(f.states.at(-1).delivery.retry, false); await f.controller.read(); assert.equal(f.states.at(-1).delivery.send, false); f.controller.dispose();
  }
});

test('checking a known undispatched operation preserves a newer reviewed preview', async () => {
  const checks = [], sends = [];
  const d = deliveryFixture({
    load: async () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true}),
    check: async token => { checks.push(token); return deliveryState('NOT_DISPATCHED', {operationToken: token, canCheck: true, canSend: true}); },
    send: async (...args) => { sends.push(args); return deliveryState('UNCONFIRMED', {operationToken: args[1], canCheck: true}); },
  });
  const f = setup({delivery: d.client}); await flush(); await f.controller.read();
  const preview = f.states.at(-1).observation;
  assert.equal(f.states.at(-1).delivery.send, false);
  await f.controller.check();
  assert.deepEqual(checks, [previousOperation]); assert.deepEqual(sends, []);
  assert.equal(f.states.at(-1).observation, preview); assert.equal(f.states.at(-1).delivery.send, true);
  assert.equal(f.states.at(-1).delivery.retry, false); assert.match(f.states.at(-1).delivery.message, /didn’t reach Kareero/);
  f.controller.dispose();
});

test('inconsistent undispatched receipts do not permit a new send', async () => {
  for (const extra of [{received: true}, {currentSlot: {state: 'EMPTY', checkedAt}}, {canRetry: true}, {canSend: false}]) {
    const d = deliveryFixture({
      load: async () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true}),
      check: async token => deliveryState('NOT_DISPATCHED', {operationToken: token, canCheck: true, canSend: true, ...extra}),
    });
    const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.check();
    assert.equal(f.states.at(-1).delivery.send, false); assert.equal(f.states.at(-1).delivery.retry, false);
    f.controller.dispose();
  }
});

// These DOM tests exercise reply rendering. The delivery integration tests
// drive both ends of a port, including the browser's focus challenges.
function mockPopupTransport(t, runtime) {
  globalThis.window = Object.assign(new EventTarget(), {
    document: new EventTarget(), navigator: {serviceWorker: new EventTarget()},
  });
  t.after(() => { delete globalThis.window; });
  runtime.connect = () => {
    const onMessage = event();
    return {onMessage, onDisconnect: event(), disconnect() {},
      postMessage(message) { runtime.sendMessage(message, reply => onMessage.emit(reply)); },
    };
  };
}

async function mountDeliveryPopup(t, responses = {}, {firefoxPermission = null, firefoxPreview = false, readInitially = true, flow = !!firefoxPermission} = {}) {
  const {api, controller: unused, events} = setup({query: responses.query});
  unused.dispose();
  let title = observation.title, employer = observation.employer, excerpt = observation.excerpt, documentId = 'document-a';
  const reads = [];
  api.scripting.executeScript = async request => {
    if (!request.args) return [{frameId: 0, documentId, result: true}];
    reads.push(request.args[1]);
    const listing = {kind: 'preview', observation: {...observation, title, employer, excerpt, observedAt: request.args[1]}};
    return [{frameId: 0, documentId, result: responses.read ? await responses.read(listing) : listing}];
  };
  const loaded = deferred(), calls = [];
  api.runtime = {
    id: firefoxPreview ? 'listing-preview@kareero.org' : firefoxPermission ? 'listing-inbox@kareero.org' : 'chromium',
    getManifest: () => firefoxPreview ? {permissions: ['activeTab', 'scripting']}
      : {permissions: ['nativeMessaging'], background: {service_worker: 'listing-delivery-background.mjs'}},
    async sendMessage(message, reply) {
      calls.push(message.action);
      let result;
      if (message.action === 'load') {
        result = responses.load?.() ?? deliveryState('EMPTY', {canSend: true});
        loaded.resolve();
        // The Chromium reply callback receives the resolved delivery state.
        result = await result;
      } else {
        const defaults = message.action === 'send' ? {received: true, canCheck: true, operationToken: message.operationToken}
          : {received: true, canCheck: true, operationToken: message.operationToken, currentSlot: {state: 'MATCHING_CURRENT', checkedAt}};
        result = await (responses[message.action]?.(message) ?? deliveryState(
          message.action === 'send' ? 'COMMITTED' : 'RECORDED_FOR_THIS_SEND', defaults));
      }
      if (reply) reply(result);
      else return result;
    },
  };
  mockPopupTransport(t, api.runtime);
  if (firefoxPermission) api.permissions = firefoxPermission;
  responses.configureApi?.(api);
  const frames = new Map(), elements = new Map();
  const boxes = {send: [100, 145], check: [178, 222], 'delivery-status': [148, 169], read: [48, 93]};
  const view = Object.assign(new EventTarget(), {
    setTimeout, clearTimeout,
    visualViewport: Object.assign(new EventTarget(), {height: 0}),
    requestAnimationFrame(callback) { const frame = Symbol(); frames.set(frame, callback); return frame; },
    cancelAnimationFrame(frame) { frames.delete(frame); },
    getComputedStyle() { return {outlineStyle: 'solid', outlineWidth: '2px', outlineOffset: '3px'}; },
  });
  const scroll = {scrollTop: 0};
  const doc = Object.assign(new EventTarget(), {
    activeElement: null, documentElement: {
      clientHeight: 200,
      style: {setProperty(name, value) { this[name] = value; }, removeProperty(name) { delete this[name]; }},
    }, scrollingElement: scroll, focused: true,
    hasFocus() { return this.focused; }, getElementById: id => elements.get(id), defaultView: view,
  });
  const root = {children: [], classList: new Set()};
  function dispatch(type, properties) {
    const event = new Event(type, {cancelable: true});
    for (const [name, value] of Object.entries(properties)) Object.defineProperty(event, name, {value});
    doc.dispatchEvent(event);
    return event;
  }
  const makeNode = (tag, id = '') => ({
    tag, id, text: '', hidden: false, attributes: new Map(), listeners: new Map(), children: [],
    get textContent() { return this.text + this.children.map(node => node.textContent).join(''); },
    set textContent(value) { this.writes = (this.writes ?? 0) + 1; this.text = value; this.children = []; },
    append(...children) {
      for (const child of children) { this.children.push(child); child.parentElement = this; }
    },
    get isConnected() {
      let node = this;
      while (node.parentElement?.children.includes(node)) node = node.parentElement;
      return node === root;
    },
    get parentNode() { return this.parentElement ?? null; },
    get nextSibling() {
      const siblings = this.parentElement?.children;
      return siblings?.[siblings.indexOf(this) + 1] ?? null;
    },
    get nextElementSibling() {
      let sibling = this.nextSibling;
      while (sibling?.tag === '#text') sibling = sibling.nextSibling;
      return sibling;
    },
    insertBefore(node, sibling) {
      if (sibling !== null) assert.ok(this.children.includes(sibling));
      if (node.parentElement) node.remove();
      const index = sibling === null ? this.children.length : this.children.indexOf(sibling);
      this.children.splice(index, 0, node);
      node.parentElement = this;
      return node;
    },
    remove() {
      const siblings = this.parentElement?.children;
      if (!siblings) return;
      assert.ok(siblings.includes(this));
      siblings.splice(siblings.indexOf(this), 1);
      this.parentElement = null;
    },
    before(...siblings) {
      for (const sibling of siblings) {
        const oldParent = sibling.parentElement;
        if (oldParent) oldParent.children.splice(oldParent.children.indexOf(sibling), 1);
        const parent = this.parentElement;
        parent.children.splice(parent.children.indexOf(this), 0, sibling);
        sibling.parentElement = parent;
      }
    },
    setAttribute(key, value) {
      this.attributes.set(key, value);
      if (key === 'tabindex') this.tabIndex = Number(value);
    },
    removeAttribute(key) {
      this.attributes.delete(key);
      if (key === 'tabindex') delete this.tabIndex;
    },
    getAttribute(key) { return this.attributes.get(key) ?? null; },
    closest(selector) {
      assert.equal(selector, '[hidden]');
      for (let node = this; node; node = node.parentElement) if (node.hidden) return node;
      return null;
    },
    addEventListener(key, callback) { this.listeners.set(key, callback); },
    removeEventListener(key) { this.listeners.delete(key); },
    focus() {
      if (doc.activeElement === this) return;
      const previous = doc.activeElement;
      doc.activeElement = this;
      previous?.listeners?.get('blur')?.();
      dispatch('focusin', {target: this, isTrusted: true});
    },
    getBoundingClientRect() {
      const [top, bottom] = flow && this.parentElement ? flowBoxes().get(this) ?? [0, 0] : boxes[id] ?? [0, 0];
      return {top: top - scroll.scrollTop, bottom: bottom - scroll.scrollTop};
    },
  });
  function flowBoxes() {
    // Model an outer toolbar crop without changing the inner document height.
    // Long preview and expanded instructions consume normal-flow space.
    const positions = new Map();
    const height = node => {
      if (node.hidden) return 0;
      if (node.id === 'preview') return boxes.previewHeight ?? 600;
      if (node.tag === 'details') return node.open ? 210 : 44;
      if (node.tag === 'summary') return 44;
      if (node.tag === 'button') return 44;
      // The reviewed header places Read next to the mark. Use the reference
      // role, employer, source and two destination lines at the default scale.
      if (node.id === 'read-panel') return node.getAttribute('data-preview') === 'true' ? 44 : 154;
      if (node.id === 'identity') return 73;
      if (node.id === 'destination') return 55;
      if (node.id === 'local-delivery-disclosure' || node.id === 'local-delivery-status')
        return Math.ceil(node.textContent.length / 48) * 20.25;
      if (node.tag === 'p') return node.textContent ? Math.ceil(node.textContent.length / 42) * 23 : 0;
      return node.children.reduce((sum, child) => sum + height(child), 0);
    };
    function measure(node, start) {
      const extent = height(node);
      positions.set(node, [start, start + extent]);
      if (!extent || ['preview', 'read-panel'].includes(node.id)) return;
      for (const child of node.children) { measure(child, start); start += height(child); }
    }
    let top = 14;
    for (const block of root.children) { measure(block, top); top += height(block) + 10; }
    return positions;
  }
  doc.createElement = tag => makeNode(tag);
  doc.createTextNode = text => Object.assign(makeNode('#text'), {text});
  for (const id of ['read', 'status', 'preview', 'title', 'employer', 'source', 'url', 'time', 'excerpt', 'delivery', 'delivery-status', 'send', 'check', 'retry']) {
    const tag = ['read', 'send', 'check', 'retry'].includes(id) ? 'button' : id === 'delivery-status' ? 'div' : id === 'status' ? 'p' : 'section';
    elements.set(id, makeNode(tag, id));
  }
  const readPanel = makeNode('section', 'read-panel');
  elements.set('read-panel', readPanel);
  const delivery = elements.get('delivery');
  const markup = readFileSync(new URL('../src/popup.html', import.meta.url), 'utf8');
  for (const [, tag, id] of markup.matchAll(/<([a-z0-9]+)\b[^>]*\bid="([\w-]+)"[^>]*>/g)) {
    if (!elements.has(id)) elements.set(id, makeNode(tag, id));
    if (id === 'url') elements.get(id).tag = tag;
  }
  for (const [markupTag, id] of markup.matchAll(/<(?:button|dd|div|h2|p)\b[^>]*\bid="(review-job-details|back-to-decision|details-heading|destination|job-identity|job-id|url)"[^>]*>/g)) {
    const node = elements.get(id);
    node.hidden = /\bhidden(?=\s|>)/.test(markupTag);
    for (const [, key, value] of markupTag.matchAll(/([\w-]+)="([^"]*)"/g)) node.setAttribute(key, value);
  }
  for (const id of ['read-scope', 'destination']) {
    elements.get(id).textContent = markup.match(new RegExp(`<p[^>]*id="${id}"[^>]*>(.*?)</p>`))[1]
      .split(/<[^<>]*>/).join('');
    assert.doesNotMatch(elements.get(id).textContent, /[<>]/);
  }
  for (const [, id] of markup.matchAll(/\bid="(read-scope|changed-page-warning|read|status)"/g)) {
    const node = elements.get(id);
    if (id === 'changed-page-warning') node.hidden = true;
    readPanel.append(node);
  }
  const identity = elements.get('identity');
  if (identity) identity.append(...['role', 'company', 'origin', 'read-time'].map(key => elements.get(key)));
  for (const [, tag, id] of markup.matchAll(/(<(?:div|button|p|span)\b[^>]*\bid="(read|status|delivery-status|delivery-announcement|delivery-message|send|check|retry)"[^>]*>)/g)) {
    for (const [, attribute, value] of tag.matchAll(/([\w-]+)="([^"]*)"/g)) elements.get(id).setAttribute(attribute, value);
  }
  elements.get('previous-send').textContent = 'Previous send';
  const announcement = elements.get('delivery-announcement');
  if (announcement) announcement.append(elements.get('delivery-message'));
  elements.get('delivery-status').append(...['previous-send', announcement?.id ?? 'delivery-message', 'desktop-step']
    .map(id => elements.get(id)).filter(Boolean));
  const readAgain = markup.match(/<button\b[^>]*\bid="read-again"[^>]*>([^<]+)<\/button>/);
  if (readAgain) {
    const recovery = makeNode('button', 'read-again');
    recovery.textContent = readAgain[1];
    recovery.hidden = /\bhidden>/.test(readAgain[0]);
    elements.set(recovery.id, recovery);
  }
  const actions = makeNode('div');
  for (const [, id] of markup.matchAll(/\bid="(delivery-status|send|review-job-details|check|retry|read-again)"/g)) {
    if (id === 'check') delivery.append(actions);
    (['check', 'retry', 'read-again'].includes(id) ? actions : delivery).append(elements.get(id));
  }
  elements.get('full-title').append(elements.get('title'));
  if (elements.has('job-identity')) elements.get('job-identity').append(elements.get('job-id'));
  elements.get('preview').append(...['details-heading', 'full-title', 'source', 'job-identity', 'url', 'time', 'back-to-decision', 'excerpt']
    .map(id => elements.get(id)).filter(Boolean));
  const blocks = [readPanel, identity, elements.get('destination'), elements.get('preview'), delivery].filter(Boolean);
  for (const child of blocks.sort((a, b) => markup.indexOf('id="' + a.id + '"') - markup.indexOf('id="' + b.id + '"'))) {
    root.children.push(child);
    child.parentElement = root;
  }
  const controller = mountPopup(doc, api, firefoxPermission ? mountFirefoxConsent : null);
  t.after(() => controller.dispose());
  if (!firefoxPreview) await loaded.promise;
  await flush();
  if (readInitially) await controller.read();
  const press = id => elements.get(id).listeners.get('click')({isTrusted: true});
  const descendants = node => node.children.flatMap(child => [child, ...descendants(child)]);
  doc.querySelectorAll = selector => {
    assert.equal(selector, 'button, summary');
    return descendants(root).filter(node => ['button', 'summary'].includes(node.tag));
  };
  const sequential = direction => {
    const order = descendants(root);
    const current = order.indexOf(doc.activeElement);
    const candidates = direction === 'backward' ? order.slice(0, current).reverse() : order.slice(current + 1);
    return candidates.find(node => ['button', 'summary'].includes(node.tag) && !node.disabled && node.tabIndex !== -1 && !node.closest('[hidden]'));
  };
  const tabKey = (direction = 'forward', properties = {}) => dispatch('keydown', {
    key: 'Tab', shiftKey: direction === 'backward', target: doc.activeElement, isTrusted: true, ...properties,
  });
  return {
    doc, view, boxes, scroll, calls, reads, events, controller, press, elements, root,
    nextTabTarget: sequential,
    dispatch,
    travelTo(target, {related = true, trusted = true, nativeScroll} = {}) {
      const previous = doc.activeElement;
      dispatch('focusout', {target: previous, relatedTarget: related ? target : null, isTrusted: trusted});
      if (nativeScroll !== undefined) scroll.scrollTop = nativeScroll;
      doc.activeElement = target;
      previous?.listeners?.get('blur')?.();
      dispatch('focusin', {target, relatedTarget: related ? previous : null, isTrusted: trusted});
    },
    setTitle(value) { title = value; },
    setDocument(value) { documentId = value; },
    setListing(value) { ({title, employer, excerpt} = value); },
    tabKey,
    tab(direction = 'forward', properties) {
      const event = tabKey(direction, properties);
      if (!event.defaultPrevented) sequential(direction)?.focus();
      dispatch('keyup', {key: 'Tab', isTrusted: true});
    },
    reveal() { for (const [frame, callback] of [...frames]) if (frames.delete(frame)) callback(); },
  };
}

const firefoxGrants = {permissions: ['nativeMessaging'], data_collection: ['browsingActivity', 'websiteContent']};

function firefoxActionDescription(root, action) {
  const descendants = node => node.children.flatMap(child => [child, ...descendants(child)]);
  const nodes = descendants(root);
  // The installed toolbar omitted live status paragraphs from these descriptions.
  return (action.getAttribute('aria-describedby') ?? '').split(/\s+/).filter(Boolean).map(id => nodes.find(node => node.id === id))
    .filter(node => node && node.getAttribute('role') !== 'status' && node.getAttribute('aria-live') !== 'polite')
    .map(node => node.textContent).join(' ');
}

test('Firefox refusal describes local reading without assuming a preview exists', async t => {
  for (const stage of ['before Read', 'failed Read', 'verified preview']) {
    for (const decision of ['deny', 'dismiss']) await t.test(stage + ' · ' + decision, async subtest => {
      let requests = 0;
      const popup = await mountDeliveryPopup(subtest, {
        read: listing => stage === 'failed Read' ? {kind: 'unverifiable'} : listing,
      }, {readInitially: stage !== 'before Read', firefoxPermission: {
        async getAll() { return {permissions: [], data_collection: []}; },
        async request() {
          requests++;
          if (decision === 'dismiss') throw new Error('dialog closed');
          return false;
        },
      }});
      const {elements, root} = popup;
      const [allow, feedback] = root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
      const snapshot = () => ['title', 'employer', 'source', 'url', 'time', 'excerpt', 'status']
        .map(key => elements.get(key).textContent);
      const before = snapshot();
      const empty = stage !== 'verified preview';
      assert.equal(elements.get('preview').hidden, empty);
      if (!empty) assert.equal(elements.get('title').textContent, observation.title);
      allow.focus();
      allow.listeners.get('click')({isTrusted: true});
      await flush();
      assert.equal(feedback.textContent, 'Local delivery is off. You can still read listings. Choose Allow local delivery to try again.');
      assert.equal(popup.doc.activeElement.id, 'allow-local-delivery');
      assert.equal(allow.hidden, false);
      assert.equal(allow.disabled, false);
      assert.equal(Boolean(elements.get('read').disabled), false);
      assert.equal(elements.get('read').getAttribute('aria-disabled'), 'false');
      assert.equal(Boolean(elements.get('send').closest('[hidden]')), true);
      assert.equal(elements.get('preview').hidden, empty);
      assert.deepEqual(snapshot(), before);
      popup.tab();
      popup.tab('backward');
      assert.equal(popup.doc.activeElement.id, 'allow-local-delivery');
      assert.ok(firefoxActionDescription(root, allow).startsWith(feedback.textContent + ' Send shares'));
      assert.equal(requests, 1);
      assert.equal(popup.reads.length, stage === 'before Read' ? 0 : 1);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('returning to Firefox Allow, Read or Send describes the current permission answer first', async t => {
  for (const [decision, readInitially, action] of [
    ['denied', true, 'allow-local-delivery'],
    ['granted', false, 'read'],
    ['granted', true, 'send'],
  ]) await t.test(action, async subtest => {
    const request = deferred();
    const off = {permissions: [], data_collection: []};
    let effective = off, requests = 0;
    const popup = await mountDeliveryPopup(subtest, {}, {readInitially, firefoxPermission: {
      async getAll() { return effective; },
      request() { requests++; return request.promise; },
    }});
    const permission = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission');
    const [allow, feedback] = permission.children;
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    allow.focus();
    allow.listeners.get('click')({isTrusted: true});
    popup.doc.focused = false;
    popup.view.dispatchEvent(new Event('blur'));
    if (decision === 'granted') effective = firefoxGrants;
    request.resolve(decision === 'granted');
    await flush();
    assert.equal(popup.doc.activeElement, allow, 'the popup must not call focus on return from the page');
    popup.doc.focused = true;
    pair.focus();
    popup.tab('backward');
    const target = popup.doc.activeElement;
    assert.equal(target.id, action);
    const context = {
      'allow-local-delivery': popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[1].textContent,
      read: popup.elements.get('read-scope').textContent,
      send: ['role', 'company', 'origin', 'read-time', 'destination'].map(id => popup.elements.get(id).textContent).join(' '),
    };
    assert.equal(firefoxActionDescription(popup.root, target), feedback.textContent + ' ' + context[action]);
    assert.equal(popup.elements.get('preview').hidden, !readInitially);
    assert.equal(popup.reads.length, +readInitially);
    assert.equal(requests, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('a focused Firefox permission handoff carries one answer without a live update', async t => {
  const off = {permissions: [], data_collection: []};
  let effective = off;
  const popup = await mountDeliveryPopup(t, {}, {readInitially: false, firefoxPermission: {
    async getAll() { return effective; },
    async request() { effective = firefoxGrants; return true; },
  }});
  const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  const read = popup.elements.get('read'), focus = read.focus;
  let arrivingDescription;
  read.focus = () => { arrivingDescription = firefoxActionDescription(popup.root, read); focus.call(read); };
  allow.focus();
  allow.listeners.get('click')({isTrusted: true});
  await flush();
  assert.equal(popup.doc.activeElement, read);
  assert.equal(arrivingDescription, feedback.textContent + ' ' + popup.elements.get('read-scope').textContent);
  assert.notEqual(feedback.getAttribute('aria-live'), 'polite');
  assert.deepEqual(popup.calls, ['load']);
  assert.deepEqual(popup.reads, []);
});

test('Firefox Read carries the permission grant when the retained listing cannot be sent', async t => {
  for (const returnPath of ['owned handoff', 'keyboard reentry']) {
    for (const recovery of ['loading', 'unresolved send', 'earlier receipt']) await t.test(
      `${returnPath} with ${recovery}`, async subtest => {
        const loading = deferred(), decision = deferred();
        const empty = deliveryState('EMPTY', {canSend: true});
        subtest.after(() => { loading.resolve(empty); decision.resolve(false); });
        const prior = recovery === 'unresolved send'
          ? deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true, priorReceived: true})
          : deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, canCheck: true, received: true});
        let grants = {permissions: [], data_collection: []}, requests = 0;
        const popup = await mountDeliveryPopup(subtest, {
          load: () => recovery === 'loading' ? loading.promise : prior,
        }, {readInitially: false, firefoxPermission: {
          async getAll() { return grants; },
          request() { requests++; return decision.promise; },
        }});
        const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
        const [read, send, check, status, preview] = ['read', 'send', 'check', 'status', 'preview'].map(id => popup.elements.get(id));
        const description = control => firefoxActionDescription(popup.root, control);
        read.focus();
        await popup.press('read');
        const readResult = status.textContent;
        assert.equal(description(read), readResult);
        popup.tab();
        assert.equal(popup.doc.activeElement, allow);
        const focusRead = read.focus;
        let arrival, arrivals = 0;
        read.focus = () => { arrivals++; arrival = description(read); focusRead.call(read); };
        allow.listeners.get('click')({isTrusted: true});
        if (returnPath === 'keyboard reentry') {
          popup.doc.focused = false;
          popup.view.dispatchEvent(new Event('blur'));
        }
        grants = firefoxGrants;
        decision.resolve(true);
        await flush();
        assert.equal(feedback.textContent, 'Local delivery is allowed.');
        assert.equal(feedback.getAttribute('aria-live'), null);
        assert.equal(send.hidden, true);
        assert.equal(preview.hidden, false);
        if (returnPath === 'keyboard reentry') {
          assert.equal(popup.doc.activeElement, allow, 'an inactive popup must not move focus');
          assert.equal(arrivals, 0);
          popup.doc.focused = true;
          const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
          pair.focus();
          popup.tab('backward');
          if (recovery !== 'loading') {
            assert.equal(popup.doc.activeElement, check);
            popup.tab('backward');
          }
        }
        assert.equal(popup.doc.activeElement, read);
        assert.equal(arrival, feedback.textContent + ' ' + readResult);
        assert.equal(arrivals, 1);
        if (recovery === 'loading') {
          loading.resolve(empty);
          await flush();
          assert.equal(popup.doc.activeElement, read);
          assert.equal(arrivals, 1, 'a late load must not refocus Read');
          assert.equal(description(read), readResult);
          assert.equal(feedback.getAttribute('aria-live'), null);
          popup.tab();
          assert.equal(popup.doc.activeElement, send);
          assert.match(description(send), /^Local delivery is allowed\. .*Browser inbox on this device/);
        } else {
          assert.equal(check.getAttribute('aria-describedby'), 'previous-send delivery-message');
          assert.match(description(check), recovery === 'earlier receipt' ? /Previous send This send reached Kareero/
            : /Previous send Couldn’t confirm the previous send/);
          assert.doesNotMatch(description(check), /Local delivery is allowed/);
        }
        assert.equal(requests, 1);
        assert.equal(popup.reads.length, 1);
        assert.deepEqual(popup.calls, ['load']);
      });
  }
});

test('Firefox Read describes the grant and current recovery after an unusable listing', async t => {
  for (const [failure, expected, inactive] of [
    ['unverifiable', 'This listing couldn’t be verified.', false],
    ['unverifiable', 'This listing couldn’t be verified.', true],
    ['changed', 'The page changed.', false],
    ['changed', 'The page changed.', true],
    ['unsupported', 'Open a supported Odoo job listing', false],
    ['inaccessible', 'Kareero couldn’t read this tab.', false],
    ['unavailable', 'Couldn’t read this listing right now.', false],
    ['timeout', 'Reading took too long.', false],
  ]) await t.test(failure + (inactive ? ' on keyboard return' : ' on handoff'), async subtest => {
    const decision = deferred(), delayed = deferred();
    const off = {permissions: [], data_collection: []};
    subtest.after(() => { decision.resolve(false); delayed.resolve(); });
    let grants = off, first = true, requests = 0;
    const popup = await mountDeliveryPopup(subtest, {
      query() {
        if (first && failure === 'unsupported') return [{...tab, url: 'https://example.test/'}];
        if (first && failure === 'inaccessible') return [];
        return [tab];
      },
      async read(listing) {
        if (first && failure === 'timeout') await delayed.promise;
        if (first && failure === 'unavailable') {
          Object.defineProperty(listing.observation, 'schemaVersion', {get() { throw new Error('inaccessible listing data'); }});
        }
        return listing;
      },
    }, {readInitially: false, firefoxPermission: {
      async getAll() { return grants; },
      request() { requests++; return decision.promise; },
    }});
    const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    const [read, send, status, preview] = ['read', 'send', 'status', 'preview'].map(id => popup.elements.get(id));
    const describe = target => firefoxActionDescription(popup.root, target);
    read.focus();
    if (failure === 'unverifiable') popup.setTitle('');
    if (failure === 'timeout') subtest.mock.timers.enable({apis: ['setTimeout']});
    const reading = popup.press('read');
    if (failure === 'timeout') {
      await flush();
      subtest.mock.timers.tick(8000);
    }
    await reading;
    popup.tab();
    assert.equal(popup.doc.activeElement, allow);
    allow.listeners.get('click')({isTrusted: true});
    if (failure === 'changed') popup.events.updated.emit(5, {status: 'loading'});
    if (inactive) {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    }
    grants = firefoxGrants;
    decision.resolve(true);
    await flush();
    if (inactive) {
      assert.equal(popup.doc.activeElement, allow);
      popup.doc.focused = true;
      pair.focus();
      popup.tab('backward');
    }
    assert.equal(popup.doc.activeElement, read);
    assert.equal(preview.hidden, true);
    assert.equal(send.hidden, true);
    assert.equal(feedback.getAttribute('aria-live'), null);
    assert.ok(status.textContent.startsWith(expected));
    assert.equal(describe(read), feedback.textContent + ' ' + status.textContent);

    first = false;
    popup.setTitle('New synthetic listing');
    const nextRead = popup.press('read');
    assert.equal(describe(read), 'Reading this listing…');
    await nextRead;
    assert.equal(popup.doc.activeElement, read);
    assert.equal(describe(read), 'Listing ready to review.');
    assert.match(describe(send), /^Local delivery is allowed\. New synthetic listing/);
    assert.equal(requests, 1);
    assert.equal(popup.reads.length, ['unsupported', 'inaccessible'].includes(failure) ? 1 : 2);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('Firefox granting during a busy Read leaves the reader or the pairing action in place', async t => {
  for (const active of ['Read', 'Allow']) await t.test(active, async subtest => {
    const lookup = deferred(), decision = deferred();
    subtest.after(() => { lookup.resolve(); decision.resolve(false); });
    let grants = {permissions: [], data_collection: []}, requests = 0;
    const popup = await mountDeliveryPopup(subtest, {async read(listing) { await lookup.promise; return listing; }}, {
      readInitially: false, firefoxPermission: {
        async getAll() { return grants; },
        request() { requests++; return decision.promise; },
      },
    });
    const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    const [read, send] = ['read', 'send'].map(id => popup.elements.get(id));
    allow.focus();
    allow.listeners.get('click')({isTrusted: true});
    if (active === 'Read') read.focus();
    const reading = popup.press('read');
    await flush();
    assert.equal(read.getAttribute('aria-disabled'), 'true');
    grants = firefoxGrants;
    decision.resolve(true);
    await flush();
    assert.ok(popup.doc.activeElement === (active === 'Read' ? read : pair), 'the earlier logical position survives the grant');
    assert.doesNotMatch(firefoxActionDescription(popup.root, read), /Local delivery is allowed/);
    assert.equal(firefoxActionDescription(popup.root, pair), '');
    assert.equal(pair.textContent, 'Pair with the desktop');
    assert.equal(feedback.getAttribute('aria-live'), null);
    lookup.resolve();
    await reading;
    assert.ok(popup.doc.activeElement === (active === 'Read' ? read : pair), 'completion does not move focus');
    popup.tab(active === 'Read' ? 'forward' : 'backward');
    assert.equal(popup.doc.activeElement, send);
    assert.match(firefoxActionDescription(popup.root, send), /^Local delivery is allowed\./);
    assert.equal(requests, 1);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('Firefox directs an owned grant to the enabled stale-listing Read again action', async t => {
  const removed = event();
  let grants = firefoxGrants, requests = 0;
  const popup = await mountDeliveryPopup(t, {
    send: () => deliveryState('STALE_PREVIEW', {operationToken: null, canSend: true}),
  }, {firefoxPermission: {
    async getAll() { return grants; },
    async request() { requests++; grants = firefoxGrants; return true; },
    onRemoved: removed,
  }});
  const [send, read, readAgain, message] = ['send', 'read', 'read-again', 'delivery-message'].map(id => popup.elements.get(id));
  send.focus();
  await popup.press('send');
  grants = {permissions: [], data_collection: []};
  removed.emit();
  await flush();
  assert.equal(readAgain.hidden, true);
  const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  allow.focus();
  allow.listeners.get('click')({isTrusted: true});
  await flush();
  assert.equal(read.hidden, true);
  assert.equal(readAgain.hidden, false);
  assert.equal(popup.doc.activeElement.id, 'read-again');
  assert.equal(firefoxActionDescription(popup.root, readAgain), feedback.textContent + ' ' + message.textContent);
  assert.equal(feedback.getAttribute('aria-live'), null);
  await popup.press('read-again');
  assert.equal(popup.doc.activeElement, read);
  assert.equal(firefoxActionDescription(popup.root, read), 'Listing ready to review.');
  assert.equal(readAgain.hidden, true);
  assert.equal(readAgain.getAttribute('aria-describedby'), null);
  assert.equal(requests, 1);
  assert.equal(popup.reads.length, 2);
  assert.deepEqual(popup.calls, ['load', 'send']);
});

test('a surviving Firefox Allow speaks through one path and describes the answer on return', async t => {
  const off = {permissions: [], data_collection: []}, removed = event(), readback = deferred();
  let refreshing = false, requests = 0;
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    async getAll() { return refreshing ? readback.promise : off; },
    async request() { requests++; return false; },
    onRemoved: removed,
  }});
  const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  const read = popup.elements.get('read');
  read.focus();
  popup.tab();
  assert.equal(popup.doc.activeElement, allow);
  const description = () => firefoxActionDescription(popup.root, allow);
  allow.listeners.get('click')({isTrusted: true});
  await flush();
  assert.equal(popup.doc.activeElement, allow);
  assert.equal(feedback.getAttribute('aria-live'), 'polite');
  assert.match(feedback.textContent, /Choose Allow local delivery to try again/);
  assert.match(description(), /^Send shares/);
  popup.tab();
  popup.tab('backward');
  assert.equal(popup.doc.activeElement, allow);
  assert.ok(description().startsWith(feedback.textContent + ' Send shares'));
  refreshing = true;
  removed.emit();
  assert.equal(feedback.getAttribute('aria-live'), null);
  assert.doesNotMatch(description(), /Local delivery is off/);
  readback.resolve(off);
  await flush();
  assert.equal(feedback.getAttribute('aria-live'), null);
  assert.match(description(), /^Send shares/, 'passive refresh does not replay the result on the same focus');
  popup.tab();
  popup.tab('backward');
  assert.ok(description().startsWith(feedback.textContent + ' Send shares'));
  popup.controller.dispose();
  assert.match(description(), /^Send shares/);
  assert.equal(requests, 1);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});

test('Firefox permission loss and regrant never describe a previous Check or restore Retry', async t => {
  const removed = event(), added = event();
  let effective = firefoxGrants;
  const popup = await mountDeliveryPopup(t, {
    send: message => deliveryState('UNCONFIRMED', {operationToken: message.operationToken, canCheck: true}),
    check: message => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: message.operationToken,
      canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}}),
  }, {firefoxPermission: {
    async getAll() { return effective; },
    async request() { assert.fail('refresh must not request permission'); },
    onAdded: added,
    onRemoved: removed,
  }});
  await popup.press('send');
  await popup.press('check');
  const [check, retry, read] = ['check', 'retry', 'read'].map(id => popup.elements.get(id));
  assert.equal(retry.hidden, false);
  const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
  pair.focus();
  effective = {permissions: [], data_collection: []};
  removed.emit();
  await flush();
  assert.equal(retry.hidden, true);
  assert.doesNotMatch(firefoxActionDescription(popup.root, read), /Local delivery is allowed/);
  effective = firefoxGrants;
  added.emit();
  await flush();
  assert.equal(popup.doc.activeElement, pair);
  assert.equal(retry.hidden, true);
  assert.equal(check.hidden, false);
  popup.tab('backward');
  assert.equal(popup.doc.activeElement, check);
  assert.match(firefoxActionDescription(popup.root, check), /Couldn’t confirm this send/);
  assert.doesNotMatch(firefoxActionDescription(popup.root, check), /Local delivery is allowed/);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});
function containsAction(target, result, height) {
  const action = target.getBoundingClientRect(), feedback = result.getBoundingClientRect();
  assert.ok(Math.min(action.top - 5, feedback.top) >= 0, 'the complete focus indicator and result start inside the toolbar');
  assert.ok(Math.max(action.bottom + 5, feedback.bottom) <= height, 'the complete action and result fit before further input');
}

test('Firefox fits settled delivery above the toolbar crop with a taller inner document', async t => {
  let token;
  const popup = await mountDeliveryPopup(t, {
    send(message) {
      token = message.operationToken;
      return deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true});
    },
    check: message => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: message.operationToken,
      canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}}),
    retry(message) {
      assert.equal(message.retryToken, retryToken);
      return deliveryState('COMMITTED', {operationToken: token, received: true});
    },
  }, {firefoxPermission: {async getAll() { return firefoxGrants; },
    async request() { assert.fail('delivery UI must not request permission'); }}});
  popup.doc.documentElement.clientHeight = 600;
  popup.boxes.previewHeight = 770;
  const result = popup.elements.get('delivery-status');
  const [send, check, retry] = ['send', 'check', 'retry'].map(id => popup.elements.get(id));
  const details = popup.root.children.flatMap(node => node.children).find(node => node.tag === 'details');
  details.open = true;
  send.focus();
  await popup.press('send'); popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  containsAction(check, result, 389);
  await popup.press('check'); popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  assert.equal(retry.hidden, false);
  containsAction(check, result, 389);
  popup.tab(); popup.reveal();
  containsAction(retry, result, 389);
  await popup.press('retry'); popup.reveal();
  assert.equal(popup.doc.activeElement, result);
  containsAction(result, result, 389);
  assert.equal(result.getAttribute('aria-label'), 'Delivery result');
  const disclosure = popup.root.children[popup.root.children.indexOf(result.parentElement) + 1];
  const nextSummary = disclosure.children[0].children[0];
  assert.equal(nextSummary.textContent, 'Pair with the desktop');
  assert.equal(popup.nextTabTarget(), nextSummary);
  assert.ok(nextSummary.getBoundingClientRect().bottom + 5 <= 389, 'the next Tab target fits after the named result');
  assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
});

test('Firefox keeps off guidance and explicit Allow visible after denial and with the preview open', async t => {
  let requests = 0;
  const popup = await mountDeliveryPopup(t, {}, {readInitially: false, firefoxPermission: {
    async getAll() { return {permissions: [], data_collection: []}; },
    async request() { requests++; return false; },
  }});
  popup.doc.documentElement.clientHeight = 600;
  popup.boxes.previewHeight = 770;
  const permission = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission');
  const allow = permission.children.find(node => node.tag === 'button');
  const statement = permission.children.find(node => node.id === 'local-delivery-status');
  containsAction(allow, statement, 389);
  assert.equal(requests, 0);
  await popup.controller.read();
  allow.focus();
  allow.listeners.get('click')({isTrusted: true});
  await flush();
  containsAction(allow, statement, 389);
  assert.match(statement.textContent, /You can still read listings/);
  assert.equal(popup.elements.get('preview').hidden, false);
  assert.equal(popup.elements.get('title').textContent, observation.title);
  assert.equal(popup.doc.activeElement, allow);
  assert.equal(requests, 1);
  assert.deepEqual(popup.calls, ['load']);
});

test('a keyboard Send reveals the focused Check and its whole outline and outcome', async t => {
  const popup = await mountDeliveryPopup(t);
  popup.elements.get('send').focus();
  await popup.press('send');
  popup.reveal();
  assert.equal(popup.doc.activeElement, popup.elements.get('check'));
  assert.match(popup.elements.get('delivery-status').textContent, /reached Kareero/);
  assert.equal(popup.scroll.scrollTop, 27);
  assert.deepEqual(popup.calls, ['load', 'send']);
});

test('a wrapped Check result and a smaller viewport reveal only the clipped portion', async t => {
  const pending = deferred();
  const popup = await mountDeliveryPopup(t, {check: message => pending.promise.then(() =>
    deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, operationToken: message.operationToken,
      currentSlot: {state: 'MATCHING_CURRENT', checkedAt}}))});
  popup.scroll.scrollTop = 42;
  popup.elements.get('send').focus();
  await popup.press('send'); popup.reveal();
  assert.equal(popup.scroll.scrollTop, 42);
  const check = popup.press('check');
  await flush();
  popup.boxes.check = [211, 255];
  popup.boxes['delivery-status'] = [148, 203];
  pending.resolve(); await check; popup.reveal();
  assert.equal(popup.doc.activeElement, popup.elements.get('check'));
  assert.equal(popup.scroll.scrollTop, 60);
  popup.doc.documentElement.clientHeight = 160;
  popup.view.dispatchEvent(new Event('resize')); popup.reveal();
  assert.equal(popup.scroll.scrollTop, 100);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('settlement respects an independent focus move, scroll with retained focus, and blur', async t => {
  for (const mode of ['focus', 'scroll', 'blur']) await t.test(mode, async subtest => {
    const pending = deferred();
    const reply = message => pending.promise.then(() => deliveryState('RECORDED_FOR_THIS_SEND', {
      received: true, canCheck: true, operationToken: message.operationToken, currentSlot: {state: 'MATCHING_CURRENT', checkedAt},
    }));
    const popup = await mountDeliveryPopup(subtest, mode === 'scroll' ? {check: reply} : {send: reply});
    const send = popup.elements.get('send');
    send.focus();
    let action, initiator = send;
    if (mode === 'scroll') {
      await popup.press('send'); popup.reveal();
      initiator = popup.elements.get('check');
      action = popup.press('check');
      await popup.press('check');
    } else {
      action = popup.press('send');
      await popup.press('send');
    }
    if (mode === 'focus') popup.elements.get('read').focus();
    if (mode === 'scroll') {
      popup.scroll.scrollTop = 15;
      popup.view.dispatchEvent(new Event('scroll'));
      assert.equal(popup.doc.activeElement, initiator);
    }
    if (mode === 'blur') {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    }
    pending.resolve(); await action; popup.reveal();
    assert.equal(popup.doc.activeElement, mode === 'focus' ? popup.elements.get('read') : initiator);
    assert.equal(popup.scroll.scrollTop, mode === 'scroll' ? 15 : 0);
    assert.match(popup.elements.get('delivery-status').textContent, /reached Kareero/);
    assert.deepEqual(popup.calls, mode === 'scroll' ? ['load', 'send', 'check'] : ['load', 'send']);
  });
});

test('a settlement can name the result while closure cancels its deferred reveal', async t => {
  const popup = await mountDeliveryPopup(t, {send: message => deliveryState('COMMITTED', {
    received: true, operationToken: message.operationToken,
  })});
  const outcome = popup.elements.get('delivery-status');
  popup.boxes['delivery-status'] = [172, 216];
  popup.elements.get('send').focus();
  await popup.press('send');
  assert.equal(popup.doc.activeElement, outcome);
  assert.equal(outcome.getAttribute('aria-label'), 'Delivery result');
  assert.equal(outcome.getAttribute('role'), 'group');
  assert.equal(outcome.getAttribute('aria-describedby'), 'delivery-message');
  assert.equal(popup.elements.get('delivery-message').getAttribute('aria-live'), null);
  assert.equal(popup.elements.get('delivery-message').getAttribute('role'), null);
  assert.equal(popup.elements.get('delivery-message').parentElement.getAttribute('aria-live'), null);
  assert.equal(popup.nextTabTarget()?.textContent, 'Read this listing again');
  popup.reveal();
  assert.equal(popup.scroll.scrollTop, 21);
  popup.doc.documentElement.clientHeight = 160;
  popup.view.dispatchEvent(new Event('resize'));
  popup.view.dispatchEvent(new Event('pagehide'));
  popup.reveal();
  assert.equal(popup.scroll.scrollTop, 21);
  assert.deepEqual(popup.calls, ['load', 'send']);
});

test('an owned Firefox result has one name on arrival when the last action disappears', async t => {
  for (const kind of ['stale Send', 'current Check', 'previous Check']) for (const height of [389, 600]) {
    await t.test(kind + ' at ' + height, async subtest => {
      const earlier = kind === 'previous Check', stale = kind === 'stale Send';
      const notices = [], arrivals = [], tokens = [];
      const popup = await mountDeliveryPopup(subtest, {
        ...(earlier && {load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true})}),
        send({operationToken}) {
          tokens.push(operationToken);
          return stale ? deliveryState('STALE_PREVIEW', {operationToken: null, canSend: true})
            : deliveryState('OCCUPIED_DIFFERENT', {operationToken, canCheck: true});
        },
        // A defensive reply accepted by the renderer, independent of broker projection.
        check({operationToken}) {
          tokens.push(operationToken);
          return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken, received: true, canCheck: false});
        },
      }, {firefoxPermission: {async getAll() { return firefoxGrants; },
        async request() { assert.fail('an outcome cannot request permission'); }}});
      const get = id => popup.elements.get(id);
      const group = get('delivery-status'), message = get('delivery-message');
      popup.doc.documentElement.clientHeight = height;
      popup.doc.ariaNotify = text => notices.push(text);
      popup.doc.addEventListener('focusin', () => {
        if (popup.doc.activeElement === group) arrivals.push({
          name: group.getAttribute('aria-labelledby'), description: group.getAttribute('aria-describedby'),
          live: message.parentElement.getAttribute('aria-live'), result: message.textContent,
        });
      });
      if (!earlier) { get('send').focus(); await popup.press('send'); }
      if (!stale) { get('check').focus(); await popup.press('check'); }
      popup.reveal();
      assert.equal(popup.doc.activeElement, group);
      assert.equal(group.getAttribute('role'), 'group');
      assert.equal(group.getAttribute('aria-label'), 'Delivery result');
      assert.equal(get('previous-send').hidden, !earlier);
      assert.deepEqual(arrivals, [{
        name: earlier ? 'delivery-status previous-send delivery-message' : 'delivery-status delivery-message',
        description: null, live: null, result: message.textContent,
      }]);
      assert.match(message.textContent, stale ? /Read the listing again/ : /reached Kareero on this device/);
      assert.equal(message.textContent.includes('Open Browser inbox'), !earlier && !stale);
      assert.deepEqual(notices, []);
      const writes = message.writes;
      popup.controller.refreshPermission(false); popup.reveal();
      assert.equal(group.getAttribute('aria-labelledby'), arrivals[0].name);
      assert.equal(message.writes, writes);
      assert.equal(arrivals.length, 1);
      assert.deepEqual(notices, []);
      assert.deepEqual(tokens, earlier ? [previousOperation] : stale ? [tokens[0]] : [tokens[0], tokens[0]]);
      const next = popup.nextTabTarget();
      assert.equal(next.textContent, stale ? 'Read this listing again' : 'Pair with the desktop');
      if (stale) { next.focus(); await popup.press(next.id); }
      else { get('read').focus(); await popup.press('read'); }
      popup.reveal();
      assert.equal(group.getAttribute('aria-labelledby'), null);
      assert.equal(group.getAttribute('aria-describedby'), 'delivery-message');
      assert.deepEqual(popup.calls, earlier ? ['load', 'check'] : stale ? ['load', 'send'] : ['load', 'send', 'check']);
    });
  }
});

test('an interrupted stale Send leaves the Firefox result in ordinary reading order', async t => {
  for (const change of ['read', 'press', 'selection', 'blur', 'closure']) await t.test(change, async subtest => {
    const reply = deferred();
    const popup = await mountDeliveryPopup(subtest, {send: () => reply.promise}, {
      firefoxPermission: {async getAll() { return firefoxGrants; },
        async request() { assert.fail('an interrupted Send cannot request permission'); }},
    });
    const get = id => popup.elements.get(id);
    const group = get('delivery-status'), message = get('delivery-message');
    get('send').focus();
    const pending = popup.press('send'); await flush();
    if (change === 'read') get('read').focus();
    if (change === 'press') popup.doc.dispatchEvent(new Event('pointerdown'));
    if (change === 'selection') {
      popup.doc.getSelection = () => ({isCollapsed: false, anchorNode: get('role'), focusNode: get('role')});
      popup.doc.dispatchEvent(new Event('selectionchange'));
    }
    if (change === 'blur') popup.view.dispatchEvent(new Event('blur'));
    if (change === 'closure') popup.view.dispatchEvent(new Event('pagehide'));
    const writes = message.writes;
    reply.resolve(deliveryState('STALE_PREVIEW', {operationToken: null, canSend: true}));
    await pending; popup.reveal();
    assert.notEqual(popup.doc.activeElement, group);
    if (change === 'read') assert.equal(popup.doc.activeElement, get('read'));
    assert.equal(group.getAttribute('aria-labelledby'), null);
    assert.equal(group.getAttribute('aria-describedby'), 'delivery-message');
    if (change === 'closure') assert.equal(message.writes, writes);
    else {
      assert.equal(message.parentElement.getAttribute('role'), 'status');
      assert.match(message.textContent, /Read the listing again/);
    }
    assert.deepEqual(popup.calls, ['load', 'send']);
  });
});

test('a first stale Send offers a fresh Read after the named result in both paired popups', async t => {
  for (const mode of ['Chromium', 'Firefox']) await t.test(mode, async subtest => {
    const firefoxPermission = mode === 'Firefox' ? {async getAll() { return firefoxGrants; },
      async request() { assert.fail('recovering a read must not request permission'); }} : null;
    const popup = await mountDeliveryPopup(subtest, {send: () => deliveryState('STALE_PREVIEW', {
      operationToken: null, canSend: true,
    })}, {firefoxPermission});
    if (firefoxPermission) popup.doc.documentElement.clientHeight = 600;
    const [read, send, check, result, preview] = ['read', 'send', 'check', 'delivery-status', 'preview'].map(id => popup.elements.get(id));
    send.focus();
    await popup.press('send'); popup.reveal();
    assert.equal(preview.hidden, true);
    assert.equal(send.hidden, true);
    assert.equal(check.hidden, true);
    assert.equal(popup.doc.activeElement, result);
    assert.equal(result.getAttribute('aria-label'), 'Delivery result');
    assert.equal(result.getAttribute('aria-labelledby'), firefoxPermission ? 'delivery-status delivery-message' : null);
    assert.equal(result.getAttribute('aria-describedby'), firefoxPermission ? null : 'delivery-message');
    assert.match(result.textContent, /Read the listing again/);
    assert.doesNotMatch(result.textContent, /reached Kareero/);
    assert.equal(popup.elements.get('previous-send').hidden, true, 'the first stale capture has no predecessor');
    assert.equal(popup.elements.get('status').textContent, '', 'keep stale guidance in the named result');
    assert.equal(read.hidden, true, 'one fresh Read follows the result');
    const recovery = popup.nextTabTarget();
    assert.equal(recovery?.textContent, 'Read this listing again');
    if (firefoxPermission) {
      containsAction(result, result, 389);
      containsAction(recovery, result, 389);
    }
    recovery.focus();
    if (firefoxPermission) assert.equal(popup.nextTabTarget()?.textContent, 'Pair with the desktop');
    await recovery.listeners.get('click')({isTrusted: false});
    assert.equal(preview.hidden, true);
    await popup.press(recovery.id); popup.reveal();
    assert.equal(popup.doc.activeElement, read);
    assert.equal(read.hidden, false);
    assert.equal(preview.hidden, false);
    assert.equal(send.hidden, false);
    assert.equal(recovery.hidden, true);
    assert.deepEqual(popup.calls, ['load', 'send']);
  });
});

test('pending Check and Retry remain revealable through resize only while the position is owned', async t => {
  for (const action of ['check', 'retry']) for (const change of ['held', 'scroll', 'focus', 'blur', 'new capture']) {
    await t.test(`${action} with ${change}`, async subtest => {
      const pending = deferred();
      subtest.after(() => pending.resolve());
      const popup = await mountDeliveryPopup(subtest, {
        send: message => deliveryState('UNCONFIRMED', {operationToken: message.operationToken, canCheck: true}),
        check: async message => {
          if (action === 'check') await pending.promise;
          return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: message.operationToken,
            canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}});
        },
        retry: () => pending.promise,
      });
      popup.doc.documentElement.clientHeight = 280;
      popup.boxes.retry = [226, 270];
      popup.elements.get('send').focus();
      await popup.press('send'); popup.reveal();
      const control = popup.elements.get(action);
      if (action === 'retry') {
        await popup.press('check');
        control.focus(); popup.reveal();
      }
      const settling = popup.press(action);
      popup.reveal();
      if (change === 'scroll') {
        popup.scroll.scrollTop = 13;
        popup.view.dispatchEvent(new Event('scroll'));
        assert.equal(popup.doc.activeElement, control);
      } else if (change === 'focus') popup.elements.get('read').focus();
      else if (change === 'blur') {
        popup.doc.focused = false;
        popup.view.dispatchEvent(new Event('blur'));
      } else if (change === 'new capture') await popup.press('read');
      popup.doc.documentElement.clientHeight = 180;
      popup.view.dispatchEvent(new Event('resize')); popup.reveal();
      const expected = change === 'held' ? popup.boxes[action][1] + 5 - 180 : change === 'scroll' ? 13 : 0;
      assert.equal(popup.scroll.scrollTop, expected);
      if (change === 'held') containsAction(control, popup.elements.get('delivery-status'), 180);
      pending.resolve(); await settling;
      assert.deepEqual(popup.calls, action === 'check' ? ['load', 'send', 'check'] : ['load', 'send', 'check', 'retry']);
    });
  }
});

test('late Retry repairs a focused Check only when Check disappears', async t => {
  for (const canCheck of [false, true]) for (const reentered of [false, true]) await t.test(
    `${canCheck ? 'Check survives' : 'Check disappears'} ${reentered ? 'after re-entry' : 'without blur'}`, async subtest => {
    const pending = deferred();
    subtest.after(() => pending.resolve());
    let token;
    const popup = await mountDeliveryPopup(subtest, {
      send(message) {
        token = message.operationToken;
        return deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true});
      },
      check: () => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: token,
        canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}}),
      retry: () => pending.promise,
    }, {firefoxPermission: {async getAll() { return firefoxGrants; },
      async request() { assert.fail('focus repair must not request permission'); }}});
    popup.doc.documentElement.clientHeight = 600;
    const [send, check, retry, result] = ['send', 'check', 'retry', 'delivery-status'].map(id => popup.elements.get(id));
    send.focus(); await popup.press('send'); popup.reveal();
    assert.equal(popup.nextTabTarget()?.textContent, 'Pair with the desktop');
    await popup.press('check'); popup.reveal();
    assert.equal(popup.nextTabTarget(), retry);
    popup.tab();
    const settling = popup.press('retry');
    if (reentered) {
      popup.view.dispatchEvent(new Event('blur'));
      popup.doc.activeElement = null;
      retry.focus();
    }
    assert.equal(popup.nextTabTarget('backward'), check);
    popup.tab('backward'); popup.reveal();
    assert.equal(check.getAttribute('aria-disabled'), 'true');
    await popup.press('check');
    pending.resolve(deliveryState('COMMITTED', {operationToken: token, received: true, canCheck}));
    await settling; popup.reveal();
    assert.equal(check.hidden, !canCheck);
    assert.equal(popup.doc.activeElement, canCheck ? check : result);
    containsAction(popup.doc.activeElement, result, 389);
    assert.equal(popup.nextTabTarget()?.textContent, 'Pair with the desktop');
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
  });
});

test('Tab away and back can own the same Send when it disappears', async t => {
  for (const reentered of [false, true]) await t.test(reentered ? 'after blur' : 'without blur', async subtest => {
    const pending = deferred();
    subtest.after(() => pending.resolve());
    const popup = await mountDeliveryPopup(subtest, {send: async message => {
      await pending.promise;
      return deliveryState('COMMITTED', {operationToken: message.operationToken, received: true, canCheck: true});
    }});
    const [send, check, read] = ['send', 'check', 'read'].map(id => popup.elements.get(id));
    send.focus();
    const settling = popup.press('send');
    if (reentered) {
      popup.view.dispatchEvent(new Event('blur'));
      popup.doc.activeElement = null;
      send.focus();
    }
    popup.tab('backward');
    assert.equal(popup.doc.activeElement, read);
    popup.tab('forward', {repeat: true});
    assert.equal(popup.doc.activeElement, send);
    assert.equal(send.getAttribute('aria-disabled'), 'true');
    await popup.press('send');
    pending.resolve(); await settling; popup.reveal();
    assert.deepEqual(popup.calls, ['load', 'send']);
    assert.equal(send.hidden, true);
    assert.equal(popup.doc.activeElement?.id, check.id);
    containsAction(check, popup.elements.get('delivery-status'), 200);
  });
});

function retryResponses(pending, canCheck = false, occupied = false) {
  let operationToken;
  return {
    send(message) {
      operationToken = message.operationToken;
      return deliveryState('UNCONFIRMED', {operationToken, canCheck: true});
    },
    check: () => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken, canCheck: true,
      canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}}),
    async retry() {
      await pending.promise;
      if (occupied) return deliveryState('OCCUPIED_DIFFERENT', {operationToken, canCheck, currentSlot: {state: 'OTHER', checkedAt}});
      return deliveryState('COMMITTED', {operationToken, received: true, canCheck});
    },
  };
}

// Model the incoming button separately from the visible paragraph. In a
// Firefox toolbar a connected description can change after the button has
// already spoken that same paragraph on focus. Actual speech is checked in
// the browser, separately from this ordering test.
async function retryHandoff(t, {firefox = true, earlier = false} = {}) {
  const reply = deferred(), checks = [], grants = [], removed = event();
  let granted = true;
  let operationToken;
  t.after(() => reply.resolve());
  const popup = await mountDeliveryPopup(t, {
    send(message) {
      operationToken = message.operationToken;
      return deliveryState('OCCUPIED_DIFFERENT', {operationToken, canCheck: true, priorReceived: earlier});
    },
    check(message) {
      checks.push(message.operationToken);
      return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken, canCheck: true,
        canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}});
    },
    retry(message) { grants.push(message.retryToken); return reply.promise; },
  }, firefox ? {firefoxPermission: {
    async getAll() { return granted ? firefoxGrants : {permissions: [], data_collection: []}; },
    async request() { assert.fail('unexpected permission request'); },
    onRemoved: removed,
  }} : {flow: true});
  const {doc, elements} = popup;
  const [send, check, retry, message] = ['send', 'check', 'retry', 'delivery-message'].map(id => elements.get(id));
  doc.documentElement.clientHeight = 600;
  send.focus(); await popup.press('send'); popup.reveal();
  await popup.press('check'); popup.reveal(); popup.tab(); popup.reveal();
  assert.equal(doc.activeElement, retry);
  assert.equal(check.hidden, false);
  assert.equal(popup.nextTabTarget('backward'), check);
  const parent = check.parentElement, listener = check.listeners.get('click');
  const descriptions = [], arrivals = [], removals = [];
  const text = Object.getOwnPropertyDescriptor(message, 'textContent');
  Object.defineProperty(message, 'textContent', {...text, set(value) {
    descriptions.push([value, check.isConnected && check.getAttribute('aria-describedby')?.includes('delivery-message')]);
    text.set.call(this, value);
  }});
  const remove = check.remove;
  check.remove = function () {
    removals.push([this.isConnected, this === doc.activeElement]);
    remove.call(this);
  };
  // Hiding Retry may leave focus on the document before focus is repaired.
  doc.body = {};
  let hidden = retry.hidden;
  Object.defineProperty(retry, 'hidden', {get: () => hidden, set(value) {
    hidden = value;
    if (value && doc.activeElement === retry) doc.activeElement = doc.body;
  }});
  doc.addEventListener('focusin', () => {
    const target = doc.activeElement;
    arrivals.push([target.id, target.isConnected, target.getAttribute('aria-describedby'), message.textContent,
      message.parentElement.getAttribute('role'), parent.children.filter(node => node.id === 'check').length]);
  });
  const result = outcome => deliveryState(outcome, {operationToken, canCheck: true, received: outcome === 'COMMITTED'});
  return {popup, reply, result, check, retry, message, parent, listener, descriptions, arrivals, removals, checks, operationToken, grants,
    revoke() { granted = false; removed.emit(); }};
}

test('returning from Retry exposes the same Check with its finished Firefox result exactly once', async t => {
  for (const [outcome, route] of [['UNCONFIRMED', 'immediate'], ['UNCONFIRMED', 'earlier receipt'],
    ['OCCUPIED_DIFFERENT', 'keyboard return'], ['COMMITTED', 'delayed']]) await t.test(route, async subtest => {
    const {popup, reply, result, check, retry, message, parent, listener, descriptions, arrivals, removals,
      checks, operationToken, grants} = await retryHandoff(subtest, {earlier: route === 'earlier receipt'});
    const settling = popup.press('retry');
    if (route !== 'immediate') {
      await flush(); popup.reveal();
      assert.equal(popup.doc.activeElement, retry);
      if (route === 'keyboard return') {
        popup.tab(); popup.tab('backward'); popup.reveal();
        assert.equal(popup.doc.activeElement, retry);
        arrivals.length = 0;
      }
    }
    assert.deepEqual(removals, []);
    reply.resolve(result(outcome)); await settling; popup.reveal();
    const expected = {
      UNCONFIRMED: 'Couldn’t confirm this send. Check Kareero before trying again.',
      OCCUPIED_DIFFERENT: 'A listing was waiting in Kareero when this send was checked, so this one was not saved. Review the Browser inbox in Kareero, then check again.',
      COMMITTED: 'This send reached Kareero on this device.\nOpen Browser inbox in Kareero.',
    }[outcome];
    assert.deepEqual(descriptions, [['Retrying this send…', true], [expected, false]]);
    assert.deepEqual(arrivals, [['check', true, 'delivery-message', expected, null, 1]]);
    assert.deepEqual(removals, [[true, false]]);
    assert.equal(popup.doc.activeElement, check);
    assert.equal(check.getAttribute('aria-label'), 'Check review status');
    assert.equal(check.getAttribute('aria-disabled'), 'false');
    assert.equal(check.parentElement, parent);
    assert.equal(check.nextElementSibling, retry);
    assert.equal(check.listeners.get('click'), listener);
    assert.equal(retry.hidden, true);
    assert.equal(message.textContent, expected);
    if (route === 'earlier receipt') assert.equal(popup.elements.get('earlier-receipt').hidden, false);
    containsAction(check, popup.elements.get('delivery-status'), 389);
    popup.tab();
    assert.equal(popup.doc.activeElement.textContent, 'Pair with the desktop');
    popup.tab('backward'); assert.equal(popup.doc.activeElement, check);
    await listener({isTrusted: false}); await popup.press('retry');
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
    assert.deepEqual(grants, [retryToken]);
    await popup.press('check');
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry', 'check']);
    assert.deepEqual(checks, [operationToken, operationToken]);
    assert.deepEqual(removals, [[true, false]]);
  });
});

test('Retry leaves a stationary Check and later reading or interaction alone', async t => {
  for (const change of ['stationary Check', 'selection', 'press', 'scroll', 'blur', 'closed', 'new capture',
    'document change', 'permission loss', 'Chromium']) await t.test(change, async subtest => {
    const {popup, reply, result, check, retry, removals, arrivals, revoke} = await retryHandoff(subtest, {firefox: change !== 'Chromium'});
    const settling = popup.press('retry'); await flush(); popup.reveal();
    if (change === 'stationary Check') popup.tab('backward');
    if (change === 'selection') popup.doc.getSelection = () => ({isCollapsed: false});
    if (change === 'press') popup.doc.dispatchEvent(new Event('pointerdown'));
    if (change === 'scroll') { popup.scroll.scrollTop = 13; popup.view.dispatchEvent(new Event('scroll')); }
    if (change === 'blur') { popup.doc.focused = false; popup.view.dispatchEvent(new Event('blur')); }
    if (change === 'closed') popup.view.dispatchEvent(new Event('pagehide'));
    if (change === 'new capture') {
      popup.elements.get('read').focus();
      popup.setTitle('Another vacancy'); await popup.press('read'); popup.reveal();
    }
    if (change === 'permission loss') { revoke(); await flush(); popup.reveal(); }
    if (change === 'document change') popup.events.updated.emit(5, {status: 'loading'});
    const position = popup.scroll.scrollTop;
    arrivals.length = 0;
    reply.resolve(result('UNCONFIRMED')); await settling; popup.reveal();
    assert.deepEqual(removals, []);
    if (['press', 'selection', 'scroll', 'blur'].includes(change)) {
      assert.deepEqual(arrivals, []);
      assert.equal(popup.scroll.scrollTop, position);
    }
    if (change === 'stationary Check' || change === 'Chromium') assert.equal(popup.doc.activeElement, check);
    if (change === 'closed') assert.equal(retry.hidden, false);
    if (change === 'permission loss') assert.equal(popup.elements.get('delivery').hidden, true);
    if (change === 'new capture') {
      assert.equal(popup.doc.activeElement, popup.elements.get('read'));
      assert.equal(check.getAttribute('aria-describedby'), 'previous-send delivery-message');
    }
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
  });
});

test('a late Retry correction updates the stationary Check without a second focus', async t => {
  const {popup, reply, result, check, message, removals, arrivals} = await retryHandoff(t);
  await popup.press('retry');
  popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  assert.match(message.textContent, /Couldn’t confirm this send/);
  reply.resolve(result('COMMITTED'));
  await flush(); popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  assert.equal(arrivals.length, 1);
  assert.equal(check.getAttribute('aria-describedby'), 'delivery-message');
  assert.equal(message.parentElement.getAttribute('role'), null);
  assert.match(message.textContent, /reached Kareero on this device\.\nOpen Browser inbox in Kareero\.$/);
  assert.deepEqual(removals, [[true, false]]);
  assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
});

test('a press or text selection after Retry focus prevents a queued reveal', async t => {
  for (const change of ['press', 'selection']) await t.test(change, async subtest => {
    const {popup, reply, result, check} = await retryHandoff(subtest);
    const settling = popup.press('retry'); await flush(); popup.reveal();
    popup.doc.documentElement.clientHeight = 170;
    reply.resolve(result('UNCONFIRMED')); await settling;
    assert.equal(popup.doc.activeElement, check);
    const position = popup.scroll.scrollTop;
    assert.ok(check.getBoundingClientRect().bottom > 170);
    if (change === 'press') popup.doc.dispatchEvent(new Event('pointerdown'));
    else popup.doc.getSelection = () => ({isCollapsed: false});
    popup.reveal();
    assert.equal(popup.scroll.scrollTop, position);
  });
});

test('the named result yields its queued reveal to a later press or text range', async t => {
  for (const firefox of [true, false]) for (const change of ['held', 'press', 'selection', 'selection cleared']) {
    await t.test(`${firefox ? 'Firefox' : 'Chromium'} ${change}`, async subtest => {
      const {popup, reply, result, removals} = await retryHandoff(subtest, {firefox});
      const {doc, elements, scroll} = popup;
      const status = elements.get('delivery-status');
      const settling = popup.press('retry'); await flush(); popup.reveal();
      const position = scroll.scrollTop;
      status.getBoundingClientRect = () => ({top: position + 327 - scroll.scrollTop, bottom: position + 403 - scroll.scrollTop});
      doc.documentElement.clientHeight = 389;
      reply.resolve({...result('COMMITTED'), canCheck: false});
      await settling;
      assert.equal(doc.activeElement, status);
      assert.equal(status.getAttribute('aria-label'), 'Delivery result');
      assert.deepEqual(removals, []);
      assert.equal(scroll.scrollTop, position);
      if (change === 'press') doc.dispatchEvent(new Event('pointerdown'));
      if (change.startsWith('selection')) {
        const role = elements.get('role');
        const range = {anchorNode: role, anchorOffset: 11, focusNode: role, focusOffset: 2, isCollapsed: false};
        doc.getSelection = () => range;
        if (change === 'selection cleared') {
          doc.dispatchEvent(new Event('selectionchange'));
          range.isCollapsed = true;
        }
      }
      popup.reveal();
      assert.equal(scroll.scrollTop, position + (change === 'held' ? 19 : 0));
      assert.equal(doc.activeElement, status);
      assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
    });
  }
});

test('a passive render during Retry cannot erase a later interaction', async t => {
  for (const change of ['none', 'press', 'selection cleared', 'keyboard return']) await t.test(change, async subtest => {
    const {popup, reply, result, check, removals, arrivals} = await retryHandoff(subtest);
    const settling = popup.press('retry'); await flush(); popup.reveal();
    popup.controller.refreshPermission();
    if (change === 'press') popup.doc.dispatchEvent(new Event('pointerdown'));
    if (change === 'selection cleared') {
      popup.doc.getSelection = () => ({isCollapsed: false});
      popup.doc.dispatchEvent(new Event('selectionchange'));
      popup.doc.getSelection = () => ({isCollapsed: true});
    }
    if (change === 'keyboard return') { popup.tab(); popup.tab('backward'); }
    arrivals.length = 0;
    reply.resolve(result('UNCONFIRMED')); await settling; popup.reveal();
    const ownsResult = change === 'none' || change === 'keyboard return';
    assert.equal(removals.length, Number(ownsResult));
    assert.equal(arrivals.length, Number(ownsResult));
    assert.equal(popup.doc.activeElement === check, ownsResult);
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
  });
});

test('Retry only repairs a fresh local keyboard position after return', async t => {
  for (const route of ['same Retry without blur', 'same Retry after blur', 'restored Retry', 'restored Check',
    'untrusted Tab', 'expired Tab', 'canceled Tab', 'later scroll', 'later blur', 'closed']) await t.test(route, async subtest => {
    const pending = deferred();
    subtest.after(() => pending.resolve());
    const popup = await mountDeliveryPopup(subtest, retryResponses(pending), {firefoxPermission: {
      async getAll() { return firefoxGrants; }, async request() { assert.fail('navigation cannot request permission'); },
    }});
    popup.doc.documentElement.clientHeight = 600;
    const [send, check, retry, result] = ['send', 'check', 'retry', 'delivery-status'].map(id => popup.elements.get(id));
    send.focus(); await popup.press('send'); popup.reveal();
    await popup.press('check');
    popup.tab(); popup.reveal();
    assert.equal(popup.doc.activeElement, retry);
    const settling = popup.press('retry'); popup.reveal();
    const restored = route === 'restored Check' ? check : retry;
    if (route !== 'same Retry without blur') {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
      popup.doc.activeElement = null;
      popup.doc.focused = true;
      restored.focus();
    }
    if (route === 'untrusted Tab') {
      popup.tab('forward', {isTrusted: false});
      popup.tab('backward', {isTrusted: false});
    } else if (['expired Tab', 'canceled Tab'].includes(route)) {
      popup.tab();
      const event = popup.tabKey('backward');
      if (route === 'expired Tab') await new Promise(resolve => setTimeout(resolve, 0));
      else event.preventDefault();
      retry.focus();
    } else if (!route.startsWith('restored')) {
      popup.tab();
      assert.equal(popup.doc.activeElement?.textContent, 'Pair with the desktop');
      popup.tab('backward');
      assert.equal(popup.doc.activeElement, retry);
    }
    if (route === 'later scroll') {
      popup.scroll.scrollTop = 13;
      popup.view.dispatchEvent(new Event('scroll'));
    } else if (route === 'later blur') {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    } else if (route === 'closed') popup.view.dispatchEvent(new Event('pagehide'));
    if (route.startsWith('restored')) {
      popup.doc.documentElement.clientHeight = 150;
      popup.view.dispatchEvent(new Event('resize')); popup.reveal();
    }
    pending.resolve(); await settling; popup.reveal();
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
    if (route === 'closed') {
      assert.equal(popup.doc.activeElement, retry);
      assert.equal(retry.hidden, false);
      return;
    }
    assert.match(result.textContent, /reached Kareero/);
    assert.equal(retry.hidden, true);
    if (route.startsWith('same Retry')) {
      assert.equal(popup.doc.activeElement?.id, result.id);
      containsAction(result, result, 389);
      popup.tab();
      assert.equal(popup.doc.activeElement?.textContent, 'Pair with the desktop');
    } else {
      assert.equal(popup.doc.activeElement?.id, restored.id);
      assert.equal(popup.scroll.scrollTop, route === 'later scroll' ? 13 : 0);
    }
  });
});

test('a queued shrink still reveals a surviving Check when Retry settles first', async t => {
  for (const order of ['settlement first', 'frame first', 'coalesced resize', 'deliberate scroll', 'later blur']) await t.test(order, async subtest => {
    const pending = deferred();
    subtest.after(() => pending.resolve());
    const popup = await mountDeliveryPopup(subtest, retryResponses(pending, true));
    popup.doc.documentElement.clientHeight = 300;
    popup.boxes.check = [200, 244];
    popup.boxes.retry = [224, 268];
    const [send, check, retry, result] = ['send', 'check', 'retry', 'delivery-status'].map(id => popup.elements.get(id));
    send.focus(); await popup.press('send'); popup.reveal();
    await popup.press('check'); popup.reveal();
    popup.tab();
    assert.equal(popup.doc.activeElement, retry);
    const settling = popup.press('retry');
    popup.tab('backward');
    if (order !== 'coalesced resize') popup.reveal();
    popup.doc.documentElement.clientHeight = 180;
    popup.view.dispatchEvent(new Event('resize'));
    if (order === 'frame first') popup.reveal();
    pending.resolve(); await settling;
    if (order === 'deliberate scroll') {
      popup.scroll.scrollTop = 13;
      popup.view.dispatchEvent(new Event('scroll'));
    } else if (order === 'later blur') {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    }
    popup.reveal();
    assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
    assert.equal(popup.doc.activeElement, check);
    assert.equal(popup.scroll.scrollTop, order === 'deliberate scroll' ? 13 : order === 'later blur' ? 0 : 69);
    if (order.endsWith('first') || order === 'coalesced resize') containsAction(check, result, 180);
  });
});

test('a surviving owned Check reveals the wrap of an occupied Retry result', async t => {
  for (const [mode, height] of [['no resize', 325], ['frame first', 270],
    ['settlement first', 270], ['already fits', 389], ['intentional scroll', 270]]) {
    await t.test(mode, async subtest => {
      const pending = deferred();
      subtest.after(() => pending.resolve());
      const popup = await mountDeliveryPopup(subtest, retryResponses(pending, true, true), {firefoxPermission: {
        async getAll() { return firefoxGrants; }, async request() { assert.fail('result reflow cannot request permission'); },
      }});
      const initialHeight = mode.endsWith('first') || mode === 'intentional scroll' ? 600 : height;
      popup.doc.documentElement.clientHeight = initialHeight;
      const [send, check, retry, result] = ['send', 'check', 'retry', 'delivery-status'].map(id => popup.elements.get(id));
      send.focus(); await popup.press('send'); popup.reveal();
      await popup.press('check'); popup.reveal();
      popup.tab();
      assert.equal(popup.doc.activeElement, retry);
      const settling = popup.press('retry');
      popup.tab('backward'); popup.reveal();
      assert.equal(popup.doc.activeElement, check);
      const before = result.getBoundingClientRect().bottom - result.getBoundingClientRect().top;
      check.focus = () => assert.fail('keep the surviving control focused without refocusing');
      let scrolling = popup.scroll.scrollTop, writes = 0;
      Object.defineProperty(popup.scroll, 'scrollTop', {get: () => scrolling, set(value) { scrolling = value; writes++; }});
      const minimumScroll = () => Math.max(0, Math.ceil(check.getBoundingClientRect().bottom + scrolling + 5 - height));
      if (height !== initialHeight) {
        popup.doc.documentElement.clientHeight = height;
        popup.view.dispatchEvent(new Event('resize'));
        if (mode === 'frame first') {
          const pendingScroll = minimumScroll();
          assert.ok(pendingScroll > 0);
          popup.reveal();
          assert.equal(popup.scroll.scrollTop, pendingScroll);
        }
      }
      if (mode === 'intentional scroll') {
        popup.scroll.scrollTop = 54;
        popup.view.dispatchEvent(new Event('scroll'));
        writes = 0;
      }
      pending.resolve(); await settling; popup.reveal();
      assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
      assert.equal(popup.doc.activeElement, check);
      assert.match(result.textContent, /A listing was waiting in Kareero/);
      assert.ok(result.getBoundingClientRect().bottom - result.getBoundingClientRect().top > before);
      const expected = mode === 'intentional scroll' ? 54 : minimumScroll();
      assert.equal(popup.scroll.scrollTop, expected);
      assert.equal(writes, mode === 'frame first' ? 2 : mode === 'intentional scroll' || mode === 'already fits' ? 0 : 1);
      if (mode !== 'intentional scroll') containsAction(check, result, height);
    });
  }
});

test('a deliberate Tab can own a pending action that began without focus', async t => {
  for (const action of ['send', 'retry']) await t.test(action, async subtest => {
    const pending = deferred();
    subtest.after(() => pending.resolve());
    const responses = action === 'retry' ? retryResponses(pending) : {send: async message => {
      await pending.promise;
      return deliveryState('COMMITTED', {operationToken: message.operationToken, received: true, canCheck: true});
    }};
    const popup = await mountDeliveryPopup(subtest, responses, {firefoxPermission: {
      async getAll() { return firefoxGrants; }, async request() { assert.fail('navigation cannot request permission'); },
    }});
    popup.doc.documentElement.clientHeight = 600;
    const [read, send, check, retry, result] = ['read', 'send', 'check', 'retry', 'delivery-status'].map(id => popup.elements.get(id));
    if (action === 'retry') {
      send.focus(); await popup.press('send'); await popup.press('check'); popup.reveal();
      assert.equal(popup.doc.activeElement, check);
    } else read.focus();
    const settling = popup.press(action);
    popup.tab();
    assert.equal(popup.doc.activeElement, action === 'retry' ? retry : send);
    pending.resolve(); await settling; popup.reveal();
    assert.equal(popup.doc.activeElement?.id, action === 'retry' ? result.id : check.id);
    containsAction(popup.doc.activeElement, result, 389);
    assert.deepEqual(popup.calls, action === 'retry' ? ['load', 'send', 'check', 'retry'] : ['load', 'send']);
  });
});

test('a newer capture keeps the older pending Send out of its keyboard order', async t => {
  const pending = deferred();
  t.after(() => pending.resolve());
  const popup = await mountDeliveryPopup(t, {send: async message => {
    await pending.promise;
    return deliveryState('COMMITTED', {operationToken: message.operationToken, received: true, canCheck: true});
  }}, {firefoxPermission: {
    async getAll() { return firefoxGrants; },
    async request() { assert.fail('reading and moving focus do not request permission'); },
  }});
  const [send, check, read, title] = ['send', 'check', 'read', 'title'].map(id => popup.elements.get(id));
  send.focus();
  const settling = popup.press('send');
  assert.equal(popup.doc.activeElement, send);
  assert.equal(send.hidden, false);
  assert.notEqual(send.tabIndex, -1);
  read.focus();
  popup.setTitle('New synthetic source');
  await popup.press('read');
  assert.equal(send.getAttribute('aria-describedby'), 'previous-send delivery-message');
  popup.tab();
  const newerPosition = popup.doc.activeElement;
  assert.equal(newerPosition.textContent, 'Pair with the desktop', `focus stayed on ${newerPosition.id || newerPosition.tag}`);
  pending.resolve();
  await settling;
  popup.reveal();
  assert.equal(popup.doc.activeElement, newerPosition);
  assert.equal(check.hidden, false);
  assert.notEqual(check.tabIndex, -1);
  assert.equal(title.textContent, 'New synthetic source');
  assert.deepEqual(popup.calls, ['load', 'send']);
});

test('a newer capture skips the pending Retry while the original operation settles', async t => {
  const pending = deferred();
  t.after(() => pending.resolve());
  const popup = await mountDeliveryPopup(t, retryResponses(pending, true), {firefoxPermission: {
    async getAll() { return firefoxGrants; },
    async request() { assert.fail('reading cannot request permission'); },
  }});
  const [send, check, retry, read, title] = ['send', 'check', 'retry', 'read', 'title'].map(id => popup.elements.get(id));
  send.focus();
  await popup.press('send');
  await popup.press('check');
  retry.focus();
  const settling = popup.press('retry');
  assert.notEqual(retry.tabIndex, -1);
  read.focus();
  popup.setTitle('New synthetic source during Retry');
  await popup.press('read');
  const previousOrder = [retry.tabIndex, check.tabIndex];
  popup.tab();
  const destination = popup.doc.activeElement;
  pending.resolve();
  await settling;
  popup.reveal();
  assert.deepEqual(previousOrder, [-1, -1]);
  assert.equal(destination.textContent, 'Pair with the desktop');
  assert.equal(popup.doc.activeElement, destination);
  assert.equal(title.textContent, 'New synthetic source during Retry');
  assert.equal(check.tabIndex, 0);
  assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
});

test('an earlier Send timeout and late result preserve the current reading or keyboard position', {concurrency: true}, async t => {
  await Promise.all(['receipt while reading', 'refusal with owned Check', 'refusal after deliberate movement'].map(route =>
    t.test(route, async subtest => {
      const pending = deferred();
      subtest.after(() => pending.resolve());
      const reading = route === 'receipt while reading';
      const popup = await mountDeliveryPopup(subtest, {
        async send(message) {
          await pending.promise;
          return reading ? deliveryState('COMMITTED', {operationToken: message.operationToken, received: true, canCheck: true})
            : deliveryState('STALE_PREVIEW', {operationToken: null, canSend: true});
        },
      }, {firefoxPermission: {
        async getAll() { return firefoxGrants; },
        async request() { assert.fail('presentation cannot request permission'); },
      }});
      popup.doc.documentElement.clientHeight = 389;
      const [send, check, read, preview, title, result] = ['send', 'check', 'read', 'preview', 'title', 'delivery-status'].map(id => popup.elements.get(id));
      send.focus();
      const settling = popup.press('send');
      read.focus();
      popup.setTitle('New synthetic source after an earlier Send');
      await popup.press('read');
      if (reading) {
        popup.scroll.scrollTop = preview.getBoundingClientRect().top + 50;
        popup.view.dispatchEvent(new Event('scroll'));
      }
      const before = preview.getBoundingClientRect().top;
      await settling;
      popup.reveal();
      const timedOut = preview.getBoundingClientRect().top;
      let destination = read;
      if (!reading) {
        popup.tab();
        assert.equal(popup.doc.activeElement, check);
        destination = send;
        if (route === 'refusal after deliberate movement') {
          popup.tab();
          destination = popup.doc.activeElement;
          assert.equal(destination.textContent, 'Pair with the desktop');
        }
      }
      pending.resolve();
      await flush();
      popup.reveal();
      assert.equal(popup.doc.activeElement, destination);
      if (reading) {
        assert.deepEqual([timedOut, preview.getBoundingClientRect().top], [before, before]);
        assert.match(result.textContent, /Previous send/);
      } else {
        assert.equal(check.hidden, true);
        assert.equal(send.hidden, false);
      }
      assert.equal(title.textContent, 'New synthetic source after an earlier Send');
      assert.deepEqual(popup.calls, ['load', 'send']);
    })));
});

test('a correlated prior result keeps the newer Firefox preview at its latest reading position', async t => {
  for (const [outcome, position] of [
    ['COMMITTED', 'reading'], ['PREVIOUS_CHECK_REQUIRED', 'reading'],
    ['COMMITTED', 'top'], ['PREVIOUS_CHECK_REQUIRED', 'inactive'],
  ]) await t.test(`${outcome} while ${position}`, async subtest => {
    const pending = deferred();
    subtest.after(() => pending.resolve());
    const popup = await mountDeliveryPopup(subtest, {
      load: () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canSend: true, canCheck: true}),
      async send(message) {
        await pending.promise;
        const operationToken = outcome === 'COMMITTED' ? message.operationToken : previousOperation;
        return deliveryState(outcome, {operationToken, received: true, canCheck: true});
      },
    }, {firefoxPermission: {
      async getAll() { return firefoxGrants; },
      async request() { assert.fail('reflow does not request permission'); },
    }});
    popup.doc.documentElement.clientHeight = 389;
    const [send, read, preview, title, excerpt, result] = ['send', 'read', 'preview', 'title', 'excerpt', 'delivery-status'].map(id => popup.elements.get(id));
    send.focus();
    const settling = popup.press('send');
    read.focus();
    popup.setTitle('Current synthetic listing');
    await popup.press('read');
    const selected = excerpt.textContent;
    Object.defineProperty(excerpt, 'textContent', {
      get: () => selected,
      set: () => assert.fail('the retained preview text must stay attached'),
    });
    if (position !== 'top') {
      popup.scroll.scrollTop = preview.getBoundingClientRect().top + 33;
      popup.view.dispatchEvent(new Event('scroll'));
      popup.scroll.scrollTop += 17;
      popup.view.dispatchEvent(new Event('scroll'));
    }
    if (position === 'inactive') {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    }
    const before = preview.getBoundingClientRect().top;
    const scrollBefore = popup.scroll.scrollTop;
    pending.resolve();
    await settling;
    popup.reveal();
    if (position === 'reading') {
      assert.equal(preview.getBoundingClientRect().top, before);
      assert.ok(outcome === 'COMMITTED' ? popup.scroll.scrollTop < scrollBefore : popup.scroll.scrollTop > scrollBefore);
    } else assert.equal(popup.scroll.scrollTop, scrollBefore);
    assert.equal(popup.doc.activeElement, read);
    assert.equal(title.textContent, 'Current synthetic listing');
    assert.equal(excerpt.textContent, selected);
    assert.match(result.textContent, outcome === 'COMMITTED' ? /Previous send/ : /Check the previous send/);
    assert.deepEqual(popup.calls, ['load', 'send']);
  });
});

test('the owned Firefox permission return keeps its destination visible on later shrink', async t => {
  for (const [target, movement] of [['send', 'none'], ['read', 'none'], ['send', 'scroll'], ['send', 'focus'], ['send', 'blur']]) {
    await t.test(`${target} with ${movement} movement`, async subtest => {
      let effective = {permissions: [], data_collection: []}, requests = 0;
      const popup = await mountDeliveryPopup(subtest, {}, {readInitially: target === 'send', firefoxPermission: {
        async getAll() { return effective; },
        async request() { requests++; effective = firefoxGrants; return true; },
      }});
      popup.doc.documentElement.clientHeight = 389;
      const permission = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission');
      const [allow, feedback] = permission.children;
      const focused = popup.elements.get(target);
      if (target === 'read') focused.getBoundingClientRect = () => ({
        top: 65 - popup.scroll.scrollTop, bottom: 109 - popup.scroll.scrollTop,
      });
      allow.focus();
      await allow.listeners.get('click')({isTrusted: true});
      await flush();
      popup.reveal();
      assert.equal(popup.doc.activeElement, focused);
      assert.equal(popup.scroll.scrollTop, 0);
      if (movement === 'scroll') {
        popup.scroll.scrollTop = 13;
        popup.view.dispatchEvent(new Event('scroll'));
      } else if (movement === 'focus') {
        popup.elements.get('read').focus();
      } else if (movement === 'blur') {
        popup.doc.focused = false;
        popup.view.dispatchEvent(new Event('blur'));
      }
      const height = focused.getBoundingClientRect().bottom + popup.scroll.scrollTop - 15;
      popup.doc.documentElement.clientHeight = height;
      popup.view.dispatchEvent(new Event('resize'));
      popup.reveal();
      if (movement === 'none') {
        assert.equal(popup.scroll.scrollTop, 20);
        containsAction(focused, target === 'send' ? feedback : focused, height);
      } else {
        assert.equal(popup.scroll.scrollTop, movement === 'scroll' ? 13 : 0);
      }
      assert.equal(popup.doc.activeElement, movement === 'focus' ? popup.elements.get('read') : focused);
      assert.equal(requests, 1);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('permission reveal survives initial load and delivery settlement for the same or earlier capture', async t => {
  for (const timing of ['initial load', 'same capture', 'earlier delivery']) await t.test(timing, async subtest => {
    const pending = deferred(), removed = event();
    const off = {permissions: [], data_collection: []};
    let effective = timing === 'initial load' ? off : firefoxGrants, requests = 0;
    const responses = timing === 'initial load' ? {load: () => pending.promise} : {
      async send(message) {
        await pending.promise;
        return deliveryState('COMMITTED', {operationToken: message.operationToken, received: true, canCheck: true});
      },
    };
    subtest.after(() => pending.resolve(deliveryState('EMPTY', {canSend: true})));
    const popup = await mountDeliveryPopup(subtest, responses, {firefoxPermission: {
      async getAll() { return effective; },
      async request() { requests++; effective = firefoxGrants; return true; },
      onRemoved: removed,
    }});
    popup.doc.documentElement.clientHeight = 550;
    const [send, read, preview] = ['send', 'read', 'preview'].map(id => popup.elements.get(id));
    read.getBoundingClientRect = () => ({top: 65 - popup.scroll.scrollTop, bottom: 109 - popup.scroll.scrollTop});
    preview.getBoundingClientRect = () => ({top: 720 - popup.scroll.scrollTop, bottom: 1320 - popup.scroll.scrollTop});
    let earlier;
    if (timing !== 'initial load') {
      send.focus();
      earlier = popup.press('send');
      read.focus();
      if (timing === 'earlier delivery') await popup.press('read');
      effective = off;
      removed.emit();
      await flush();
    }
    const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
    allow.focus();
    popup.scroll.scrollTop = 96;
    popup.view.dispatchEvent(new Event('scroll'));
    await allow.listeners.get('click')({isTrusted: true});
    await flush();
    assert.equal(popup.doc.activeElement, read);
    pending.resolve(deliveryState('EMPTY', {canSend: true}));
    if (earlier) await earlier;
    else await flush();
    popup.doc.documentElement.clientHeight = 389;
    popup.view.dispatchEvent(new Event('resize'));
    popup.reveal();
    assert.equal(popup.doc.activeElement, read);
    containsAction(read, feedback, 389);
    assert.equal(requests, 1);
    assert.deepEqual(popup.calls, timing === 'initial load' ? ['load'] : ['load', 'send']);
  });
});

test('a rejected Firefox Allow checks the effective grant and preserves the ordinary recovery route', async t => {
  for (const [state, focusId, message] of [
    ['off', 'allow-local-delivery', /Local delivery is off.*Choose Allow local delivery to try again/],
    ['granted', 'send', /Local delivery is allowed/],
    ['unavailable', 'read', /permission is unavailable.*Reopen this popup to check again/],
  ]) await t.test(state, async subtest => {
    const off = {permissions: [], data_collection: []};
    let reads = 0, requests = 0;
    const permissions = {
      async getAll() {
        reads++;
        if (reads === 2 && state === 'unavailable') throw new Error('ordinary readback failed');
        return reads === 2 && state === 'granted' ? firefoxGrants : off;
      },
      async request() { requests++; throw new Error('ordinary permission request rejected'); },
    };
    const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: permissions});
    popup.doc.documentElement.clientHeight = 315;
    const permission = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission');
    const [allow, feedback] = permission.children;
    assert.equal(allow.hidden, false);
    assert.equal(reads, 1);
    popup.elements.get('read').focus();
    popup.tab();
    assert.equal(popup.doc.activeElement, allow);
    await allow.listeners.get('click')({isTrusted: true});
    await flush();
    popup.reveal();

    const send = popup.elements.get('send');
    assert.equal(reads, 2, 'one passive read follows the rejected request');
    assert.equal(allow.hidden, state !== 'off');
    assert.equal(allow.disabled, false);
    assert.equal(Boolean(send.closest('[hidden]')), state !== 'granted');
    assert.equal(popup.doc.activeElement.id, focusId);
    assert.equal(feedback.getAttribute('role'), state === 'off' ? 'status' : null);
    assert.equal(allow.getAttribute('aria-describedby'), 'local-delivery-disclosure');
    assert.match(feedback.textContent, message);
    containsAction(popup.doc.activeElement, feedback, 315);
    assert.equal(popup.elements.get('preview').hidden, false);
    assert.deepEqual(popup.calls, ['load']);

    if (state === 'unavailable') {
      popup.controller.dispose();
      const reopened = await mountDeliveryPopup(subtest, {}, {readInitially: false, firefoxPermission: permissions});
      const [reopenedAllow, reopenedFeedback] = reopened.root.children
        .find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
      assert.equal(reads, 3, 'ordinary reopening reads the effective grant again');
      assert.equal(reopenedAllow.hidden, false);
      assert.match(reopenedFeedback.textContent, /Local delivery is off/);
      assert.equal(reopened.elements.get('preview').hidden, true);
      assert.deepEqual(reopened.calls, ['load']);
    }
    assert.equal(requests, 1);
  });
});

test('a rejected Firefox Allow readback cannot replace a newer effective grant or focus', async t => {
  const off = {permissions: [], data_collection: []};
  for (const [newer, late, change] of [[firefoxGrants, off, 'onAdded'], [off, firefoxGrants, 'onRemoved']]) {
    await t.test(change, async subtest => {
      const changed = event(), readback = deferred();
      subtest.after(() => readback.resolve(late));
      let reads = 0, requests = 0;
      const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: {
        async getAll() {
          reads++;
          if (reads === 2) return readback.promise;
          return reads === 1 ? off : newer;
        },
        async request() { requests++; throw new Error('ordinary permission request rejected'); },
        [change]: changed,
      }});
      const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
      const preview = popup.elements.get('preview');
      const listing = popup.elements.get('title').textContent;
      popup.doc.documentElement.clientHeight = 315;
      allow.focus();
      await allow.listeners.get('click')({isTrusted: true});
      await flush();
      assert.equal(reads, 2, 'the rejected request is waiting for its effective grant');
      assert.match(feedback.textContent, /^Checking Firefox delivery permission/);
      assert.doesNotMatch(feedback.textContent, /Choose Allow/);
      assert.equal(feedback.getAttribute('role'), 'status');
      assert.equal(allow.disabled, true);
      assert.equal(popup.doc.activeElement, allow);
      assert.equal(preview.hidden, false);
      assert.equal(popup.elements.get('title').textContent, listing);
      assert.equal(popup.elements.get('read').hidden, false);
      popup.reveal();
      containsAction(allow, feedback, 315);
      await allow.listeners.get('click')({isTrusted: true});
      assert.equal(requests, 1, 'a pending read cannot request permission again');
      changed.emit();
      await flush();
      const permitted = newer === firefoxGrants;
      assert.match(feedback.textContent, permitted ? /Local delivery is allowed/ : /Local delivery is off/);
      const send = popup.elements.get('send');
      assert.equal(popup.doc.activeElement, permitted ? send : allow);
      const read = popup.elements.get('read');
      read.focus();
      readback.resolve(late);
      await flush();
      assert.equal(reads, 3);
      assert.match(feedback.textContent, permitted ? /Local delivery is allowed/ : /Local delivery is off/);
      assert.equal(allow.hidden, permitted);
      assert.equal(Boolean(send.closest('[hidden]')), !permitted);
      assert.equal(popup.doc.activeElement, read);
      assert.equal(requests, 1);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('a late Firefox permission rejection cannot announce a check after a newer grant', async t => {
  const request = deferred(), added = event();
  t.after(() => request.resolve());
  const off = {permissions: [], data_collection: []};
  let reads = 0, requests = 0;
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    async getAll() { return ++reads === 1 ? off : firefoxGrants; },
    async request() {
      requests++;
      await request.promise;
      throw new Error('ordinary permission request rejected');
    },
    onAdded: added,
  }});
  const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  allow.focus();
  await allow.listeners.get('click')({isTrusted: true});
  added.emit();
  await flush();
  assert.match(feedback.textContent, /Local delivery is allowed/);
  const read = popup.elements.get('read');
  read.focus();
  request.resolve();
  await flush();
  assert.equal(popup.doc.activeElement, read);
  assert.match(feedback.textContent, /Local delivery is allowed/);
  assert.equal(allow.hidden, true);
  assert.equal(reads, 2, 'the superseded request starts no new grant read');
  assert.equal(requests, 1);
  assert.deepEqual(popup.calls, ['load']);
});

test('scrolling during the permission prompt vetoes reveal while allowing the focus handoff', async t => {
  for (const route of ['direct grant', 'onAdded readback']) await t.test(route, async subtest => {
    const pending = deferred(), added = event();
    subtest.after(() => pending.resolve(true));
    let effective = {permissions: [], data_collection: []}, requests = 0;
    const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: {
      async getAll() { return effective; },
      request() { requests++; return pending.promise; },
      onAdded: added,
    }});
    const [allow] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
    allow.focus();
    await allow.listeners.get('click')({isTrusted: true});
    popup.scroll.scrollTop = 13;
    popup.view.dispatchEvent(new Event('scroll'));
    effective = firefoxGrants;
    if (route === 'onAdded readback') { added.emit(); await flush(); }
    pending.resolve(true);
    await flush();
    popup.doc.documentElement.clientHeight = 200;
    popup.view.dispatchEvent(new Event('resize'));
    popup.reveal();
    assert.equal(popup.doc.activeElement, popup.elements.get('send'));
    assert.equal(popup.scroll.scrollTop, 13);
    assert.equal(requests, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('passive permission removal preserves the active preview without scrolling an inactive popup', async t => {
  for (const active of [true, false]) await t.test(active ? 'visible reading position' : 'inactive popup', async subtest => {
    const removed = event();
    let effective = firefoxGrants;
    const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: {
      async getAll() { return effective; },
      async request() { assert.fail('passive grant readback cannot request permission'); },
      onRemoved: removed,
    }});
    const [read, preview] = ['read', 'preview'].map(id => popup.elements.get(id));
    popup.doc.documentElement.clientHeight = 389;
    read.focus();
    popup.scroll.scrollTop = preview.getBoundingClientRect().top + 42;
    popup.view.dispatchEvent(new Event('scroll'));
    if (!active) {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    }
    const before = preview.getBoundingClientRect().top;
    const scrollBefore = popup.scroll.scrollTop;
    effective = {permissions: [], data_collection: []};
    removed.emit();
    await flush();
    popup.reveal();
    assert.equal(popup.doc.activeElement, read);
    if (active) assert.equal(preview.getBoundingClientRect().top, before);
    else assert.equal(popup.scroll.scrollTop, scrollBefore);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('a passive Firefox grant refresh recovers only focus that its delivery region hides', async t => {
  const off = {permissions: [], data_collection: []};
  for (const [action, result, movement] of [
    ['send', off, 'none'], ['check', off, 'browser clears focus'], ['retry', off, 'none'],
    ['send', firefoxGrants, 'none'], ['check', off, 'later focus'], ['check', off, 'later scroll'],
    ['send', off, 'inactive'],
  ]) await t.test(`${action}, ${result === off ? 'withdrawn' : 'unchanged'} grant, ${movement}`, async subtest => {
    const removed = event(), readback = deferred();
    subtest.after(() => readback.resolve(result));
    let rereading = false;
    const popup = await mountDeliveryPopup(subtest, {
      send: message => deliveryState('UNCONFIRMED', {operationToken: message.operationToken, canCheck: true}),
      check: message => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: message.operationToken,
        canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}}),
    }, {firefoxPermission: {
      async getAll() { return rereading ? readback.promise : firefoxGrants; },
      async request() { assert.fail('recovering keyboard focus cannot request permission'); },
      onRemoved: removed,
    }});
    popup.doc.documentElement.clientHeight = 389;
    const [read, delivery, send, focus, preview] = ['read', 'delivery', 'send', action, 'preview'].map(id => popup.elements.get(id));
    const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    if (action !== 'send') await popup.press('send');
    if (action === 'retry') await popup.press('check');
    read.focus();
    popup.tab();
    if (action === 'retry') popup.tab();
    assert.equal(popup.doc.activeElement, focus);
    if (movement === 'browser clears focus') {
      popup.doc.body = {};
      let hidden = delivery.hidden;
      Object.defineProperty(delivery, 'hidden', {get: () => hidden, set(value) {
        hidden = value;
        if (value && popup.doc.activeElement === focus) popup.doc.activeElement = popup.doc.body;
      }});
    }
    if (movement === 'inactive') {
      popup.doc.focused = false;
      popup.view.dispatchEvent(new Event('blur'));
    }
    rereading = true;
    removed.emit();
    assert.equal(delivery.hidden, true, 'unknown permission keeps delivery unavailable');
    assert.match(feedback.textContent, /Checking Firefox delivery permission/);
    if (movement !== 'inactive') assert.equal(popup.doc.activeElement, read);
    if (movement === 'later focus') pair.focus();
    let previewTop;
    if (movement === 'later scroll') {
      popup.scroll.scrollTop = 67;
      popup.view.dispatchEvent(new Event('scroll'));
      previewTop = preview.getBoundingClientRect().top;
    }
    readback.resolve(result);
    await flush();
    popup.reveal();
    assert.equal(delivery.hidden, result === off);
    assert.match(feedback.textContent, result === off ? /Local delivery is off/ : /Local delivery is allowed/);
    if (movement === 'inactive') assert.equal(popup.doc.activeElement, focus);
    else if (movement === 'later focus') assert.equal(popup.doc.activeElement, pair);
    else {
      assert.equal(popup.doc.activeElement, read);
      if (movement === 'later scroll') {
        assert.equal(preview.getBoundingClientRect().top, previewTop);
        assert.ok(read.getBoundingClientRect().top < 0, 'a newer scroll vetoes the optional reveal');
      }
      else containsAction(read, feedback, 389);
      popup.tab();
      assert.equal(popup.doc.activeElement, result === off ? allow : send);
    }
    assert.deepEqual(popup.calls, ['load', ...(action !== 'send' ? ['send'] : []), ...(action === 'retry' ? ['check'] : [])]);
  });
});

test('passive permission loss preserves earlier deliberate scroll but a fresh Allow Tab can own its fallback', async t => {
  for (const priorFocus of ['Check with later scroll', 'Allow reached after scroll']) await t.test(priorFocus, async subtest => {
    const removed = event(), readback = deferred(), off = {permissions: [], data_collection: []};
    subtest.after(() => readback.resolve(null));
    const focusedAllow = priorFocus === 'Allow reached after scroll';
    let rereading = false;
    const popup = await mountDeliveryPopup(subtest, {
      send: message => deliveryState('UNCONFIRMED', {operationToken: message.operationToken, canCheck: true}),
    }, {readInitially: !focusedAllow, firefoxPermission: {
      async getAll() { return rereading ? readback.promise : focusedAllow ? off : firefoxGrants; },
      async request() { assert.fail('passive grant refresh must not request permission'); },
      onRemoved: removed,
    }});
    const height = focusedAllow ? 315 : 389;
    popup.doc.documentElement.clientHeight = height;
    const [read, check] = ['read', 'check'].map(id => popup.elements.get(id));
    const [allow, feedback] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
    if (!focusedAllow) await popup.press('send');
    read.focus();
    if (!focusedAllow) {
      popup.tab();
      popup.reveal();
    }
    popup.scroll.scrollTop = focusedAllow ? 70 : 90;
    popup.view.dispatchEvent(new Event('scroll'));
    if (focusedAllow) {
      popup.tab();
      popup.reveal();
      containsAction(allow, feedback, height);
    }
    assert.equal(popup.doc.activeElement, focusedAllow ? allow : check);
    assert.ok(read.getBoundingClientRect().top < 0);
    rereading = true;
    removed.emit();
    assert.match(feedback.textContent, /Checking Firefox delivery permission/);
    assert.equal(popup.doc.activeElement, focusedAllow ? allow : read);
    const settledLayoutScroll = popup.scroll.scrollTop;
    popup.reveal();
    assert.equal(popup.scroll.scrollTop, settledLayoutScroll);
    readback.resolve(null);
    await flush();
    popup.reveal();
    assert.equal(popup.doc.activeElement, read);
    assert.match(feedback.textContent, /permission is unavailable/);
    if (focusedAllow) containsAction(read, feedback, height);
    else assert.ok(read.getBoundingClientRect().top < 0, 'later reading scroll still vetoes revealing Read');
    assert.deepEqual(popup.calls, focusedAllow ? ['load'] : ['load', 'send']);
  });
});

test('same-capture predecessor refusal keeps the superseded Check and its guidance visible', async t => {
  const pendingSend = deferred(), pendingCheck = deferred();
  t.after(() => { pendingSend.resolve(); pendingCheck.resolve(); });
  const popup = await mountDeliveryPopup(t, {
    load: () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canSend: true, canCheck: true}),
    async send() {
      await pendingSend.promise;
      return deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, received: true, canCheck: true});
    },
    async check(message) {
      await pendingCheck.promise;
      return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: message.operationToken,
        canCheck: true, canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}});
    },
  }, {firefoxPermission: {
    async getAll() { return firefoxGrants; },
    async request() { assert.fail('presentation cannot request permission'); },
  }});
  const height = 315;
  popup.doc.documentElement.clientHeight = height;
  const [send, check, read, result, retry] = ['send', 'check', 'read', 'delivery-status', 'retry'].map(id => popup.elements.get(id));
  send.focus();
  await popup.press('send');
  read.focus();
  popup.tab();
  assert.equal(popup.doc.activeElement, check);
  const checking = popup.press('check');
  await flush();
  popup.reveal();
  assert.equal(check.getAttribute('aria-disabled'), 'true');
  assert.equal(send.hidden, true);
  containsAction(check, result, height);
  pendingSend.resolve();
  await flush();
  popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  assert.equal(check.getAttribute('aria-disabled'), 'false');
  assert.equal(send.getAttribute('aria-disabled'), 'true');
  assert.match(result.textContent, /Check the previous send/);
  assert.equal(check.getAttribute('data-primary'), 'true');
  containsAction(check, result, height);
  pendingCheck.resolve();
  await checking;
  assert.match(result.textContent, /Check the previous send/);
  assert.equal(retry.hidden, true);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('late predecessor refusal keeps the surviving Check outcome and the Pair outline visible', async t => {
  for (const [control, capture] of [['check', 'newer'], ['pair', 'newer'], ['pair', 'same']]) await t.test(`${control} on the ${capture} capture`, async subtest => {
    const settlement = deferred();
    subtest.after(() => settlement.resolve());
    const popup = await mountDeliveryPopup(subtest, {
      load: () => deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true, canSend: true}),
      async send() {
        await settlement.promise;
        return deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, received: true, canCheck: true});
      },
    }, {firefoxPermission: {
      async getAll() { return firefoxGrants; },
      async request() { assert.fail('presentation cannot request permission'); },
    }});
    popup.doc.documentElement.clientHeight = 389;
    const [send, check, read, preview, title, result] = ['send', 'check', 'read', 'preview', 'title', 'delivery-status'].map(id => popup.elements.get(id));
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    send.focus();
    const sending = popup.press('send');
    read.focus();
    if (capture === 'newer') {
      popup.setTitle('New synthetic source after an earlier Send');
      await popup.press('read');
    }
    await sending;
    popup.tab();
    if (control === 'pair') popup.tab();
    popup.reveal();
    const focused = control === 'check' ? check : pair;
    const feedback = control === 'check' ? result : pair;
    assert.equal(popup.doc.activeElement, focused);
    if (control === 'check') popup.scroll.scrollTop += result.getBoundingClientRect().top;
    else popup.scroll.scrollTop += pair.getBoundingClientRect().bottom + 7 - 389;
    popup.view.dispatchEvent(new Event('scroll'));
    const scrollBefore = popup.scroll.scrollTop;
    containsAction(focused, feedback, 389);
    settlement.resolve();
    await flush();
    popup.reveal();
    assert.equal(popup.doc.activeElement, focused);
    assert.match(result.textContent, /Check the previous send/);
    assert.equal(title.textContent, capture === 'newer' ? 'New synthetic source after an earlier Send' : observation.title);
    assert.deepEqual(popup.calls, ['load', 'send']);
    containsAction(focused, feedback, 389);
    if (control === 'pair') {
      assert.notEqual(popup.scroll.scrollTop, scrollBefore);
      assert.ok(preview.getBoundingClientRect().top >= 389);
    }
  });
});

test('a correlated earlier refusal preserves the selected text node in a newer preview', async t => {
  const pending = deferred(), checks = [];
  t.after(() => pending.resolve());
  const popup = await mountDeliveryPopup(t, {
    load: () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
    async send() {
      await pending.promise;
      return deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, received: true, canCheck: true});
    },
    check(message) {
      checks.push(message.operationToken);
      return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true});
    },
  });
  const [send, read, excerpt, title, result] = ['send', 'read', 'excerpt', 'title', 'delivery-status'].map(id => popup.elements.get(id));
  send.focus(); const settling = popup.press('send');
  read.focus(); popup.setTitle('New synthetic source'); await popup.press('read');
  let attachedText = {data: excerpt.textContent};
  const anchor = {node: attachedText, start: 0, end: 17};
  Object.defineProperty(excerpt, 'textContent', {
    get() { return attachedText.data; },
    set(data) { attachedText = {data}; },
  });
  popup.scroll.scrollTop = 61;
  popup.view.dispatchEvent(new Event('scroll'));
  pending.resolve(); await settling; popup.reveal();
  assert.match(result.textContent, /Check the previous send/);
  assert.equal(title.textContent, 'New synthetic source');
  assert.equal(attachedText, anchor.node, 'the selected text node remains attached');
  assert.equal(attachedText.data.slice(anchor.start, anchor.end), 'Synthetic vacancy');
  assert.equal(popup.doc.activeElement, read);
  assert.equal(popup.scroll.scrollTop, 61);
  await popup.press('check');
  assert.deepEqual(checks, [previousOperation]);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('Firefox describes Read with the visible plain result in both packages', async t => {
  for (const paired of [false, true]) await t.test(paired ? 'paired' : 'preview', async subtest => {
    const popup = await mountDeliveryPopup(subtest, {}, {
      readInitially: false, firefoxPreview: !paired,
      firefoxPermission: paired ? {async getAll() { return firefoxGrants; },
        async request() { assert.fail('Read cannot ask for access'); }} : null,
    });
    const read = popup.elements.get('read'), status = popup.elements.get('status');
    assert.equal(firefoxActionDescription(popup.root, read),
      (paired ? 'Local delivery is allowed. ' : '') + popup.elements.get('read-scope').textContent);
    read.focus();
    const waiting = popup.press('read');
    assert.equal(status.textContent, 'Reading this listing…');
    assert.equal(read.getAttribute('aria-describedby'), 'status');
    assert.equal(status.getAttribute('role'), null);
    assert.equal(status.getAttribute('aria-live'), null);
    await waiting;
    assert.equal(popup.doc.activeElement, read);
    assert.equal(status.textContent, 'Listing ready to review.');
    assert.equal(read.getAttribute('aria-describedby'), 'status');
    assert.equal(status.writes, 2);
    assert.deepEqual(popup.calls, paired ? ['load'] : []);
  });
});

async function startFirefoxCheck(t, previous = false, chromium = false) {
  const wait = deferred(), removed = event(), spoken = [];
  let allowed = true, operation;
  const popup = await mountDeliveryPopup(t, {
    ...(previous && {load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true})}),
    send({operationToken}) { return deliveryState('OCCUPIED_DIFFERENT', {operationToken, canCheck: true}); },
    check({operationToken}) { operation = operationToken; return wait.promise; },
  }, chromium ? {flow: true} : {firefoxPermission: {
    async getAll() { return allowed ? firefoxGrants : {permissions: [], data_collection: []}; },
    async request() { assert.fail('Unexpected permission request'); }, onRemoved: removed,
  }});
  const get = name => popup.elements.get(name);
  const check = get('check'), result = get('delivery-message');
  popup.doc.ariaNotify = text => spoken.push(text);
  if (!previous) { get('send').focus(); await popup.press('send'); }
  check.focus(); popup.reveal();
  assert.deepEqual(spoken, []);
  return {
    popup, check, result, spoken, get,
    revoke() { allowed = false; removed.emit(firefoxGrants); },
    finish(state = 'RECORDED_FOR_THIS_SEND') {
      wait.resolve(deliveryState(state, {operationToken: operation, canCheck: true,
        received: state === 'RECORDED_FOR_THIS_SEND', ...(state === 'VERIFIED_EMPTY_NOT_COMMITTED' &&
          {canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}})}));
    },
  };
}

test('stationary Firefox Check speaks only the current terminal result and describes it on return', async t => {
  for (const previous of [false, true]) for (const state of ['RECORDED_FOR_THIS_SEND', 'UNAVAILABLE',
    'UNCONFIRMED', 'VERIFIED_EMPTY_NOT_COMMITTED']) await t.test((previous ? 'previous ' : 'current ') + state, async subtest => {
    const {popup, check, result, spoken, get, finish} = await startFirefoxCheck(subtest, previous);
    const moves = [];
    popup.doc.addEventListener('focusin', () => moves.push(popup.doc.activeElement));
    const pending = popup.press('check');
    await flush();
    assert.equal(result.textContent, 'Checking review status…');
    assert.equal(check.getAttribute('aria-describedby'), null);
    assert.equal(result.parentElement.getAttribute('aria-live'), null);
    assert.deepEqual(spoken, []);
    finish(state); await pending; popup.reveal();
    const text = result.textContent;
    assert.ok(text && !text.startsWith('Checking'));
    assert.equal(text.includes('Open Browser inbox'), !previous && state === 'RECORDED_FOR_THIS_SEND');
    assert.deepEqual(spoken, [(previous ? 'Previous send. ' : '') + text]);
    assert.deepEqual(moves, []);
    assert.equal(popup.doc.activeElement, check);
    assert.equal(check.getAttribute('aria-describedby'), null);
    assert.equal(result.parentElement.getAttribute('role'), null);
    assert.equal(result.parentElement.getAttribute('aria-live'), null);
    const writes = result.writes;
    get('read').focus(); check.focus(); popup.reveal();
    assert.equal(check.getAttribute('aria-describedby'), (previous ? 'previous-send ' : '') + 'delivery-message');
    assert.equal(result.writes, writes);
    assert.equal(spoken.length, 1);
    assert.deepEqual(popup.calls, previous ? ['load', 'check'] : ['load', 'send', 'check']);
  });
});

test('a passive render during the previous Check cannot speak a shortened description', async t => {
  const {popup, check, result, spoken, get, finish} = await startFirefoxCheck(t, true);
  const pending = popup.press('check'); await flush();
  assert.equal(check.getAttribute('aria-label'), 'Check review status for previous send');
  assert.equal(get('previous-send').hidden, false);
  assert.equal(check.getAttribute('aria-describedby'), null);
  popup.controller.refreshPermission(false); await flush(); popup.reveal();
  assert.equal(check.getAttribute('aria-describedby'), null);
  finish('UNCONFIRMED'); await pending;
  assert.deepEqual(spoken, ['Previous send. ' + result.textContent]);
  popup.controller.refreshPermission(false); await flush(); popup.reveal();
  assert.equal(check.getAttribute('aria-describedby'), null);
  get('read').focus(); check.focus();
  assert.equal(check.getAttribute('aria-describedby'), 'previous-send delivery-message');
  assert.equal(spoken.length, 1);
  assert.deepEqual(popup.calls, ['load', 'check']);
});

test('a fast Check and a later deliberate Check each give one current result', async t => {
  const spoken = [];
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    async getAll() { return firefoxGrants; }, async request() { assert.fail('Unexpected permission request'); },
  }});
  popup.doc.ariaNotify = value => spoken.push(value);
  popup.elements.get('send').focus(); await popup.press('send');
  const check = popup.elements.get('check'), result = popup.elements.get('delivery-message');
  assert.equal(popup.doc.activeElement, check);
  assert.deepEqual(spoken, []);
  for (let count = 1; count <= 2; count++) {
    await popup.press('check'); popup.reveal();
    assert.equal(popup.doc.activeElement, check);
    assert.deepEqual(spoken, Array(count).fill(result.textContent));
    assert.match(result.textContent, /Open Browser inbox/);
  }
  assert.deepEqual(popup.calls, ['load', 'send', 'check', 'check']);
});

test('a timed-out stationary Check conveys uncertainty once and ignores the late grant', async t => {
  const {popup, check, result, spoken, get, finish} = await startFirefoxCheck(t);
  t.mock.timers.enable({apis: ['setTimeout']});
  const pending = popup.press('check'); await flush();
  t.mock.timers.tick(8000);
  await pending;
  assert.match(result.textContent, /Couldn’t confirm/);
  assert.deepEqual(spoken, [result.textContent]);
  finish('VERIFIED_EMPTY_NOT_COMMITTED'); await flush(); popup.reveal();
  assert.equal(get('retry').hidden, true);
  assert.deepEqual(spoken, [result.textContent]);
  assert.equal(popup.doc.activeElement, check);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('returning to a visible popup does not renew the original Check announcement', async t => {
  for (const previous of [false, true]) await t.test(previous ? 'previous send' : 'current send', async subtest => {
    const {popup, check, result, spoken, get, finish} = await startFirefoxCheck(subtest, previous);
    const pending = popup.press('check'); await flush();
    for (const hidden of [true, false]) {
      popup.doc.hidden = hidden;
      popup.doc.dispatchEvent(new Event('visibilitychange'));
    }
    finish(); await pending; popup.reveal();
    assert.equal(popup.doc.activeElement, check);
    assert.deepEqual(spoken, []);
    assert.match(result.textContent, /reached Kareero/);
    get('read').focus(); check.focus();
    assert.equal(check.getAttribute('aria-describedby'), (previous ? 'previous-send ' : '') + 'delivery-message');
    assert.deepEqual(popup.calls, previous ? ['load', 'check'] : ['load', 'send', 'check']);
  });
});

test('a Check started in a hidden popup cannot claim visible ownership on return', async t => {
  const {popup, spoken, finish} = await startFirefoxCheck(t);
  popup.doc.hidden = true;
  const pending = popup.press('check'); await flush();
  popup.doc.hidden = false;
  popup.doc.dispatchEvent(new Event('visibilitychange'));
  finish(); await pending;
  assert.deepEqual(spoken, []);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('a later owner cannot inherit a Firefox Check notification', async t => {
  for (const change of ['ordinary focus', 'keyboard return', 'press', 'selection', 'scroll', 'blur', 'hidden',
    'closed', 'permission loss', 'new capture', 'document change', 'Chromium']) await t.test(change, async subtest => {
    const {popup, check, spoken, get, finish, revoke} = await startFirefoxCheck(subtest, false, change === 'Chromium');
    const pending = popup.press('check'); await flush(); popup.reveal();
    if (change === 'ordinary focus') get('read').focus();
    if (change === 'keyboard return') {
      popup.tab('backward'); assert.notEqual(popup.doc.activeElement, check);
      popup.tab(); assert.equal(popup.doc.activeElement, check);
    }
    if (change === 'press') popup.doc.dispatchEvent(new Event('pointerdown'));
    if (change === 'selection') popup.doc.getSelection = () => ({isCollapsed: false});
    if (change === 'scroll') { popup.scroll.scrollTop += 30; popup.view.dispatchEvent(new Event('scroll')); }
    if (change === 'blur') { popup.doc.focused = false; popup.view.dispatchEvent(new Event('blur')); }
    if (change === 'hidden') popup.doc.hidden = true;
    if (change === 'closed') popup.view.dispatchEvent(new Event('pagehide'));
    if (change === 'permission loss') { revoke(); await flush(); popup.reveal(); }
    if (change === 'new capture') {
      get('read').focus(); popup.setTitle('Another vacancy'); await popup.press('read'); popup.reveal();
    }
    if (change === 'document change') popup.events.updated.emit(5, {status: 'loading'});
    const target = popup.doc.activeElement;
    finish(); await pending; popup.reveal();
    assert.deepEqual(spoken, []);
    assert.equal(popup.doc.activeElement, target);
    assert.deepEqual(popup.calls, ['load', 'send', 'check']);
  });
});

test('a synchronous notification failure preserves a single ordinary Check description', async t => {
  const {popup, result, check, finish} = await startFirefoxCheck(t);
  const attempted = [];
  popup.doc.ariaNotify = text => { attempted.push(text); throw new Error('Unsupported'); };
  const pending = popup.press('check'); await flush();
  finish(); await pending;
  assert.deepEqual(attempted, [result.textContent]);
  assert.equal(check.getAttribute('aria-describedby'), 'delivery-message');
  assert.equal(result.parentElement.getAttribute('aria-live'), null);
  assert.equal(popup.doc.activeElement, check);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('Firefox describes the original Check without repeating or losing its attribution', async t => {
  for (const previous of [false, true]) await t.test(previous ? 'previous send' : 'current send', async subtest => {
    const popup = await mountDeliveryPopup(subtest, {
      ...(previous && {load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true})}),
    }, {firefoxPermission: {async getAll() { return firefoxGrants; },
      async request() { assert.fail('Check cannot ask for access'); }}});
    const node = id => popup.elements.get(id);
    if (!previous) { node('send').focus(); await popup.press('send'); }
    const check = node('check'), result = node('delivery-message');
    check.focus();
    const context = previous ? 'previous-send delivery-message' : 'delivery-message';
    const pending = popup.press('check');
    assert.equal(check.getAttribute('aria-describedby'), context);
    assert.equal(result.getAttribute('role'), null);
    assert.equal(result.getAttribute('aria-live'), null);
    assert.equal(result.parentElement.getAttribute('aria-live'), null);
    assert.equal(result.textContent, 'Checking review status…');
    await pending;
    assert.equal(popup.doc.activeElement, check);
    assert.equal(check.getAttribute('aria-describedby'), context);
    assert.match(result.textContent, /waiting at the last check/);
    assert.equal(result.textContent.includes('Open Browser inbox'), !previous);
    const writes = result.writes;
    node('read').focus();
    check.focus();
    assert.equal(check.getAttribute('aria-describedby'), context);
    assert.equal(result.writes, writes);
    assert.deepEqual(popup.calls, previous ? ['load', 'check'] : ['load', 'send', 'check']);
  });
});

test('leaving a Firefox Check before its reply keeps later focus and ordinary polite feedback', async t => {
  const wait = deferred();
  const popup = await mountDeliveryPopup(t, {check: message => wait.promise.then(() =>
    deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: message.operationToken, received: true, canCheck: true}))},
  {firefoxPermission: {async getAll() { return firefoxGrants; },
    async request() { assert.fail('Check cannot ask for access'); }}});
  const node = id => popup.elements.get(id);
  node('send').focus(); await popup.press('send');
  const pending = popup.press('check');
  await flush();
  node('read').focus();
  const description = node('read').getAttribute('aria-describedby');
  wait.resolve(); await pending;
  assert.equal(popup.doc.activeElement, node('read'));
  assert.equal(node('read').getAttribute('aria-describedby'), description);
  assert.equal(node('delivery-message').parentElement.getAttribute('aria-live'), 'polite');
  assert.match(node('delivery-message').textContent, /reached Kareero/);
  assert.equal(node('check').getAttribute('aria-describedby'), 'delivery-message');
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
});

test('previous Firefox results keep a plain description on first focus and after a delayed reply', async t => {
  const wait = deferred();
  const popup = await mountDeliveryPopup(t, {
    load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true}),
    check: message => wait.promise.then(() => deliveryState('RECORDED_FOR_THIS_SEND', {
      operationToken: message.operationToken, received: true, canCheck: true, currentSlot: {state: 'EMPTY', checkedAt},
    })),
  }, {firefoxPermission: {async getAll() { return firefoxGrants; },
    async request() { assert.fail('Read and Check cannot ask for access'); }}});
  const node = id => popup.elements.get(id);
  const check = node('check'), text = node('delivery-message');
  const returnToCheck = () => {
    check.focus();
    assert.equal(check.getAttribute('aria-label'), 'Check review status for previous send');
    assert.equal(check.getAttribute('aria-describedby'), 'previous-send delivery-message');
    assert.equal(text.getAttribute('role'), null);
    assert.equal(text.getAttribute('aria-live'), null);
    assert.equal(text.parentElement.getAttribute('aria-live'), 'polite');
    assert.deepEqual(text.parentElement.children, [text]);
    assert.equal(node('previous-send').parentElement, node('delivery-status'));
  };
  returnToCheck();
  const pending = popup.press('check');
  await flush();
  assert.equal(text.parentElement.getAttribute('aria-live'), null);
  node('read').focus();
  wait.resolve(); await pending;
  assert.equal(popup.doc.activeElement, node('read'));
  assert.match(text.textContent, /No listing was waiting/);
  const writes = text.writes;
  returnToCheck();
  assert.equal(text.writes, writes);
  assert.deepEqual(popup.calls, ['load', 'check']);
});

test('a hidden Firefox action leaves a polite result after deliberate scrolling', async t => {
  const wait = deferred();
  const popup = await mountDeliveryPopup(t, {
    send: message => wait.promise.then(() => deliveryState('COMMITTED', {
      operationToken: message.operationToken, received: true, canCheck: true,
    })),
  }, {firefoxPermission: {async getAll() { return firefoxGrants; },
    async request() { assert.fail('Send cannot ask for access'); }}});
  const node = id => popup.elements.get(id);
  node('send').focus();
  const sending = popup.press('send');
  await flush();
  popup.scroll.scrollTop = 42;
  popup.view.dispatchEvent(new Event('scroll'));
  wait.resolve(); await sending; popup.reveal();
  assert.equal(popup.scroll.scrollTop, 42);
  assert.equal(node('send').hidden, true);
  assert.equal(popup.doc.activeElement, node('send'));
  assert.equal(node('delivery-message').parentElement.getAttribute('aria-live'), 'polite');
  assert.match(node('delivery-message').textContent, /Open Browser inbox/);
  node('check').focus();
  assert.equal(node('check').getAttribute('aria-describedby'), 'delivery-message');
  assert.deepEqual(popup.calls, ['load', 'send']);
});

test('an incoming Check describes the full Send outcome even when progress is interrupted', async t => {
  for (const timing of ['immediate', 'delayed']) await t.test(timing, async subtest => {
    const wait = deferred();
    const popup = await mountDeliveryPopup(subtest, {
      send({operationToken}) {
        const receipt = deliveryState('COMMITTED', {operationToken, received: true, canCheck: true});
        return timing === 'immediate' ? receipt : wait.promise.then(() => receipt);
      },
    });
    const node = id => popup.elements.get(id);
    const check = node('check'), message = node('delivery-message'), received = [];
    const outcome = 'This send reached Kareero on this device.\nOpen Browser inbox in Kareero.';
    const changes = [];
    let text = message.textContent;
    Object.defineProperty(message, 'textContent', {
      get: () => text,
      set(value) {
        text = value;
        changes.push([value, message.parentElement.getAttribute('aria-live')]);
      },
    });
    popup.doc.addEventListener('focusin', event => {
      if (event.target === check) received.push([check.getAttribute('aria-describedby'), message.textContent]);
    });
    node('send').focus();
    const pending = popup.press('send');
    if (timing === 'delayed') {
      await flush();
      assert.equal(popup.doc.activeElement, node('send'));
      assert.deepEqual(received, []);
      wait.resolve();
    }
    await pending;
    assert.equal(popup.doc.activeElement, check);
    assert.deepEqual(received, [['delivery-message', outcome]]);
    assert.deepEqual(changes, [['Sending this listing to Kareero…', 'polite'], [outcome, null]]);
    assert.equal(message.parentElement.getAttribute('role'), null);
    node('read').focus();
    check.focus();
    assert.deepEqual(received, [['delivery-message', outcome], ['delivery-message', outcome]]);
    assert.equal(changes.length, 2);
    assert.deepEqual(popup.calls, ['load', 'send']);
  });
});

test('the live region alone announces Read progress, including across unrelated updates', async t => {
  for (const path of ['../src/popup.html', '../safari/popup.html']) {
    const html = readFileSync(new URL(path, import.meta.url), 'utf8');
    assert.match(html, /id="read"[^>]*aria-describedby="read-scope"[^>]*>Read this listing</);
    assert.match(html, /id="status"[^>]*role="status"[^>]*aria-live="polite"[^>]*aria-atomic="true"/);
  }
  const popup = await mountDeliveryPopup(t, {}, {readInitially: false});
  const read = popup.elements.get('read'), status = popup.elements.get('status');
  const messages = [];
  const text = Object.getOwnPropertyDescriptor(status, 'textContent');
  Object.defineProperty(status, 'textContent', {...text, set(value) {
    assert.doesNotMatch(read.getAttribute('aria-describedby') ?? '', /\bstatus\b/);
    messages.push(value);
    text.set.call(this, value);
  }});
  read.focus();
  const reading = popup.press('read');
  assert.equal(read.getAttribute('aria-describedby'), 'read-scope');
  await popup.press('read');
  popup.controller.refreshPermission();
  await reading;
  popup.controller.refreshPermission();
  assert.equal(read.getAttribute('aria-describedby'), null);
  assert.deepEqual(messages, ['Reading this listing…', 'Listing ready to review.']);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});

test('the compact Read header keeps its owned focus visible without taking a later reading position', async t => {
  for (const change of ['settle', 'resize', 'fits', 'focus', 'scroll', 'selection', 'blur', 'dispose', 'replacement']) {
    await t.test(change, async subtest => {
      const popup = await mountDeliveryPopup(subtest, {}, {readInitially: false});
      const {doc, view, scroll, elements} = popup;
      const read = elements.get('read');
      const send = elements.get('send');
      doc.documentElement.clientHeight = 228;
      read.focus();
      const initial = read.getBoundingClientRect();
      read.getBoundingClientRect = () => elements.get('preview').hidden ? initial :
        {top: 14 - scroll.scrollTop, bottom: 58 - scroll.scrollTop};
      read.focus = () => assert.fail('retained focus needs no refocus');
      await popup.press('read');
      if (change === 'resize') popup.reveal();
      doc.documentElement.clientHeight = 600;
      scroll.scrollTop = change === 'fits' ? 0 : 82;
      view.dispatchEvent(new Event('resize'));
      if (change === 'focus') send.focus();
      if (change === 'scroll') {
        scroll.scrollTop = 97;
        view.dispatchEvent(new Event('scroll'));
      }
      if (change === 'selection') doc.getSelection = () => ({isCollapsed: false});
      if (change === 'blur') view.dispatchEvent(new Event('blur'));
      if (change === 'dispose') popup.controller.dispose();
      if (change === 'replacement') popup.events.updated.emit(5, {status: 'loading'});
      popup.reveal();
      popup.reveal();
      assert.equal(doc.activeElement, change === 'focus' ? send : read);
      if (['settle', 'resize'].includes(change)) {
        assert.equal(scroll.scrollTop, 9, 'only reveal the missing part of the outline');
        assert.equal(read.getBoundingClientRect().top, 5);
        assert.equal(popup.nextTabTarget(), send);
      } else assert.equal(scroll.scrollTop, change === 'fits' ? 0 : change === 'scroll' ? 97 : 82);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

const replyOrders = ['before read', 'after read', 'after resize', 'after paint'];

async function growWhileReading(popup, finish) {
  const {doc, scroll, view, elements} = popup;
  const read = elements.get('read');
  doc.documentElement.clientHeight = 228;
  await finish('before read');
  scroll.scrollTop = 0;
  read.focus();
  read.getBoundingClientRect = () => elements.get('preview').hidden ? {top: 110, bottom: 154} :
    {top: 14 - scroll.scrollTop, bottom: 58 - scroll.scrollTop};
  await popup.press('read');
  const writes = elements.get('status').writes;
  await finish('after read');
  doc.documentElement.clientHeight = 600;
  scroll.scrollTop = 82;
  view.dispatchEvent(new Event('resize'));
  await finish('after resize');
  popup.reveal();
  await finish('after paint');
  popup.reveal();
  assert.equal(scroll.scrollTop, 9);
  assert.equal(doc.activeElement, read);
  assert.equal(read.getBoundingClientRect().top, 5);
  assert.equal(elements.get('status').writes, writes);
}

test('passive delivery and permission replies preserve only the current Read reveal', async t => {
  for (const reply of ['Chromium delivery', 'Firefox delivery', 'Firefox permission']) {
    for (const order of replyOrders) {
      await t.test(reply + ' ' + order, async subtest => {
        const waiting = deferred();
        const permission = reply === 'Firefox permission';
        const popup = await mountDeliveryPopup(subtest, permission ? {} : {load: () => waiting.promise}, {
          readInitially: false, flow: false, firefoxPermission: reply.startsWith('Firefox') ? {
            getAll: async () => permission ? waiting.promise : firefoxGrants,
            request: () => assert.fail('a passive reply must not request permission'),
          } : null,
        });
        const finish = async stage => {
          if (stage !== order) return;
          waiting.resolve(permission ? firefoxGrants : deliveryState('EMPTY', {canSend: true}));
          await flush(); await flush();
        };
        await growWhileReading(popup, finish);
        assert.equal(popup.elements.get('send').hidden, false);
        assert.deepEqual(popup.calls, ['load']);
      });
    }
  }
});

test('a reply for an earlier listing leaves the new Read in view as the toolbar grows', async t => {
  for (const platform of ['Chromium', 'Firefox']) for (const action of ['send', 'check', 'retry']) {
    for (const order of replyOrders) await t.test(`${platform} ${action} ${order}`, async subtest => {
      const waiting = deferred();
      subtest.after(() => waiting.resolve());
      let token;
      const receipt = () => deliveryState('COMMITTED', {operationToken: token, received: true, canCheck: true});
      const popup = await mountDeliveryPopup(subtest, {
        async send(message) {
          token = message.operationToken;
          if (action === 'send') { await waiting.promise; return receipt(); }
          return deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true});
        },
        async check() {
          if (action === 'check') await waiting.promise;
          return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: token, canCheck: true,
            canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}});
        },
        async retry() { await waiting.promise; return receipt(); },
      }, {flow: false, firefoxPermission: platform === 'Firefox' ? {
        getAll: async () => firefoxGrants, request: () => assert.fail('no permission changes'),
      } : null});
      const calls = ['load'];
      for (const step of ['send', 'check', 'retry']) {
        popup.elements.get(step).focus();
        calls.push(step);
        if (step === action) break;
        await popup.press(step);
        popup.reveal();
      }
      const pending = popup.press(action);
      await flush();
      assert.deepEqual(popup.calls, calls);
      popup.setTitle('A later synthetic listing');
      await growWhileReading(popup, async stage => {
        if (stage === order) { waiting.resolve(); await pending; }
      });
      assert.equal(popup.elements.get('role').textContent, 'A later synthetic listing');
      assert.equal(popup.elements.get('previous-send').hidden, false);
      assert.equal(popup.elements.get('retry').hidden, true, 'an old grant cannot apply to the new Read');
      assert.deepEqual(popup.calls, calls);
    });
  }
});

test('refreshing the same preview cannot revive a cancelled Read reveal', async t => {
  for (const change of ['focus and back', 'wheel', 'pointerdown', 'keydown', 'touchmove', 'send', 'scroll', 'selection', 'blur', 'changed document', 'dispose']) {
    await t.test(change, async subtest => {
      const popup = await mountDeliveryPopup(subtest, {}, {readInitially: false});
      const {doc, scroll, view, elements} = popup;
      const read = elements.get('read');
      read.focus();
      await popup.press('read');
      doc.documentElement.clientHeight = 600;
      scroll.scrollTop = 120;
      view.dispatchEvent(new Event('resize'));
      if (change === 'focus and back') { elements.get('send').focus(); read.focus(); }
      if (['wheel', 'pointerdown', 'keydown', 'touchmove'].includes(change)) doc.dispatchEvent(new Event(change));
      if (change === 'send') await popup.press('send');
      if (change === 'scroll') { scroll.scrollTop = 136; view.dispatchEvent(new Event('scroll')); }
      if (change === 'selection') doc.getSelection = () => ({isCollapsed: false});
      if (change === 'blur') view.dispatchEvent(new Event('blur'));
      if (change === 'changed document') popup.events.updated.emit(5, {status: 'loading'});
      if (change === 'dispose') popup.controller.dispose();
      popup.controller.refreshPermission();
      popup.reveal();
      assert.equal(scroll.scrollTop, change === 'scroll' ? 136 : 120);
      assert.equal(doc.activeElement, read);
      assert.deepEqual(popup.calls, change === 'send' ? ['load', 'send'] : ['load']);
    });
  }
});

test('paired popup descriptions resolve to the changing result separately from its name', async t => {
  for (const mode of ['Chromium', 'Firefox']) await t.test(mode, async subtest => {
    const firefoxPermission = mode === 'Firefox' ? {async getAll() { return firefoxGrants; },
      async request() { assert.fail('result rendering cannot request permission'); }} : null;
    const popup = await mountDeliveryPopup(subtest, {check: message => deliveryState('COMMITTED', {
      operationToken: message.operationToken, received: true, canCheck: true, currentSlot: {state: 'EMPTY', checkedAt},
    })}, {firefoxPermission});
    const [send, check, retry, result] = ['send', 'check', 'retry', 'delivery-status'].map(id => popup.elements.get(id));
    const descriptions = () => [send, check, retry, result].map(node => popup.doc.getElementById(node.getAttribute('aria-describedby')));
    assert.equal(result.getAttribute('aria-label'), 'Delivery result');
    assert.equal(firefoxActionDescription(popup.root, send),
      (firefoxPermission ? 'Local delivery is allowed. ' : '') +
      ['role', 'company', 'origin', 'read-time', 'destination'].map(id => popup.elements.get(id).textContent).join(' '));
    for (const message of descriptions().slice(1)) assert.equal(message?.id, 'delivery-message');
    assert.equal(result.hidden, true);
    send.focus(); await popup.press('send');
    assert.equal(result.hidden, false);
    assert.equal(check.getAttribute('aria-describedby'), 'delivery-message');
    popup.elements.get('read').focus();
    for (const message of descriptions()) assert.equal(message.textContent,
      'This send reached Kareero on this device.\nOpen Browser inbox in Kareero.');
    check.focus();
    await popup.press('check');
    assert.equal(popup.doc.activeElement, check);
    assert.equal(check.getAttribute('aria-describedby'), firefoxPermission ? 'delivery-message' : null);
    popup.elements.get('read').focus();
    for (const message of descriptions()) assert.equal(message.textContent,
      'This send reached Kareero on this device. No listing was waiting at the last check.\nOpen Browser inbox in Kareero.');
    assert.equal(result.getAttribute('aria-label'), 'Delivery result');
    assert.deepEqual(popup.calls, ['load', 'send', 'check']);
  });
});

test('one live result owns Check progress and settlement while the invoking button stays focused', async t => {
  for (const previous of [false, true]) await t.test(previous ? 'previous send' : 'current send', async subtest => {
    const reply = deferred();
    let operation;
    const popup = await mountDeliveryPopup(subtest, {
      ...(previous && {load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true})}),
      check({operationToken}) { operation = operationToken; return reply.promise; },
    });
    const node = id => popup.elements.get(id);
    const check = node('check'), status = node('delivery-status'), message = node('delivery-message');
    if (!previous) { node('send').focus(); await popup.press('send'); }
    node('read').focus();
    check.focus();
    const context = previous ? 'previous-send ' : '';
    assert.equal(check.getAttribute('aria-describedby'), context + 'delivery-message');
    const announcements = [];
    let text = message.textContent;
    Object.defineProperty(message, 'textContent', {
      get: () => text,
      set(value) {
        text = value;
        announcements.push([text, check.getAttribute('aria-describedby'), popup.doc.activeElement === check]);
      },
    });
    const pending = popup.press('check');
    await flush();
    assert.equal(status.hidden, false);
    assert.equal(status.getAttribute('aria-label'), 'Delivery result');
    assert.equal(status.getAttribute('aria-describedby'), 'delivery-message');
    assert.equal(status.getAttribute('role'), 'group');
    assert.equal(status.getAttribute('aria-live'), null);
    const announcement = message.parentElement;
    assert.equal(announcement.getAttribute('role'), 'status');
    assert.equal(announcement.getAttribute('aria-live'), 'polite');
    assert.equal(announcement.getAttribute('aria-atomic'), 'true');
    assert.equal(announcement.parentElement, status);
    assert.deepEqual(announcement.children, [message]);
    assert.equal(message.children.length, 0);
    assert.equal(check.getAttribute('aria-disabled'), 'true');
    assert.deepEqual(announcements, [['Checking review status…', previous ? 'previous-send' : null, true]]);
    reply.resolve(deliveryState('RECORDED_FOR_THIS_SEND', {
      operationToken: operation, received: true, canCheck: true, currentSlot: {state: 'MATCHING_CURRENT', checkedAt},
    }));
    await pending;
    assert.equal(popup.doc.activeElement, check);
    assert.equal(announcements.length, 2);
    assert.match(text, /reached Kareero.*waiting at the last check/);
    if (previous) assert.doesNotMatch(text, /Open Browser inbox/);
    else assert.match(text, /\nOpen Browser inbox in Kareero\.$/);
    assert.deepEqual(announcements[1], [text, previous ? 'previous-send' : null, true]);
    assert.equal(check.getAttribute('aria-describedby'), previous ? 'previous-send' : null);
    assert.equal(check.getAttribute('aria-label'), previous ? 'Check review status for previous send' : 'Check review status');
    node('read').focus();
    assert.equal(check.getAttribute('aria-describedby'), context + 'delivery-message');
    check.focus();
    assert.equal(check.getAttribute('aria-describedby'), context + 'delivery-message');
    assert.equal(announcements.length, 2);
    assert.deepEqual(popup.calls, previous ? ['load', 'check'] : ['load', 'send', 'check']);
  });
});

test('Retry only becomes available after Check and settles on the next action without clipping', async t => {
  let token;
  const popup = await mountDeliveryPopup(t, {
    send(message) {
      token = message.operationToken;
      return deliveryState('UNCONFIRMED', {operationToken: token, canCheck: true});
    },
    check() {
      return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken: token, canCheck: true,
        canRetry: true, retryToken, currentSlot: {state: 'EMPTY', checkedAt}});
    },
    retry(message) {
      assert.equal(message.retryToken, retryToken);
      return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: token, received: true, canCheck: true});
    },
  });
  popup.boxes.retry = [178, 222];
  popup.elements.get('send').focus();
  await popup.press('send'); popup.reveal();
  assert.equal(popup.elements.get('retry').hidden, true);
  await popup.press('check'); popup.reveal();
  assert.equal(popup.elements.get('retry').hidden, false);
  const retry = popup.elements.get('retry');
  retry.focus();
  assert.equal(retry.getAttribute('aria-describedby'), 'delivery-message');
  popup.boxes.check = [211, 255];
  const pendingRetry = popup.press('retry');
  assert.equal(retry.getAttribute('aria-describedby'), null);
  assert.equal(popup.elements.get('delivery-message').textContent, 'Retrying this send…');
  await pendingRetry; popup.reveal();
  assert.equal(popup.doc.activeElement, popup.elements.get('check'));
  assert.equal(popup.elements.get('check').getAttribute('aria-describedby'), 'delivery-message');
  assert.equal(popup.elements.get('delivery-announcement').getAttribute('aria-live'), null);
  popup.elements.get('read').focus();
  assert.equal(popup.elements.get('check').getAttribute('aria-describedby'), 'delivery-message');
  assert.equal(retry.getAttribute('aria-describedby'), 'delivery-message');
  assert.equal(popup.scroll.scrollTop, 60);
  assert.deepEqual(popup.calls, ['load', 'send', 'check', 'retry']);
});

test('a previous-check refusal repairs disabled Send only for the same reviewed capture', async t => {
  for (const readAgain of [false, true]) await t.test(readAgain ? 'later Read' : 'same capture', async subtest => {
    const pending = deferred(), checks = [];
    subtest.after(() => pending.resolve());
    const popup = await mountDeliveryPopup(subtest, {
      load: () => deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true}),
      async send() {
        await pending.promise;
        return deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, received: true, canCheck: true});
      },
      check(message) {
        checks.push(message.operationToken);
        return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken: previousOperation, received: true, canCheck: true});
      },
    });
    const [send, check, read, result, preview, title] = ['send', 'check', 'read', 'delivery-status', 'preview', 'title'].map(id => popup.elements.get(id));
    send.focus();
    const settling = popup.press('send'); popup.reveal();
    assert.equal(popup.doc.activeElement, send);
    assert.equal(send.getAttribute('aria-disabled'), 'true');
    if (readAgain) {
      read.focus();
      popup.setTitle('Another synthetic reviewed listing');
      await popup.press('read');
    }
    pending.resolve(); await settling; popup.reveal();
    assert.equal(preview.hidden, false);
    assert.equal(title.textContent, readAgain ? 'Another synthetic reviewed listing' : observation.title);
    assert.equal(send.hidden, false);
    assert.equal(send.getAttribute('aria-disabled'), 'true');
    assert.equal(send.getAttribute('aria-describedby'), 'role company origin read-time destination delivery-message');
    assert.equal(check.hidden, false);
    assert.equal(check.getAttribute('aria-disabled'), 'false');
    assert.equal(popup.doc.activeElement?.id, readAgain ? read.id : check.id);
    if (readAgain) assert.equal(popup.scroll.scrollTop, 0);
    else containsAction(check, result, 200);
    await popup.press('send');
    assert.match(result.textContent, /Check the previous send/);
    await popup.press('check');
    assert.deepEqual(checks, [previousOperation]);
    assert.deepEqual(popup.calls, ['load', 'send', 'check']);
  });
});

test('a late predecessor refusal preserves the focused Check control and preview', async t => {
  const f = setup(), elements = new Map(), messages = [];
  let loaded, sendReply, checkReply, checks = 0;
  const loadedPromise = new Promise(resolve => { loaded = resolve; });
  f.api.runtime = {
    getManifest: () => ({permissions: ['nativeMessaging'], background: {service_worker: 'listing-delivery-background.mjs'}}),
    sendMessage: (message, callback) => {
      messages.push(message.action);
      if (message.action === 'load') { callback(deliveryState('BUSY_REFUSED', {operationToken: previousOperation, canCheck: true, canSend: true})); loaded(); }
      else if (message.action === 'send') sendReply = callback;
      else if (++checks === 1) checkReply = callback;
      else callback(deliveryState('UNCONFIRMED', {operationToken: message.operationToken, canCheck: true}));
    },
  };
  f.api.scripting.executeScript = async request => [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation: {...observation, observedAt: request.args[1]}} : true}];
  const doc = {activeElement: null, getElementById: id => elements.get(id), defaultView: {addEventListener() {}}};
  for (const id of ['read', 'status', 'preview', 'title', 'employer', 'source', 'url', 'time', 'excerpt', 'delivery', 'delivery-status', 'delivery-message', 'send', 'check', 'retry']) elements.set(id, {textContent:'',hidden:false,attributes:{},handlers:{},setAttribute(k,v) {this.attributes[k]=v;},addEventListener(k,fn) {this.handlers[k]=fn;},focus() {doc.activeElement=this;}});
  mockPopupTransport(t, f.api.runtime);
  const controller = mountPopup(doc, f.api); await loadedPromise; await flush(); await controller.read(); await controller.send();
  elements.get('check').focus(); const pendingCheck = controller.check(); await flush();
  sendReply(deliveryState('PREVIOUS_CHECK_REQUIRED', {operationToken: previousOperation, canCheck: true})); await flush();
  assert.equal(doc.activeElement, elements.get('check')); assert.equal(elements.get('preview').hidden, false); assert.equal(elements.get('title').textContent, observation.title);
  checkReply(deliveryState('UNCONFIRMED', {operationToken: operationId, canCheck: true})); await pendingCheck;
  await controller.check(); assert.deepEqual(messages, ['load', 'send', 'check', 'check']); controller.dispose();
});

test('Chromium popup loads metadata only and accepts delivery only from a trusted activation', async t => {
  const f = setup(), elements = new Map(), messages = [];
  let loaded; const loadedPromise = new Promise(resolve => { loaded = resolve; });
  f.api.runtime = {
    getManifest: () => ({permissions: ['nativeMessaging'], background: {service_worker: 'listing-delivery-background.mjs'}}),
    sendMessage: (message, callback) => { messages.push(message); if (message.action === 'load') { callback(deliveryState('EMPTY', {canSend: true})); loaded(); } else callback(deliveryState('UNCONFIRMED', {canCheck: true, operationToken: message.operationToken})); },
  };
  f.api.scripting.executeScript = async request => [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation: {...observation, observedAt: request.args[1]}} : true}];
  for (const id of ['read', 'status', 'preview', 'title', 'employer', 'source', 'url', 'time', 'excerpt', 'delivery', 'delivery-status', 'delivery-message', 'send', 'check', 'retry']) elements.set(id, {textContent: '', hidden: false, attributes: {}, handlers: {}, setAttribute(k,v) {this.attributes[k]=v;}, addEventListener(k,fn) {this.handlers[k]=fn;}});
  const doc = {getElementById: id => elements.get(id), defaultView: {addEventListener() {}}};
  mockPopupTransport(t, f.api.runtime);
  const controller = mountPopup(doc, f.api);
  await Promise.race([loadedPromise, new Promise((_,reject) => setTimeout(() => reject(new Error('Delivery client did not load')), 1000))]); await flush();
  assert.deepEqual(messages.map(message => message.action), ['load']); assert.equal(f.calls.length, 0); assert.equal(elements.get('send').hidden, true);
  await elements.get('read').handlers.click({isTrusted: true}); assert.equal(elements.get('send').hidden, false);
  await elements.get('send').handlers.click({isTrusted: false}); assert.deepEqual(messages.map(message => message.action), ['load']);
  await elements.get('send').handlers.click({isTrusted: true}); assert.deepEqual(messages.map(message => message.action), ['load', 'send']);
  assert.deepEqual(messages[1].capture.binding, {tabId: 5, windowId: 7, documentId: 'document-a'}); controller.dispose();
});

test('Firefox without the exact Chromium delivery marker retains Read with no delivery message', async () => {
  const f = setup(), elements = new Map(), messages = [];
  f.api.runtime = {getManifest: () => ({permissions: ['nativeMessaging'], background: {scripts: ['listing-delivery-background.mjs']}}), sendMessage: (...args) => messages.push(args)};
  f.api.scripting.executeScript = async request => [{frameId: 0, documentId: 'document-a', result: request.args ? {kind: 'preview', observation: {...observation, observedAt: request.args[1]}} : true}];
  for (const id of ['read', 'status', 'preview', 'title', 'employer', 'source', 'url', 'time', 'excerpt', 'delivery', 'delivery-status', 'delivery-message', 'send', 'check', 'retry']) elements.set(id, {textContent: '', hidden: false, attributes: {}, handlers: {}, setAttribute(k,v) {this.attributes[k]=v;}, addEventListener(k,fn) {this.handlers[k]=fn;}});
  elements.set('read-again', {hidden: true, addEventListener() {}});
  const doc = {getElementById: id => elements.get(id), defaultView: {addEventListener() {}}};
  const controller = mountPopup(doc, f.api); await flush(); assert.deepEqual(messages, []); assert.equal(elements.get('delivery').hidden, true);
  await elements.get('read').handlers.click({isTrusted: true}); assert.equal(elements.get('preview').hidden, false);
  assert.equal(elements.get('read-again').hidden, true); assert.deepEqual(messages, []); controller.dispose();
});

test('malformed delivery state and missing capability cannot enable a send', async () => {
  const d = deliveryFixture({load: async () => deliveryState('COMMITTED', {received: false, canSend: true})});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); assert.equal(f.states.at(-1).delivery.send, false);
  await f.controller.send(); assert.equal(d.calls.some(([name]) => name === 'send'), false); f.controller.dispose();
});

test('Read puts one current identity before the delivery decision and clears it on change', async t => {
  const popup = await mountDeliveryPopup(t, {}, {readInitially: false});
  const node = key => popup.elements.get(key);
  assert.deepEqual(popup.reads, []);
  assert.equal(node('identity').hidden, true);
  assert.equal(node('destination').hidden, true);
  assert.equal(node('read-scope').hidden, false);
  const title = 'Research Associate, Materials';
  const employer = 'Linden Field Lab';
  const excerpt = 'Inspect <code>text</code> ' + 'M'.repeat(950);
  popup.setListing({title, employer, excerpt});
  await popup.press('read');
  assert.equal(popup.reads.length, 1);
  assert.equal(node('identity').hidden, false);
  assert.equal(node('role').textContent, title);
  assert.equal(node('company').textContent, employer);
  assert.match(node('origin').textContent, /Odoo.*1/);
  assert.match(node('read-time').textContent, /UTC/);
  assert.equal(node('read-time').getAttribute('datetime'), popup.reads[0]);
  assert.equal(node('excerpt').textContent, excerpt);
  assert.equal(node('destination').hidden, false);
  const order = popup.root.children.map(n => n.id);
  assert.ok(order.indexOf('identity') < order.indexOf('delivery'));
  assert.ok(order.indexOf('delivery') < order.indexOf('preview'));
  popup.setListing({title, employer: null, excerpt: null});
  await popup.press('read');
  assert.equal(node('role').textContent, title);
  assert.match(node('company').textContent, /Employer not identified/);
  assert.match(node('excerpt').textContent, /No excerpt|Excerpt unavailable/);
  assert.equal(node('read-time').getAttribute('datetime'), popup.reads[1]);
  popup.events.updated.emit(5, {status: 'loading'});
  assert.equal(node('identity').hidden, true);
  assert.equal(node('read-time').getAttribute('datetime'), null);
  assert.equal(node('destination').hidden, true);
  assert.equal(node('send').hidden, true);
  assert.match(node('status').textContent, /read it again/i);
  assert.deepEqual(popup.calls, ['load']);
});

test('the shortened cue never alters the full observation or the reviewed payload', async t => {
  const title = '<em>' + '𝕎'.repeat(98), employer = 'M'.repeat(200), excerpt = '<b>Inert text</b>';
  const popup = await mountDeliveryPopup(t, {send({capture, operationToken}) {
    assert.equal(capture.observation.title, title);
    assert.equal(capture.observation.employer, employer);
    assert.equal(capture.observation.excerpt, excerpt);
    return deliveryState('COMMITTED', {operationToken, received: true, canCheck: true});
  }}, {readInitially: false});
  popup.setListing({title, employer, excerpt});
  await popup.press('read');
  for (const [field, cue, value] of [['title', 'role', title], ['employer', 'company', employer]]) {
    const short = popup.elements.get(cue).textContent;
    assert.ok(short.endsWith('…') && value.startsWith(short.slice(0, -1)));
    assert.doesNotMatch(short, /[\ud800-\udfff]…$/u);
    assert.equal(popup.elements.get('full-' + field).hidden, false);
    assert.equal(popup.elements.get(field).textContent, value);
  }
  await popup.press('send');
  assert.deepEqual(popup.calls, ['load', 'send']);
  assert.match(popup.elements.get('delivery-message').textContent, /\nOpen Browser inbox in Kareero\.$/);
});

test('permission loss invalidates both an available Retry and a delayed pre-removal grant', async t => {
  for (const delayed of [false, true]) await t.test(delayed ? 'Check in flight' : 'Retry available', async subtest => {
    let grants = firefoxGrants, original;
    const onRemoved = event(), onAdded = event(), pending = deferred();
    const permissions = {getAll: async () => grants, onRemoved, onAdded, request: () => assert.fail('implicit request')};
    const popup = await mountDeliveryPopup(subtest, {
      send({operationToken}) {
        original = operationToken;
        return deliveryState('OCCUPIED_DIFFERENT', {canCheck: true, operationToken});
      },
      async check({operationToken}) {
        assert.equal(operationToken, original);
        if (delayed) await pending.promise;
        return deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {operationToken, canCheck: true, canRetry: true,
          retryToken, currentSlot: {state: 'EMPTY', checkedAt}});
      },
    }, {firefoxPermission: permissions});
    const {elements, press, calls} = popup;
    await press('send');
    const checking = press('check');
    if (delayed) await flush();
    else { await checking; assert.equal(elements.get('retry').hidden, false); }
    grants = {permissions: [], data_collection: []};
    onRemoved.emit();
    await flush();
    grants = firefoxGrants;
    onAdded.emit();
    await flush();
    pending.resolve();
    await checking;
    assert.equal(elements.get('retry').hidden, true);
    assert.equal(elements.get('check').hidden, false);
    await press('retry');
    assert.deepEqual(calls, ['load', 'send', 'check']);
    await press('check');
    assert.equal(elements.get('retry').hidden, false);
    assert.deepEqual(calls, ['load', 'send', 'check', 'check']);
  });
});

test('the current read, the only checkable attempt and an earlier receipt have distinct owners', async t => {
  for (const committed of [false, true]) await t.test(committed ? 'confirmed and empty' : 'uncommitted and empty', async subtest => {
    const tokens = [];
    const popup = await mountDeliveryPopup(subtest, {
      load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true, priorReceived: true}),
      check({operationToken}) {
        tokens.push(operationToken);
        return deliveryState(committed ? 'RECORDED_FOR_THIS_SEND' : 'VERIFIED_EMPTY_NOT_COMMITTED', {
          operationToken, received: committed, priorReceived: true, canCheck: true, canSend: committed,
          currentSlot: {state: 'EMPTY', checkedAt}, canRetry: !committed, retryToken: committed ? null : retryToken,
        });
      },
    });
    const node = id => popup.elements.get(id);
    assert.equal(node('role').textContent, observation.title);
    assert.equal(node('read-time').getAttribute('datetime'), popup.reads[0]);
    assert.equal(node('previous-send').hidden, false);
    assert.equal(node('earlier-receipt').hidden, false);
    assert.match(node('check').getAttribute('aria-label'), /Check review status.*previous send/i);
    assert.match(node('delivery-message').textContent, /confirm the previous send.*[Cc]heck.*before sending this listing/);
    assert.equal(node('check').getAttribute('data-primary'), 'true');
    assert.equal(node('send').hidden, true);
    await popup.press('check');
    assert.equal(node('send').hidden, !committed);
    if (committed) {
      assert.equal(node('send').getAttribute('aria-describedby'), 'role company origin read-time destination');
      assert.ok(node('delivery').children.indexOf(node('send')) < node('delivery').children.indexOf(node('delivery-status')));
    } else {
      assert.match(node('delivery-message').textContent, /not recorded.*last check.*can’t retry.*this preview/i);
      assert.doesNotMatch(node('delivery-message').textContent, /before sending/);
    }
    assert.equal(node('retry').hidden, true);
    assert.equal(node('check').getAttribute('aria-describedby'), 'previous-send delivery-message');
    assert.equal(node('previous-send').hidden, false);
    assert.equal(node('read-time').getAttribute('datetime'), popup.reads[0]);
    assert.deepEqual(tokens, [previousOperation]);
    assert.deepEqual(popup.calls, ['load', 'check']);
  });
});

const certified = (extra = {}) => deliveryState('VERIFIED_EMPTY_NOT_COMMITTED', {
  canCheck: true, canSend: true, currentSlot: {state: 'EMPTY', checkedAt}, ...extra,
});
const notRecordedText = 'This send was not recorded and no listing was waiting at the last check.';

test('a send verified as not recorded asks for a reading, then offers Send for it', async () => {
  const d = deliveryFixture({load: async () => deliveryState('UNCONFIRMED', {canCheck: true}), check: async () => certified()});
  const f = setup({delivery: d.client}); await flush();
  await f.controller.check();
  assert.equal(f.states.at(-1).delivery.message, `Previous send: ${notRecordedText} Read a listing to start a new send.`);
  assert.equal(f.states.at(-1).delivery.send, false);
  assert.equal(f.states.at(-1).delivery.retry, false);
  await f.controller.read();
  assert.equal(f.states.at(-1).delivery.message, `Previous send: ${notRecordedText} You can send this listing.`);
  assert.equal(f.states.at(-1).delivery.send, true);
  assert.equal(f.states.at(-1).delivery.retry, false);
  f.controller.dispose();
});

test('a send verified as not recorded offers only Retry for its own preview, then asks for a new reading', async () => {
  const d = deliveryFixture({check: async token => certified({operationToken: token, canRetry: true, retryToken})});
  const f = setup({delivery: d.client}); await flush(); await f.controller.read();
  await f.controller.send(); await f.controller.check();
  assert.equal(f.states.at(-1).delivery.message, notRecordedText);
  assert.equal(f.states.at(-1).delivery.retry, true);
  assert.equal(f.states.at(-1).delivery.send, false);
  f.events.updated.emit(tab.id, {status: 'loading'});
  assert.equal(f.states.at(-1).delivery.message, `Previous send: ${notRecordedText} Read a listing to start a new send.`);
  assert.equal(f.states.at(-1).delivery.retry, false);
  assert.equal(f.states.at(-1).delivery.send, false);
  f.controller.dispose();
});

test('a waiting listing says the checked send was not saved and what to do', async () => {
  for (const [outcome, text] of [
    ['OCCUPIED_DIFFERENT', 'A listing was waiting in Kareero when this send was checked, so this one was not saved. Review the Browser inbox in Kareero, then check again.'],
    ['IDENTICAL_ALREADY_WAITING', 'A matching listing was waiting in Kareero when this send was checked. Review the Browser inbox in Kareero, then check again.'],
  ]) {
    const d = deliveryFixture({check: async token => deliveryState(outcome, {canCheck: true, operationToken: token,
      currentSlot: {state: 'OTHER', checkedAt}})});
    const f = setup({delivery: d.client}); await flush(); await f.controller.read();
    await f.controller.send(); await f.controller.check();
    assert.equal(f.states.at(-1).delivery.message, text);
    assert.equal(f.states.at(-1).delivery.send, false);
    assert.equal(f.states.at(-1).delivery.retry, false);
    f.controller.dispose();
  }
});

test('a Check that cannot settle a send says to check again and how to go on if that stays', async () => {
  const advice = 'Check again. If this stays, update Kareero and pair this browser again.';
  const d = deliveryFixture();
  const f = setup({delivery: d.client}); await flush(); await f.controller.read(); await f.controller.send();
  assert.equal(f.states.at(-1).delivery.message, 'Couldn’t confirm this send. Check Kareero before trying again.');
  await f.controller.check();
  assert.equal(f.states.at(-1).delivery.message, `Couldn’t confirm this send. ${advice}`);
  assert.equal(f.states.at(-1).delivery.check, true);
  f.events.updated.emit(tab.id, {status: 'loading'}); await f.controller.read();
  assert.equal(f.states.at(-1).delivery.message, `Previous send: Couldn’t confirm the previous send. ${advice}`);
  f.controller.dispose();
});

test('a send held back because the page changed asks for a Check after the new reading', async () => {
  let sends = 0;
  const d = deliveryFixture({
    load: async () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true}),
    check: async () => certified({operationToken: previousOperation}),
    send: async () => { sends++; return deliveryState('STALE_PREVIEW', {operationToken: previousOperation, canCheck: true}); },
  });
  const f = setup({delivery: d.client}); await flush();
  await f.controller.check(); await f.controller.read(); await f.controller.send();
  assert.equal(f.states.at(-1).delivery.message, 'Previous send: This preview couldn’t be sent. Read the listing again before trying.');
  await f.controller.read();
  assert.equal(f.states.at(-1).delivery.message, 'Check the previous send before sending this listing.');
  assert.equal(f.states.at(-1).delivery.previous, true);
  assert.equal(f.states.at(-1).delivery.send, false);
  assert.equal(f.states.at(-1).delivery.retry, false);
  assert.equal(f.states.at(-1).delivery.check, true);
  await f.controller.send(); assert.equal(sends, 1);
  await f.controller.check();
  assert.equal(f.states.at(-1).delivery.send, true);
  f.controller.dispose();
});

test('a Check that cannot see the inbox after a receipt says to check again and how to go on if that stays', async () => {
  const held = {operationToken: previousOperation, received: true, canCheck: true};
  const d = deliveryFixture({
    load: async () => deliveryState('RECORDED_FOR_THIS_SEND', held),
    check: async () => deliveryState('RECORDED_FOR_THIS_SEND', {...held, currentSlot: {state: 'UNKNOWN', checkedAt: null}}),
  });
  const f = setup({delivery: d.client}); await flush(); await f.controller.read();
  assert.equal(f.states.at(-1).delivery.message, 'Previous send: This send reached Kareero. Check the previous send before sending this listing.');
  await f.controller.check();
  assert.equal(f.states.at(-1).delivery.message, 'Previous send: This send reached Kareero on this device. We can’t confirm whether a listing is waiting for review right now. Check again. If this stays, update Kareero and pair this browser again.');
  assert.equal(f.states.at(-1).delivery.send, false);
  assert.equal(f.states.at(-1).delivery.check, true);
  f.controller.dispose();
});

test('reading after a send was not recorded changes the spoken result once', async t => {
  for (const [name, retry, pageChanged] of [
    ['Retry not offered', false, true], ['Retry offered', true, false], ['Retry withdrawn by a page change', true, true],
  ]) await t.test(name, async subtest => {
    const popup = await mountDeliveryPopup(subtest, {
      load: () => deliveryState('EMPTY', {canSend: true}),
      send: ({operationToken}) => deliveryState('UNCONFIRMED', {operationToken, canCheck: true}),
      check: ({operationToken}) => certified({operationToken, ...(retry && {canRetry: true, retryToken})}),
    });
    const message = popup.elements.get('delivery-message');
    await popup.press('send'); await popup.press('check');
    if (pageChanged) {
      popup.setDocument('document-b'); popup.events.updated.emit(5, {status: 'loading'});
      assert.equal(message.textContent, `${notRecordedText} Read a listing to start a new send.`);
    } else assert.equal(message.textContent, notRecordedText);
    const texts = [];
    const text = Object.getOwnPropertyDescriptor(message, 'textContent');
    Object.defineProperty(message, 'textContent', {...text, set(value) { texts.push(value); text.set.call(this, value); }});
    await popup.press('read');
    const changes = texts.filter((value, index) => value !== texts[index - 1]);
    assert.deepEqual(changes, [`${notRecordedText} You can send this listing.`]);
    assert.equal(popup.elements.get('previous-send').hidden, false);
  });
});

test('checking a send that was not recorded keeps Check focused and says the result once', async t => {
  for (const firefox of [false, true]) await t.test(firefox ? 'Firefox' : 'Chromium', async subtest => {
    const popup = await mountDeliveryPopup(subtest, {
      load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true}),
      check: ({operationToken}) => certified({operationToken}),
    }, firefox ? {firefoxPermission: {getAll: async () => firefoxGrants, request: () => assert.fail('Check requested permission'),
      onRemoved: event(), onAdded: event()}} : {});
    const [check, send, retry, message] = ['check', 'send', 'retry', 'delivery-message'].map(id => popup.elements.get(id));
    const notices = [], texts = [];
    popup.doc.ariaNotify = text => notices.push(text);
    const text = Object.getOwnPropertyDescriptor(message, 'textContent');
    Object.defineProperty(message, 'textContent', {...text, set(value) { texts.push(value); text.set.call(this, value); }});
    check.focus(); await popup.press('check'); popup.reveal();
    const expected = `${notRecordedText} You can send this listing.`;
    assert.equal(message.textContent, expected);
    assert.equal(popup.elements.get('previous-send').hidden, false);
    assert.deepEqual(texts.filter(value => value === expected), [expected]);
    assert.deepEqual(notices, firefox ? [`Previous send. ${expected}`] : []);
    assert.equal(popup.doc.activeElement, check);
    assert.equal(send.hidden, false);
    assert.equal(retry.hidden, true);
    assert.equal(popup.nextTabTarget('backward'), send);
  });
});

test('the smaller visual viewport includes the whole delivery result and its owned focus', async t => {
  const popup = await mountDeliveryPopup(t);
  const {boxes, doc, view, elements, scroll} = popup;
  doc.documentElement.clientHeight = 600;
  view.visualViewport.height = 389;
  boxes.check = [379, 423];
  boxes['delivery-status'] = [292, 368];
  elements.get('send').focus();
  await popup.press('send');
  popup.reveal();
  assert.equal(scroll.scrollTop, 39);
  containsAction(elements.get('check'), elements.get('delivery-status'), 389);
  assert.match(elements.get('delivery-message').textContent, /\nOpen Browser inbox in Kareero\.$/);
  const result = elements.get('delivery-message');
  const writes = result.writes;
  const readWrites = elements.get('status').writes;
  popup.controller.refreshPermission();
  assert.equal(result.writes, writes, 'an unchanged receipt should not announce again');
  assert.equal(elements.get('status').writes, readWrites, 'keep read feedback stable');
  popup.tab('backward');
  popup.tab();
  popup.reveal();
  view.visualViewport.height = 369;
  view.visualViewport.dispatchEvent(new Event('resize'));
  popup.reveal();
  assert.equal(scroll.scrollTop, 59);
  containsAction(elements.get('check'), elements.get('delivery-status'), 369);
  scroll.scrollTop = 64;
  view.dispatchEvent(new Event('scroll'));
  popup.controller.dispose();
  view.dispatchEvent(new Event('resize'));
  view.visualViewport.height = 320;
  view.visualViewport.dispatchEvent(new Event('resize'));
  popup.reveal();
  assert.equal(scroll.scrollTop, 64);
});

async function mountEarlierKeyboardReturn(t, {direction = 'forward', firefox = true, holdSettlement = false} = {}) {
  const held = deferred();
  t.after(() => held.resolve());
  const popup = await mountDeliveryPopup(t, {
    load: () => deliveryState('UNCONFIRMED', {operationToken: previousOperation, canCheck: true, priorReceived: true}),
    check: async ({operationToken}) => {
      assert.equal(operationToken, previousOperation);
      await held.promise;
      return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken, received: true, canCheck: true, priorReceived: true});
    },
  }, {flow: false, firefoxPermission: firefox ? {
    async getAll() { return firefoxGrants; },
    async request() { assert.fail('keyboard travel cannot request permission'); },
  } : null});
  const {doc, view, boxes, scroll, elements} = popup;
  doc.documentElement.clientHeight = view.visualViewport.height = 389;
  Object.assign(boxes, {check: [357.52, 401.52], 'delivery-status': [240, 351], company: [151, 176], read: [14, 58]});
  const [read, check, status, company, previous, earlier] = ['read', 'check', 'delivery-status', 'company', 'previous-send', 'earlier-receipt'].map(id => elements.get(id));
  check.focus();
  const pending = popup.press('check'); await flush(); popup.reveal();
  scroll.scrollTop = 132; popup.dispatch('wheel', {isTrusted: true}); view.dispatchEvent(new Event('scroll'));
  const employerTop = company.getBoundingClientRect().top;
  const settle = async () => { held.resolve(); await pending; popup.reveal(); };
  if (!holdSettlement) {
    await settle();
    assert.equal(company.getBoundingClientRect().top, employerTop);
    assert.equal(scroll.scrollTop, 132);
  }
  assert.equal(previous.hidden, false);
  assert.equal(earlier.hidden, false);
  if (direction === 'forward') {
    popup.tab('backward');
    assert.equal(doc.activeElement, read);
  } else {
    popup.tab();
    assert.equal(doc.activeElement.textContent, 'Pair with the desktop');
  }
  scroll.scrollTop = 0; view.dispatchEvent(new Event('scroll')); popup.reveal();
  assert.equal(popup.nextTabTarget(direction), check);
  const message = elements.get('delivery-message');
  const release = (properties = {}) => popup.dispatch('keyup', {
    key: 'Tab', code: 'Tab', location: 0, shiftKey: false, target: check, isTrusted: true, ...properties,
  });
  return {popup, doc, view, boxes, scroll, elements, read, check, status, message, release, settle};
}

const nextTask = () => new Promise(resolve => setTimeout(resolve, 0));

test('a completed delayed keyboard return reveals the earlier Check only once', async t => {
  for (const direction of ['forward', 'backward']) await t.test(direction, async subtest => {
    const {popup, doc, scroll, check, status, message, release} = await mountEarlierKeyboardReturn(subtest, {direction});
    const text = message.textContent, writes = message.writes;
    assert.ok(check.getBoundingClientRect().bottom + 5 > 389);
    const down = popup.tabKey(direction, {code: 'Tab', location: 0});
    await nextTask();
    assert.equal(down.defaultPrevented, false);
    popup.travelTo(check);
    assert.equal(doc.activeElement, check);
    check.focus = () => assert.fail('reveal must not assign focus');
    let position = scroll.scrollTop, adjustments = 0;
    Object.defineProperty(scroll, 'scrollTop', {get: () => position, set(value) { position = value; adjustments++; }});
    if (direction === 'backward') popup.dispatch('keyup', {key: 'Shift', code: 'ShiftLeft', target: check, isTrusted: true});
    release();
    popup.reveal(); popup.reveal();
    assert.deepEqual(popup.calls, ['load', 'check']);
    assert.equal(doc.activeElement, check);
    assert.equal(scroll.scrollTop, 18);
    assert.equal(adjustments, 1);
    containsAction(check, status, 389);
    assert.equal(message.writes, writes);
    assert.equal(message.textContent, text);
  });
});

test('completed return respects immediate travel, native scroll, fit and the paired Firefox boundary', async t => {
  for (const route of ['immediate', 'immediate paint first', 'native scroll', 'reverse Shift held', 'already fits', 'button only', 'Chromium']) {
    await t.test(route, async subtest => {
      const {popup, doc, view, boxes, scroll, check, status, release, message} = await mountEarlierKeyboardReturn(subtest, {firefox: route !== 'Chromium', direction: route === 'reverse Shift held' ? 'backward' : 'forward'});
      if (route === 'already fits') boxes.check = [327, 371];
      if (route === 'button only') boxes['delivery-status'] = [10, 351];
      const text = message.textContent, writes = message.writes;
      popup.tabKey(route === 'reverse Shift held' ? 'backward' : 'forward', {code: 'Tab', location: 0});
      if (!route.startsWith('immediate')) await nextTask();
      popup.travelTo(check, route === 'native scroll' ? {nativeScroll: 3} : {});
      if (route === 'native scroll') view.dispatchEvent(new Event('scroll'));
      check.focus = () => assert.fail('visibility cannot refocus Check');
      let position = scroll.scrollTop, adjustments = 0;
      Object.defineProperty(scroll, 'scrollTop', {get: () => position, set(value) { position = value; adjustments++; }});
      if (route === 'immediate paint first') popup.reveal();
      release(route === 'reverse Shift held' ? {shiftKey: true} : {});
      if (route === 'reverse Shift held') popup.dispatch('keyup', {key: 'Shift', target: check, isTrusted: true});
      popup.reveal(); popup.reveal();
      const needsReveal = !['already fits', 'Chromium'].includes(route);
      assert.equal(position, needsReveal ? 18 : 0);
      assert.equal(adjustments, Number(needsReveal));
      assert.equal(doc.activeElement, check);
      assert.equal(message.writes, writes);
      assert.equal(message.textContent, text);
      assert.deepEqual(popup.calls, ['load', 'check']);
      if (route === 'button only') {
        const box = check.getBoundingClientRect();
        assert.ok(box.top - 5 >= 0 && box.bottom + 5 <= 389);
        assert.ok(status.getBoundingClientRect().top < 0, 'give the action priority when the combination cannot fit');
      } else if (route !== 'Chromium') containsAction(check, status, 389);
    });
  }
});

test('completed return rejects unrelated, canceled and interrupted travel', async t => {
  const invalid = [
    'missing release', 'release without travel', 'wrong release target', 'wrong release code', 'unrelated release',
    'untrusted release', 'canceled release', 'wrong shift release', 'untrusted key', 'modified key', 'composing key', 'repeated key', 'canceled key', 'late canceled key',
    'unlinked focus', 'untrusted focus', 'programmatic restoration', 'wrong destination', 'focus away and back',
    'prior selection', 'selection at release', 'selection at paint', 'selection cleared', 'new key', 'key after release', 'new wheel', 'wheel after release', 'new touch',
    'pointer before arrival', 'pointer after release', 'later scroll', 'return-trip scroll', 'coalesced scroll',
    'blur', 'hidden', 'hidden at paint', 'hidden ancestor', 'disabled destination', 'detached destination', 'new render', 'disposed',
  ];
  for (const route of invalid) await t.test(route, async subtest => {
    const {popup, doc, view, scroll, elements, read, check, release, message} = await mountEarlierKeyboardReturn(subtest);
    let selection = true;
    doc.getSelection = () => ({isCollapsed: selection});
    const text = message.textContent, writes = message.writes;
    if (route === 'prior selection') selection = false;
    const properties = {code: 'Tab', location: 0};
    if (route === 'untrusted key') properties.isTrusted = false;
    if (route === 'modified key') properties.ctrlKey = true;
    if (route === 'composing key') properties.isComposing = true;
    if (route === 'repeated key') properties.repeat = true;
    const down = popup.tabKey('forward', properties);
    if (route === 'canceled key') down.preventDefault();
    await nextTask();
    if (route === 'pointer before arrival') popup.dispatch('pointerdown', {isTrusted: true});
    if (route === 'release without travel') release({target: read});
    else if (route === 'programmatic restoration') check.focus();
    else if (route === 'wrong destination') {
      const pair = doc.querySelectorAll('button, summary').find(node => node.tag === 'summary' && node.textContent === 'Pair with the desktop');
      assert.ok(pair);
      popup.travelTo(pair); popup.travelTo(check);
    } else popup.travelTo(check, {related: route !== 'unlinked focus', trusted: route !== 'untrusted focus'});
    if (route === 'focus away and back') { popup.travelTo(read); popup.travelTo(check); }
    if (route === 'prior selection') selection = true;
    if (route === 'selection at release') selection = false;
    if (route === 'late canceled key') down.preventDefault();
    if (route === 'new key') popup.dispatch('keydown', {key: 'ArrowDown', target: check, isTrusted: true});
    if (route === 'unrelated release') popup.dispatch('keyup', {key: 'Escape', target: check, isTrusted: true});
    if (route === 'new wheel') popup.dispatch('wheel', {isTrusted: true});
    if (route === 'new touch') popup.dispatch('touchmove', {isTrusted: true});
    if (route === 'release without travel') check.focus();
    check.focus = () => assert.fail('stale travel cannot assign focus');
    if (route !== 'missing release' && route !== 'release without travel') {
      const up = release(route === 'wrong release target' ? {target: read} : route === 'wrong release code' ? {code: 'Escape'} :
        route === 'untrusted release' ? {isTrusted: false} : route === 'wrong shift release' ? {shiftKey: true} : {});
      if (route === 'canceled release') up.preventDefault();
    }
    if (route === 'selection at paint' || route === 'selection cleared') {
      selection = false;
      if (route === 'selection cleared') { doc.dispatchEvent(new Event('selectionchange')); selection = true; }
    }
    if (route === 'pointer after release') popup.dispatch('pointerdown', {isTrusted: true});
    if (route === 'key after release') popup.dispatch('keydown', {key: 'ArrowDown', target: check, isTrusted: true});
    if (route === 'wheel after release') popup.dispatch('wheel', {isTrusted: true});
    if (route === 'later scroll' || route === 'return-trip scroll') {
      scroll.scrollTop = 11; view.dispatchEvent(new Event('scroll'));
      if (route === 'return-trip scroll') { scroll.scrollTop = 0; view.dispatchEvent(new Event('scroll')); }
    }
    if (route === 'coalesced scroll') view.dispatchEvent(new Event('scroll'));
    if (route === 'blur') { doc.focused = false; view.dispatchEvent(new Event('blur')); }
    if (route === 'hidden') { doc.hidden = true; doc.dispatchEvent(new Event('visibilitychange')); }
    if (route === 'hidden at paint') doc.hidden = true;
    if (route === 'hidden ancestor') elements.get('delivery').hidden = true;
    if (route === 'disabled destination') check.setAttribute('aria-disabled', 'true');
    if (route === 'detached destination') check.remove();
    if (route === 'new render') popup.controller.refreshPermission();
    if (route === 'disposed') view.dispatchEvent(new Event('pagehide'));
    popup.reveal(); popup.reveal();
    assert.equal(scroll.scrollTop, route === 'later scroll' ? 11 : 0);
    assert.equal(doc.activeElement, check);
    assert.equal(message.textContent, text);
    assert.equal(message.writes, writes);
    assert.deepEqual(popup.calls, ['load', 'check']);
  });
});

test('a completed return does not capture later presentation or an unfinished earlier Check', async t => {
  for (const route of ['already settled', 'still checking']) await t.test(route, async subtest => {
    const {popup, doc, view, boxes, scroll, check, release, settle} = await mountEarlierKeyboardReturn(subtest, {holdSettlement: route === 'still checking'});
    popup.tabKey('forward', {code: 'Tab', location: 0});
    await nextTask(); popup.travelTo(check); release(); popup.reveal();
    assert.equal(scroll.scrollTop, route === 'still checking' ? 0 : 18);
    const position = scroll.scrollTop;
    check.focus = () => assert.fail('a later result cannot borrow the completed return');
    if (route === 'still checking') {
      assert.equal(check.getAttribute('aria-disabled'), 'true');
      await settle();
      assert.equal(check.getAttribute('aria-disabled'), 'false');
    } else {
      boxes.check = [439, 483];
      popup.controller.refreshPermission();
      view.visualViewport.height = 370; view.visualViewport.dispatchEvent(new Event('resize'));
    }
    popup.reveal();
    assert.equal(scroll.scrollTop, position);
    assert.equal(doc.activeElement, check);
    assert.deepEqual(popup.calls, ['load', 'check']);
  });
});

test('a screen edge can clip both the visual and layout viewports in a Firefox toolbar', async t => {
  const popup = await mountDeliveryPopup(t);
  const {boxes, doc, view, elements, scroll} = popup;
  doc.documentElement.clientHeight = view.visualViewport.height = 600;
  view.screen = {availTop: -480, availHeight: 480};
  view.mozInnerScreenY = -390;
  view.dispatchEvent(new Event('resize'));
  assert.equal(doc.documentElement.style['--toolbar-room'], '389px');
  boxes.check = [379, 423];
  boxes['delivery-status'] = [292, 368];
  elements.get('send').focus();
  await popup.press('send');
  popup.reveal();
  containsAction(elements.get('check'), elements.get('delivery-status'), 389);
  assert.equal(scroll.scrollTop, 39);
  view.screen = {availTop: 0, availHeight: 1024};
  view.mozInnerScreenY = 102;
  view.dispatchEvent(new Event('resize'));
  popup.reveal();
  assert.equal(scroll.scrollTop, 39, 'the readable position stays put at ordinary height');
  assert.ok(parseFloat(doc.documentElement.style['--toolbar-room']) >= 600);
  delete view.mozInnerScreenY;
  view.dispatchEvent(new Event('resize'));
  assert.equal(doc.documentElement.style['--toolbar-room'], undefined);
  assert.deepEqual(popup.calls, ['load', 'send']);
});

for (const browser of ['Firefox', 'Chromium']) {
  const options = {flow: true, firefoxPermission: browser === 'Firefox' ? {
    async getAll() { return firefoxGrants; },
    async request() { assert.fail('reading or checking must not request a grant'); },
  } : null};

  test(`${browser} makes the previous Check prerequisite clear until an empty Check permits a new send`, async t => {
    const tokens = [];
    const popup = await mountDeliveryPopup(t, {
      load: () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, operationToken: previousOperation, canCheck: true}),
      check({operationToken}) {
        tokens.push(operationToken);
        return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken, received: true, canCheck: true, canSend: true,
          currentSlot: {state: 'EMPTY', checkedAt}});
      },
    }, options);
    const node = id => popup.elements.get(id);
    assert.equal(node('send').hidden, true);
    assert.equal(node('check').getAttribute('data-primary'), 'true');
    assert.match(node('delivery-message').textContent, /Check the previous send before sending this listing/);
    assert.doesNotMatch(node('delivery-message').textContent, /Open Browser inbox/);
    assert.equal(node('previous-send').hidden, false);
    await popup.press('check');
    assert.equal(node('check').getAttribute('data-primary'), 'false');
    assert.doesNotMatch(node('delivery-message').textContent, /before sending/);
    assert.equal(node('send').hidden, false);
    assert.deepEqual(tokens, [previousOperation]);
    assert.deepEqual(popup.calls, ['load', 'check']);
  });

  for (const outcome of ['BUSY_REFUSED', 'NOT_DISPATCHED']) {
    test(`${browser} retires the previous ${outcome} reading instruction when the new preview is eligible`, async t => {
      const popup = await mountDeliveryPopup(t, {
        load: () => deliveryState(outcome, {operationToken: previousOperation, canCheck: true, canSend: true}),
      }, {...options, readInitially: false});
      const node = id => popup.elements.get(id);
      assert.match(node('delivery-message').textContent, /Read the listing again/);
      await popup.press('read');
      assert.equal(node('previous-send').hidden, false);
      assert.equal(node('send').hidden, false);
      assert.doesNotMatch(node('delivery-message').textContent, /Read the listing again/);
      assert.match(node('delivery-message').textContent, /did not accept|didn’t reach/);
      assert.deepEqual(popup.calls, ['load']);
    });
  }

  for (const action of ['send', 'check']) for (const replaced of [false, true]) {
    test(`${browser} keeps the visible excerpt through ${action} settlement, newer Read = ${replaced}`, async t => {
      const held = deferred();
      t.after(() => held.resolve());
      const popup = await mountDeliveryPopup(t, {
        [action]: async ({operationToken}) => {
          await held.promise;
          return deliveryState('RECORDED_FOR_THIS_SEND', {received: true, operationToken, canCheck: true});
        },
      }, options);
      popup.doc.documentElement.clientHeight = 389;
      const node = id => popup.elements.get(id);
      node('send').focus();
      if (action === 'check') { await popup.press('send'); popup.reveal(); }
      const waiting = popup.press(action); await flush();
      if (replaced) {
        node('read').focus();
        popup.setListing({...observation, employer: 'Another employer', excerpt: 'The newer excerpt'});
        await popup.press('read');
      }
      const preview = node('preview');
      const excerpt = node('excerpt');
      const writes = excerpt.writes, text = excerpt.textContent;
      popup.scroll.scrollTop += preview.getBoundingClientRect().top + 50;
      popup.view.dispatchEvent(new Event('scroll'));
      assert.equal(preview.getBoundingClientRect().top, -50);
      held.resolve(); await waiting; popup.reveal();
      assert.equal(preview.getBoundingClientRect().top, -50);
      assert.equal(excerpt.textContent, text);
      assert.equal(excerpt.writes, writes);
      assert.equal(node('retry').hidden, true);
      assert.deepEqual(popup.calls, action === 'send' ? ['load', 'send'] : ['load', 'send', 'check']);
    });
  }

  test(`${browser} returns to a usable control when the document changes with Retry focused`, async t => {
    const popup = await mountDeliveryPopup(t, retryResponses(deferred()), options);
    const node = id => popup.elements.get(id);
    await popup.press('send'); await popup.press('check');
    assert.equal(node('retry').hidden, false);
    node('retry').focus();
    popup.events.updated.emit(5, {status: 'loading'});
    popup.reveal();
    assert.equal(node('retry').hidden, true);
    assert.equal(node('preview').hidden, true);
    assert.equal(node('send').hidden, true);
    assert.equal(node('check').hidden, false);
    assert.ok([node('read'), node('check')].includes(popup.doc.activeElement));
    assert.equal(popup.doc.activeElement.closest('[hidden]'), null);
    assert.deepEqual(popup.calls, ['load', 'send', 'check']);
  });
}

test('a paired Firefox replacement prepares the complete Read context while detached', async t => {
  const warningText = 'The page changed. Open the listing you want and read it again.';
  const answerText = 'Local delivery is allowed.';
  for (const route of ['direct Send ownership', 'body fallback']) await t.test(route, async subtest => {
    let permissionRequests = 0;
    const popup = await mountDeliveryPopup(subtest, {}, {readInitially: false, firefoxPermission: {
      async getAll() { return firefoxGrants; },
      async request() { permissionRequests++; return false; },
    }});
    const {elements, doc, root, events} = popup;
    const [read, send, status, warning, delivery] = ['read', 'send', 'status', 'changed-page-warning', 'delivery']
      .map(id => elements.get(id));
    const descendants = node => node.children.flatMap(child => [child, ...descendants(child)]);
    const connected = () => descendants(root);
    const ids = node => (node.getAttribute('aria-describedby') ?? '').split(/\s+/).filter(Boolean);
    await popup.press('read');
    assert.equal(popup.reads.length, 1);
    assert.equal(send.closest('[hidden]'), null);
    assert.equal(send.getAttribute('aria-disabled'), 'false');
    assert.equal(warning.hidden, true);
    assert.deepEqual(popup.calls, ['load']);
    const parent = read.parentElement, listener = read.listeners.get('click');
    // The invisible feedback element is the real adjacent DOM sibling, not
    // the next visible or focusable item and not an entry in the mock ID map.
    const sibling = read.nextElementSibling;
    assert.equal(sibling.id, 'read-permission-context');
    assert.equal(sibling.hidden, true);
    assert.equal(sibling.nextElementSibling, status);
    const answer = connected().find(node => ids(send).includes(node.id) && node.id.startsWith('local-delivery-answer-'));
    assert.ok(answer?.isConnected);
    assert.equal(answer.textContent, answerText);
    assert.equal(answer.hidden, true);
    const expectedDescription = [answer.id, warning.id];
    send.focus();
    assert.equal(doc.activeElement, send);

    const changes = [], arrivals = [], focusCalls = [];
    // Observe the actual native object, and the text sources that can alter
    // its initial or final description. Record membership at the write, not
    // whether the mock still has an ID for a detached node.
    for (const node of [warning, status, sibling, answer]) {
      const descriptor = Object.getOwnPropertyDescriptor(node, 'textContent');
      Object.defineProperty(node, 'textContent', {...descriptor, set(value) {
        if (value !== descriptor.get.call(this)) changes.push({kind: 'text', id: this.id, value, connected: read.isConnected});
        descriptor.set.call(this, value);
      }});
    }
    const setAttribute = read.setAttribute, removeAttribute = read.removeAttribute;
    read.setAttribute = function (name, value) {
      if (name === 'aria-describedby' && this.getAttribute(name) !== value) {
        changes.push({kind: 'relation', value, connected: this.isConnected});
      }
      setAttribute.call(this, name, value);
    };
    read.removeAttribute = function (name) {
      if (name === 'aria-describedby' && this.getAttribute(name) !== null) {
        changes.push({kind: 'relation', value: null, connected: this.isConnected});
      }
      removeAttribute.call(this, name);
    };
    if (route === 'body fallback') {
      doc.body = {};
      let hidden = delivery.hidden;
      Object.defineProperty(delivery, 'hidden', {get: () => hidden, set(value) {
        hidden = value;
        if (value && doc.activeElement === send) doc.activeElement = doc.body;
      }});
    }
    const focus = read.focus;
    read.focus = function (options) {
      focusCalls.push({from: doc.activeElement, options});
      focus.call(this, options);
    };
    doc.addEventListener('focusin', event => {
      const target = event.target;
      arrivals.push({target, connected: target.isConnected,
        describedBy: ids(target), description: firefoxActionDescription(root, target),
        parent: target.parentElement, next: target.nextElementSibling,
        listener: target.listeners?.get('click'), disabled: target.getAttribute('aria-disabled'),
        connectedReads: connected().filter(node => node.tag === 'button' && node.id === 'read'),
        warning: warning.textContent, warningVisible: !warning.closest('[hidden]'),
        status: status.textContent, hiddenContext: sibling.textContent});
    });

    events.updated.emit(5, {status: 'loading'});
    popup.reveal();
    assert.equal(doc.activeElement, read);
    assert.equal(arrivals.length, 1, 'one focus arrival for recovery');
    assert.deepEqual(focusCalls, [{from: route === 'body fallback' ? doc.body : send, options: {preventScroll: true}}]);
    const [arrival] = arrivals;
    assert.equal(arrival.target, read);
    assert.equal(arrival.connected, true);
    assert.deepEqual(arrival.describedBy, expectedDescription);
    assert.equal(arrival.description, answerText + ' ' + warningText);
    assert.equal(arrival.parent, parent);
    assert.equal(arrival.next, sibling);
    assert.equal(arrival.listener, listener);
    assert.equal(arrival.disabled, 'false');
    assert.deepEqual(arrival.connectedReads, [read]);
    assert.equal(arrival.warning, warningText);
    assert.equal(arrival.warningVisible, true);
    assert.equal(arrival.status, '');
    assert.equal(arrival.hiddenContext, '');
    assert.equal(read.parentElement, parent);
    assert.equal(read.nextElementSibling, sibling);
    assert.equal(parent.children[parent.children.indexOf(read) - 1], warning);
    assert.equal(read.listeners.get('click'), listener);
    assert.equal(read.closest('[hidden]'), null);
    assert.deepEqual(connected().filter(node => node.id === 'read'), [read]);
    assert.deepEqual(connected().filter(node => node.text === warningText), [warning]);
    assert.equal(warning.getAttribute('role'), null);
    assert.equal(warning.getAttribute('aria-live'), null);
    assert.equal(send.closest('[hidden]') !== null, true);
    assert.equal(elements.get('preview').hidden, true);
    assert.equal(permissionRequests, 0);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
    // Require a genuine observed change before testing its connectivity. The
    // unchanged application already supplies the complete answer at focus;
    // its failure is that it writes the new context while Read is connected.
    assert.ok(changes.some(change => change.kind === 'relation' && change.value === expectedDescription.join(' ')));
    assert.ok(changes.some(change => change.kind === 'text' && change.id === warning.id && change.value === warningText));
    assert.deepEqual(changes.filter(change => change.connected), [],
      'Read context changes must not target a connected native Read before focus');
  });
});

test('changed-page Read retains its exact native slot through preparation and failure', async t => {
  for (const fails of [false, true]) await t.test(fails ? 'feedback throws' : 'successful preparation', async subtest => {
    const added = event();
    const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: {
      async getAll() { return firefoxGrants; }, onAdded: added,
      async request() { assert.fail('recovering Read cannot request permission'); },
    }});
    const {elements, doc, events} = popup;
    const [read, send, status, warning] = ['read', 'send', 'status', 'changed-page-warning'].map(id => elements.get(id));
    const parent = read.parentNode, context = read.nextElementSibling, listener = read.listeners.get('click');
    // Real HTML also has intervening text nodes, which are not element siblings.
    const whitespace = doc.createTextNode('\n      ');
    parent.insertBefore(whitespace, context);
    assert.equal(read.nextSibling, whitespace);
    assert.equal(read.nextElementSibling, context);
    let removals = 0;
    const remove = read.remove;
    read.remove = function () { removals++; remove.call(this); };
    send.focus();
    if (fails) {
      const text = Object.getOwnPropertyDescriptor(status, 'textContent');
      Object.defineProperty(status, 'textContent', {...text, set(value) {
        if (value === '') throw new Error('feedback interrupted');
        text.set.call(this, value);
      }});
      try {
        assert.throws(() => events.updated.emit(5, {status: 'loading'}), /feedback interrupted/);
      } finally {
        Object.defineProperty(status, 'textContent', text);
      }
      assert.equal(doc.activeElement, send);
    } else {
      events.updated.emit(5, {status: 'loading'});
      popup.reveal();
      assert.equal(doc.activeElement, read);
    }
    assert.equal(removals, 1);
    assert.equal(read.isConnected, true);
    assert.equal(read.parentNode, parent);
    assert.equal(read.nextSibling, whitespace);
    assert.equal(read.nextElementSibling, context);
    assert.equal(read.listeners.get('click'), listener);
    assert.deepEqual(popup.calls, ['load']);
    assert.equal(popup.reads.length, 1);
    if (fails) return;
    const writes = warning.writes, description = read.getAttribute('aria-describedby');
    events.updated.emit(5, {status: 'loading'});
    popup.reveal();
    assert.equal(read.getAttribute('aria-describedby'), description);
    assert.equal(doc.activeElement, read);
    assert.equal(warning.writes, writes);
    // Refresh retires the old grant. Attach its replacement only on a
    // deliberate return so the focused warning does not play again.
    const answer = 'Local delivery is allowed. ' + warning.textContent;
    assert.equal(firefoxActionDescription(popup.root, read), answer);
    added.emit(); await flush(); popup.reveal();
    assert.equal(doc.activeElement, read);
    assert.equal(read.getAttribute('aria-describedby'), warning.id);
    assert.equal(firefoxActionDescription(popup.root, read), warning.textContent);
    assert.equal(warning.writes, writes);
    popup.tab();
    assert.notEqual(doc.activeElement, read);
    popup.tab('backward');
    assert.equal(doc.activeElement, read);
    assert.notEqual(read.getAttribute('aria-describedby'), description);
    assert.equal(firefoxActionDescription(popup.root, read), answer);
    assert.equal(removals, 1);
    assert.equal(warning.writes, writes);
    assert.equal(read.nextSibling, whitespace);
    popup.setTitle('Revised synthetic source');
    await popup.press('read');
    assert.equal(popup.reads.length, 2);
    assert.equal(warning.hidden, true);
    assert.equal(read.listeners.get('click'), listener);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('changed-page Read preparation rechecks ownership, selection and destination after the old Send hides', async t => {
  for (const change of ['another focus', 'selection', 'inactive', 'hidden', 'unavailable Read']) await t.test(change, async subtest => {
    const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: {
      async getAll() { return firefoxGrants; }, async request() { assert.fail('recovering Read cannot request permission'); },
    }});
    const {elements, doc, root, events} = popup;
    const [read, send, delivery, status, warning] = ['read', 'send', 'delivery', 'status', 'changed-page-warning'].map(id => elements.get(id));
    const pair = root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    let removals = 0, selected = false;
    doc.getSelection = () => ({isCollapsed: !selected});
    const remove = read.remove;
    read.remove = function () { removals++; remove.call(this); };
    send.focus();
    let hidden = delivery.hidden;
    Object.defineProperty(delivery, 'hidden', {get: () => hidden, set(value) {
      hidden = value;
      if (!value) return;
      if (change === 'another focus') pair.focus();
      else if (change === 'selection') selected = true;
      else if (change === 'inactive') doc.focused = false;
      else if (change === 'hidden') doc.hidden = true;
      else read.disabled = true;
    }});
    events.updated.emit(5, {status: 'loading'});
    popup.reveal();
    assert.equal(removals, 0);
    assert.equal(doc.activeElement, change === 'another focus' ? pair : send);
    assert.equal(warning.hidden, true);
    assert.equal(status.textContent, 'The page changed. Open the listing you want and read it again.');
    assert.equal(read.isConnected, true);
    if (change === 'selection') assert.equal(doc.getSelection().isCollapsed, false);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('a paired Firefox page replacement explains the focused Send handoff once before Read', async t => {
  const removed = event(), added = event();
  let grants = firefoxGrants;
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    async getAll() { return grants; }, onRemoved: removed, onAdded: added,
    async request() { assert.fail('page replacement cannot request permissions'); },
  }});
  const {elements, doc, root, events} = popup;
  const read = elements.get('read'), send = elements.get('send'), status = elements.get('status');
  const warningText = 'The page changed. Open the listing you want and read it again.';
  const visible = node => node.children.flatMap(child => child.hidden ? [] : [child, ...visible(child)]);
  send.focus();
  events.updated.emit(5, {status: 'loading'});
  popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.equal(send.closest('[hidden]') !== null, true);
  assert.equal(elements.get('preview').hidden, true);
  const order = visible(root);
  const warnings = order.filter(node => node.tag === 'p' && node.textContent === warningText);
  assert.equal(warnings.length, 1, 'one visible source for the change');
  const [warning] = warnings;
  assert.ok(order.indexOf(warning) < order.indexOf(read), 'the warning precedes the destination in reading order');
  assert.equal(warning.getAttribute('role'), null, 'the destination owns the announcement');
  assert.equal(warning.getAttribute('aria-live'), null);
  assert.equal(firefoxActionDescription(root, read), 'Local delivery is allowed. ' + warningText);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
  const writes = warning.writes, description = read.getAttribute('aria-describedby');
  events.updated.emit(5, {status: 'loading'});
  assert.equal(warning.writes, writes);
  assert.equal(read.getAttribute('aria-describedby'), description);
  added.emit(); await flush();
  assert.equal(warning.writes, writes);
  assert.equal(doc.activeElement, read);
  popup.tab(); popup.tab('backward');
  assert.equal(doc.activeElement, read);
  assert.equal(firefoxActionDescription(root, read), 'Local delivery is allowed. ' + warningText);
  grants = {permissions: [], data_collection: []};
  removed.emit(); await flush();
  assert.equal(doc.activeElement, read);
  assert.equal(warning.writes, writes);
  assert.equal(firefoxActionDescription(root, read), warningText);
  assert.equal(send.closest('[hidden]') !== null, true);
  grants = firefoxGrants;
  added.emit(); await flush();
  assert.equal(warning.writes, writes);
  assert.equal(doc.activeElement, read);
  assert.equal(firefoxActionDescription(root, read), warningText, 'a passive grant change has no second warning path');
  popup.tab(); popup.tab('backward');
  assert.equal(firefoxActionDescription(root, read), 'Local delivery is allowed. ' + warningText);
  popup.setTitle('New synthetic source');
  const reading = popup.press('read');
  assert.equal(status.textContent, 'Reading this listing…');
  assert.equal(status.getAttribute('role'), null);
  await reading;
  assert.equal(elements.get('role').textContent, 'New synthetic source');
  assert.equal(warning.textContent === warningText && !warning.closest('[hidden]'), false);
  assert.equal(firefoxActionDescription(root, read), 'Listing ready to review.');
  assert.equal(send.closest('[hidden]'), null);
  assert.equal(popup.reads.length, 2);
  assert.deepEqual(popup.calls, ['load']);
});

test('a page change leaves earlier Firefox delivery evidence and other input owners alone', async t => {
  const warningText = 'The page changed. Open the listing you want and read it again.';
  for (const [mode, load] of [
    ['pair focus', null], ['inactive', null], ['hidden', null], ['selection', null],
    ['earlier receipt', () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, canCheck: true, canSend: true})],
    ['earlier flag', () => deliveryState('EMPTY', {priorReceived: true, canSend: true})],
    ['Chromium', null],
  ]) await t.test(mode, async subtest => {
    const popup = await mountDeliveryPopup(subtest, {load}, {
      firefoxPermission: mode === 'Chromium' ? null : {
        async getAll() { return firefoxGrants; }, async request() { assert.fail('invalidation cannot request permissions'); },
      },
    });
    const {elements, doc, events} = popup;
    const send = elements.get('send'), read = elements.get('read'), check = elements.get('check');
    const status = elements.get('status'), warning = elements.get('changed-page-warning');
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure')?.children[0].children[0];
    assert.equal(send.closest('[hidden]'), null);
    send.focus();
    if (mode === 'pair focus') pair.focus();
    if (mode === 'inactive') doc.focused = false;
    if (mode === 'hidden') doc.hidden = true;
    if (mode === 'selection') doc.getSelection = () => ({isCollapsed: false});
    events.updated.emit(5, {status: 'loading'});
    popup.reveal();
    assert.equal(warning.hidden, true, 'the separate Firefox warning does not own this change');
    assert.equal(status.textContent, warningText);
    if (mode === 'Chromium') {
      assert.equal(read.getAttribute('aria-describedby'), 'status');
      assert.equal(status.getAttribute('role'), null);
      assert.equal(status.getAttribute('aria-live'), null);
      assert.equal(status.getAttribute('aria-atomic'), null);
    } else assert.equal(status.getAttribute('aria-live'), 'polite');
    assert.equal(elements.get('preview').hidden, true);
    if (mode === 'earlier receipt') {
      assert.equal(check.closest('[hidden]'), null);
      assert.equal(doc.activeElement, check);
      assert.match(elements.get('delivery-message').textContent, /This send reached Kareero/);
    } else if (mode === 'earlier flag') {
      assert.equal(elements.get('earlier-receipt').hidden, false);
      assert.equal(doc.activeElement, read);
    } else if (mode === 'Chromium') assert.equal(doc.activeElement, read);
    else assert.equal(doc.activeElement, mode === 'pair focus' ? pair : send);
    assert.deepEqual(popup.calls, ['load']);
    assert.equal(popup.reads.length, 1);
  });
});

test('a paired Firefox page change during explicit Read keeps ordinary read feedback', async t => {
  const pending = deferred();
  t.after(() => pending.resolve());
  const popup = await mountDeliveryPopup(t, {async read(listing) { await pending.promise; return listing; }}, {
    readInitially: false, firefoxPermission: {
      async getAll() { return firefoxGrants; }, async request() { assert.fail('Read cannot request permissions'); },
    },
  });
  const read = popup.elements.get('read'), status = popup.elements.get('status');
  read.focus();
  const reading = popup.press('read');
  while (popup.reads.length === 0) await flush();
  popup.events.updated.emit(5, {status: 'loading'});
  assert.equal(popup.elements.get('changed-page-warning').hidden, true);
  assert.equal(status.textContent, 'The page changed. Open the listing you want and read it again.');
  assert.equal(popup.doc.activeElement, read);
  pending.resolve(); await reading;
  assert.equal(popup.elements.get('preview').hidden, true);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});


test('a later selection cancels only the changed-page Read reveal', async t => {
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    async getAll() { return firefoxGrants; }, async request() { assert.fail('invalidating cannot request permissions'); },
  }});
  const read = popup.elements.get('read'), send = popup.elements.get('send');
  const warning = popup.elements.get('changed-page-warning');
  let selected = false;
  popup.doc.getSelection = () => ({isCollapsed: !selected});
  popup.scroll.scrollTop = 100;
  send.focus();
  popup.events.updated.emit(5, {status: 'loading'});
  warning.getBoundingClientRect = () => ({top: -52, bottom: 0});
  read.getBoundingClientRect = () => ({top: 12, bottom: 56});
  assert.equal(popup.doc.activeElement, read);
  selected = true;
  popup.doc.dispatchEvent(new Event('selectionchange'));
  popup.reveal();
  assert.equal(popup.scroll.scrollTop, 100);
  assert.equal(popup.doc.activeElement, read);
  assert.equal(warning.hidden, false);
  assert.equal(popup.doc.getSelection().isCollapsed, false);
});

test('the changed-page fallback respects the scroll owner before and after the handoff', async t => {
  for (const change of ['none', 'prior scroll', 'later scroll', 'permission refresh',
    'prior scroll and permission refresh', 'later scroll and permission refresh', 'prior gesture']) await t.test(change, async subtest => {
    const added = event();
    const popup = await mountDeliveryPopup(subtest, {}, {firefoxPermission: {
      async getAll() { return firefoxGrants; }, onAdded: added,
      async request() { assert.fail('invalidation cannot request permissions'); },
    }});
    const {elements, doc, events, scroll, view} = popup;
    const read = elements.get('read'), send = elements.get('send'), warning = elements.get('changed-page-warning');
    scroll.scrollTop = 100;
    send.focus();
    const deliberateScroll = () => { scroll.scrollTop = 120; view.dispatchEvent(new Event('scroll')); };
    if (change.startsWith('prior scroll')) deliberateScroll();
    if (change === 'prior gesture') doc.dispatchEvent(new Event('pointerdown'));
    events.updated.emit(5, {status: 'loading'});
    assert.equal(doc.activeElement, read);
    warning.getBoundingClientRect = () => ({top: 48 - scroll.scrollTop, bottom: 100 - scroll.scrollTop});
    read.getBoundingClientRect = () => ({top: 112 - scroll.scrollTop, bottom: 156 - scroll.scrollTop});
    if (change.startsWith('later scroll')) deliberateScroll();
    if (change.includes('permission refresh')) { added.emit(); await flush(); }
    popup.reveal();
    assert.equal(scroll.scrollTop, change.includes('scroll') ? 120 : change === 'prior gesture' ? 100 : 48);
    assert.equal(warning.hidden, false);
    assert.equal(warning.getAttribute('aria-live'), null);
    assert.equal(doc.activeElement, read);
    assert.deepEqual(popup.calls, ['load']);
  });
});

// Document coordinates from representative compact layouts. The mounted
// controller owns rendering and focus; the fixture supplies the browser's
// geometry and native scrolling independently of the product's adjustments.
function documentBox(node, scroll, top, bottom) {
  node.getBoundingClientRect = () => ({top: top - scroll.scrollTop, bottom: bottom - scroll.scrollTop});
}

function releaseTab(popup, target, backward = false, overrides = {}) {
  return popup.dispatch('keyup', {key: 'Tab', code: 'Tab', location: 0, shiftKey: backward,
    target, isTrusted: true, ...overrides});
}

function startTab(popup, backward = false) {
  return popup.tabKey(backward ? 'backward' : 'forward', {code: 'Tab', location: 0});
}

async function mountCurrentDecision(t, {firefox = true, height = 389, responses = {}, permission = {}} = {}) {
  const popup = await mountDeliveryPopup(t, responses, {flow: false, firefoxPermission: firefox ? {
    async getAll() { return firefoxGrants; },
    async request() { assert.fail('reading and layout must not request permission'); }, ...permission,
  } : null});
  const {doc, view, scroll, elements, root} = popup;
  doc.documentElement.clientHeight = view.visualViewport.height = height;
  doc.documentElement.clientWidth = 352;
  const [read, send, destination, warning, role, company, origin] =
    ['read', 'send', 'destination', 'changed-page-warning', 'role', 'company', 'origin'].map(id => elements.get(id));
  const statement = root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission')
    ?.children.find(node => node.id === 'local-delivery-status');
  const pair = root.children.find(node => node.className === 'local-delivery-disclosure')?.children[0].children[0];
  const box = (node, top, bottom) => documentBox(node, scroll, top, bottom);
  box(read, 95, 155);
  assert.equal(send.closest('[hidden]'), null);
  assert.match(destination.textContent, /Browser inbox.*No application will be sent/);
  if (statement) assert.equal(statement.textContent, 'Local delivery is allowed.');
  popup.reveal();
  return {popup, doc, view, scroll, elements, read, send, destination, warning, role, company, origin, statement, pair, box};
}

test('one completed forward Tab carries the current destination through native Send scrolling', async t => {
  const cases = [
    {name: 'Chromium movement before release', firefox: false, height: 389, native: 484},
    {name: 'Firefox movement before release', native: 529},
    {name: 'Firefox movement before focus', native: 529, beforeFocus: true},
    {name: 'Firefox delayed notification at the taller edge', native: 424, height: 600, delayed: true},
    {name: 'stationary clipped arrival', native: 0},
    {name: 'stationary already fits', native: 0, fits: true},
    {name: 'extra reading movement', native: 529, cancel: 'extra scroll'},
    {name: 'changed relative geometry', native: 529, cancel: 'geometry'},
    {name: 'late prevented release', native: 529, cancel: 'prevent release'},
    {name: 'mismatched release', native: 529, cancel: 'wrong key'},
    {name: 'repeated Tab', native: 529, cancel: 'repeat'},
    {name: 'selection after arrival', native: 529, cancel: 'selection'},
  ];
  for (const {name, firefox = true, height = 389, native, beforeFocus, delayed, fits, cancel} of cases) await t.test(name, async subtest => {
    const {popup, doc, view, scroll, read, send, destination, statement, box} =
      await mountCurrentDecision(subtest, {firefox, height});
    const start = fits ? 180 : height === 600 ? 360 : firefox ? 460 : 450;
    const end = fits ? 330 : height === 600 ? 730 : firefox ? 760 : 710;
    box(destination, start, start + 80);
    if (statement) box(statement, start + 85, start + 125);
    box(send, end - 44, end);
    read.focus();
    assert.equal(popup.nextTabTarget(), send);
    const departure = startTab(popup);
    popup.travelTo(send, beforeFocus ? {nativeScroll: native} : {});
    if (!beforeFocus) scroll.scrollTop = native;
    if (native && !delayed) view.dispatchEvent(new Event('scroll'));
    if (native) assert.ok(send.getBoundingClientRect().top >= 5 && send.getBoundingClientRect().bottom + 5 <= height);
    if (cancel === 'extra scroll') { scroll.scrollTop += 12; view.dispatchEvent(new Event('scroll')); }
    if (cancel === 'geometry') box(destination, start + 15, start + 95);
    if (cancel === 'repeat') popup.tabKey('forward', {code: 'Tab', location: 0, repeat: true});
    if (cancel === 'selection') {
      doc.getSelection = () => ({isCollapsed: false});
      doc.dispatchEvent(new Event('selectionchange'));
      doc.getSelection = () => ({isCollapsed: true});
    }
    const release = releaseTab(popup, send, false, cancel === 'wrong key' ? {key: 'Escape'} : {});
    if (cancel === 'prevent release') release.preventDefault();
    assert.equal(departure.defaultPrevented, false);
    if (delayed) view.dispatchEvent(new Event('scroll'));
    const uncorrected = scroll.scrollTop;
    popup.reveal();
    if (cancel) assert.equal(scroll.scrollTop, uncorrected, 'an interrupted travel has no authority to reveal the destination');
    else {
      const expected = Math.min(start, Math.max(native, end + 5 - height));
      assert.equal(scroll.scrollTop, expected, 'only the residual displacement is needed');
      containsAction(send, destination, height);
      if (statement) containsAction(send, statement, height);
    }
    const position = scroll.scrollTop;
    view.dispatchEvent(new Event('scroll'));
    popup.reveal();
    assert.equal(scroll.scrollTop, position, 'the delayed matching notice does not cause a second adjustment');
    assert.equal(doc.activeElement, send);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('first Send reveals the fitting decision after a paint before native Tab scrolling', async t => {
  for (const route of ['native', 'held Tab', 'later wheel', 'extra scroll', 'unrelated scroll',
    'viewport changed', 'stale decision']) await t.test(route, async subtest => {
    const popup = await mountDeliveryPopup(subtest, leverPage, {flow: false});
    const {doc, view, scroll, elements} = popup;
    const [read, send, destination, identity, compatibility] = ['read', 'send', 'destination', 'identity',
      'inbox-compatibility'].map(id => elements.get(id));
    doc.documentElement.clientHeight = view.visualViewport.height = 389;
    doc.documentElement.clientWidth = 320;
    assert.equal(compatibility.hidden, false);
    documentBox(read, scroll, 95, 155);
    documentBox(destination, scroll, 597.59, 676.09);
    documentBox(identity, scroll, 675.07, 872.88);
    documentBox(compatibility, scroll, 755.98, 872.88);
    documentBox(send, scroll, 881.61, 940.11);
    const getComputedStyle = view.getComputedStyle;
    view.getComputedStyle = node => node === send ? {outlineStyle: 'solid', outlineWidth: '2px',
      outlineOffset: doc.activeElement === send ? '3px' : '1px'} : getComputedStyle(node);
    popup.reveal();

    read.focus();
    assert.equal(scroll.scrollTop, 0);
    assert.equal(popup.nextTabTarget(), send);
    startTab(popup);
    popup.travelTo(send);
    assert.equal(doc.activeElement, send);
    popup.reveal();
    assert.equal(scroll.scrollTop, 0, 'a paint while Tab is held cannot reveal the decision');

    if (route === 'later wheel') popup.dispatch('wheel', {target: send, isTrusted: true});
    if (route === 'viewport changed') doc.documentElement.clientHeight = view.visualViewport.height = 385;
    scroll.scrollTop = route === 'unrelated scroll' ? 100 : 717;
    view.dispatchEvent(new Event('scroll'));
    if (route === 'extra scroll') {
      scroll.scrollTop += 12;
      view.dispatchEvent(new Event('scroll'));
    }
    const beforeRelease = scroll.scrollTop;
    if (route === 'held Tab') {
      popup.reveal();
      assert.equal(scroll.scrollTop, beforeRelease);
      popup.reveal();
      assert.equal(scroll.scrollTop, beforeRelease);
    }
    releaseTab(popup, send);
    if (route === 'stale decision') {
      popup.setDocument('document-b');
      popup.events.updated.emit(5, {status: 'loading'});
    }
    const interruptedPosition = scroll.scrollTop;
    popup.reveal();
    const completed = route === 'native' || route === 'held Tab';
    if (route === 'stale decision') {
      // The replacement page retires Send and returns to the new Read surface.
      // Its own reset to the top is independent of the retired Send reveal.
      assert.equal(destination.hidden, true);
      assert.equal(doc.activeElement, read);
      assert.equal(scroll.scrollTop, 0);
    } else assert.equal(scroll.scrollTop, completed ? 597 : interruptedPosition);
    if (completed) {
      containsAction(send, destination, 389);
      containsAction(send, compatibility, 389);
      assert.equal(doc.activeElement, send);
    }
    const settled = scroll.scrollTop;
    view.dispatchEvent(new Event('scroll'));
    popup.reveal();
    assert.equal(scroll.scrollTop, settled);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('paired changed-page recovery keeps its measured warning and permission group through disclosure travel', async t => {
  for (const mode of ['owned native arrival', 'unclipped Read with clipped summary', 'narrow', 'prior deliberate scroll']) await t.test(mode, async subtest => {
    const {popup, doc, view, scroll, read, send, destination, warning, pair, statement, box} = await mountCurrentDecision(subtest);
    const narrow = mode === 'narrow';
    if (narrow) doc.documentElement.clientWidth = 320;
    const priorScroll = mode === 'prior deliberate scroll';
    if (mode === 'owned native arrival' || priorScroll) {
      box(destination, 460, 540); box(statement, 545, 585); box(send, 716, 760);
      read.focus(); startTab(popup); popup.travelTo(send);
      scroll.scrollTop = 529; view.dispatchEvent(new Event('scroll'));
      releaseTab(popup, send); popup.reveal();
      if (priorScroll) { popup.dispatch('wheel', {isTrusted: true}); scroll.scrollTop += 30; view.dispatchEvent(new Event('scroll')); }
    } else {
      box(send, 160, 204);
      send.focus();
      if (narrow) scroll.scrollTop = 0;
    }
    const oldPosition = scroll.scrollTop;
    // Measure the replacement layout independently of when the product moves
    // focus. The narrow group cannot fit with both outlined controls.
    box(warning, 100, 230); box(read, 240, 300);
    box(statement, 310, narrow ? 415 : 405);
    box(pair, narrow ? 455 : 425, narrow ? 515 : 470);
    popup.events.updated.emit(5, {status: 'loading'});
    assert.equal(doc.activeElement, read);
    assert.equal(warning.hidden, false);
    assert.equal(firefoxActionDescription(popup.root, read), 'Local delivery is allowed. ' + warning.textContent);
    popup.reveal();
    if (priorScroll) assert.equal(scroll.scrollTop, oldPosition, 'deliberate reading does not reacquire its old position');
    else {
      containsAction(read, warning, 389);
      containsAction(read, statement, 389);
      if (!narrow) containsAction(pair, warning, 389);
      const settled = scroll.scrollTop;
      popup.reveal(); assert.equal(scroll.scrollTop, settled);
      for (const disclosure of ['closed', 'opened and closed']) {
        assert.equal(popup.nextTabTarget(), pair);
        startTab(popup); popup.travelTo(pair);
        // Native sequential focus can expose the summary before key release.
        if (narrow) { scroll.scrollTop = 131; view.dispatchEvent(new Event('scroll')); }
        releaseTab(popup, pair); popup.reveal();
        assert.ok(pair.getBoundingClientRect().bottom + 5 <= 389);
        if (!narrow) containsAction(pair, warning, 389);
        if (disclosure === 'opened and closed') {
          for (const open of [true, false]) {
            popup.dispatch('keydown', {key: 'Enter', target: pair, isTrusted: true});
            pair.parentElement.open = open;
            popup.dispatch('keyup', {key: 'Enter', target: pair, isTrusted: true});
            popup.reveal();
          }
        }
        assert.equal(popup.nextTabTarget('backward'), read);
        startTab(popup, true); popup.travelTo(read); releaseTab(popup, read, true); popup.reveal();
        assert.equal(doc.activeElement, read);
        containsAction(read, warning, 389); containsAction(read, statement, 389);
        if (!narrow) containsAction(pair, warning, 389);
      }
    }
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
    assert.equal(warning.getAttribute('aria-live'), null);
  });
});

test('explicit replacement Read accounts for observed layout displacement and retires interrupted reveals', async t => {
  for (const [mode, displacement] of [['zero', 0], ['partial', 131], ['full', 262], ['native already corrected', -128],
    ...['scroll', 'wheel', 'touchmove', 'pointerdown', 'dragstart', 'keydown', 'selection', 'focus and back', 'blur', 'hidden', 'grant loss', 'dispose']
      .map(change => [change, 131])]) await t.test(mode, async subtest => {
    const removed = event();
    let grants = firefoxGrants;
    const {popup, doc, view, scroll, read, send, warning, pair, statement, role, company, origin, elements, box} = await mountCurrentDecision(subtest, {
      permission: {onRemoved: removed, async getAll() { return grants; }},
    });
    box(warning, 218, 234); box(read, 240, 300);
    box(statement, 310, 375); box(pair, 400, 460);
    send.focus(); popup.events.updated.emit(5, {status: 'loading'}); popup.reveal();
    assert.equal(warning.hidden, false);
    popup.tab(); assert.equal(doc.activeElement, pair);
    // Ordinary help reading, then the explicit reverse travel and pointer
    // or keyboard activation of the same original Read.
    scroll.scrollTop = 218; view.dispatchEvent(new Event('scroll'));
    popup.tab('backward'); assert.equal(doc.activeElement, read);
    popup.reveal();
    const before = scroll.scrollTop;
    assert.ok(before > 0);
    const panel = elements.get('read-panel'), setAttribute = panel.setAttribute;
    let layoutChanges = 0;
    panel.setAttribute = function (attribute, value) {
      setAttribute.call(this, attribute, value);
      if (attribute === 'data-preview' && value === 'true') {
        layoutChanges++;
        box(read, 95, 155); box(role, 166, 205); box(company, 209, 250); box(origin, 255, 290);
        // Simulate one native anchoring adjustment during the synchronous
        // publication, with the corresponding notification arriving later.
        scroll.scrollTop = Math.max(0, scroll.scrollTop + displacement);
      }
    };
    popup.setListing({...observation, title: 'Water Quality Analyst', employer: 'Cedar River Lab', excerpt: 'A new synthetic excerpt.'});
    await popup.press('read');
    assert.equal(layoutChanges, 1);
    assert.equal(role.textContent, 'Water Quality Analyst');
    assert.equal(company.textContent, 'Cedar River Lab');
    assert.equal(warning.hidden, true);
    assert.equal(doc.activeElement, read);
    if (mode === 'scroll') { scroll.scrollTop += 17; view.dispatchEvent(new Event('scroll')); }
    if (['wheel', 'touchmove', 'pointerdown', 'dragstart', 'keydown'].includes(mode)) popup.dispatch(mode, {isTrusted: true});
    if (mode === 'selection') {
      doc.getSelection = () => ({isCollapsed: false}); doc.dispatchEvent(new Event('selectionchange'));
      doc.getSelection = () => ({isCollapsed: true});
    }
    if (mode === 'focus and back') { pair.focus(); read.focus(); }
    if (mode === 'blur') view.dispatchEvent(new Event('blur'));
    if (mode === 'hidden') { doc.hidden = true; doc.dispatchEvent(new Event('visibilitychange')); }
    if (mode === 'grant loss') { grants = {permissions: [], data_collection: []}; removed.emit(); await flush(); }
    if (mode === 'dispose') popup.controller.dispose();
    const unsettled = scroll.scrollTop;
    view.dispatchEvent(new Event('scroll'));
    popup.reveal();
    if (['zero', 'partial', 'full', 'native already corrected'].includes(mode)) {
      assert.equal(scroll.scrollTop, Math.min(unsettled, 90), 'correct only the residual displacement after publication');
      for (const node of [role, company, origin]) containsAction(read, node, 389);
    } else assert.equal(scroll.scrollTop, unsettled, 'the intervening interaction retires the pending correction');
    const settled = scroll.scrollTop;
    view.dispatchEvent(new Event('scroll')); popup.reveal();
    assert.equal(scroll.scrollTop, settled);
    assert.equal(popup.reads.length, 2);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('completed immediate Send keeps owned resize and permission recovery until intervening reading input', async t => {
  for (const transition of ['resize', 'permission loss']) for (const interruption of ['none', 'wheel', 'scroll']) {
    await t.test(`${transition}, ${interruption}`, async subtest => {
      const removed = event();
      let grants = firefoxGrants;
      const {popup, doc, view, scroll, read, send, destination, statement, box} = await mountCurrentDecision(subtest, {
        permission: {onRemoved: removed, async getAll() { return grants; }},
      });
      const resizing = transition === 'resize';
      box(destination, resizing ? 180 : 460, resizing ? 260 : 540);
      box(statement, resizing ? 265 : 545, resizing ? 280 : 585);
      box(send, resizing ? 286 : 716, resizing ? 330 : 760);
      read.focus();
      assert.equal(popup.nextTabTarget(), send);
      startTab(popup); popup.travelTo(send);
      if (!resizing) { scroll.scrollTop = 529; view.dispatchEvent(new Event('scroll')); }
      releaseTab(popup, send); popup.reveal();
      assert.equal(scroll.scrollTop, resizing ? 0 : 460);
      containsAction(send, destination, 389);
      if (interruption === 'wheel') popup.dispatch('wheel', {isTrusted: true});
      if (interruption === 'scroll') { scroll.scrollTop += 12; view.dispatchEvent(new Event('scroll')); }
      const priorPosition = scroll.scrollTop;
      if (resizing) {
        doc.documentElement.clientHeight = view.visualViewport.height = 300;
        view.dispatchEvent(new Event('resize'));
        assert.equal(doc.activeElement, send);
      } else {
        // The permission explanation now follows the remaining Read action.
        box(statement, 160, 220);
        grants = {permissions: [], data_collection: []};
        removed.emit(); await flush();
        assert.equal(send.closest('[hidden]') !== null, true);
        assert.equal(doc.activeElement, read);
      }
      popup.reveal();
      if (interruption === 'none') {
        assert.equal(scroll.scrollTop, resizing ? 35 : 90);
        if (resizing) containsAction(send, destination, 300);
        else containsAction(read, statement, 389);
      } else assert.equal(scroll.scrollTop, priorPosition, 'deliberate reading retires the completed action position');
      const settled = scroll.scrollTop;
      view.dispatchEvent(new Event('scroll')); popup.reveal();
      assert.equal(scroll.scrollTop, settled);
      assert.equal(popup.reads.length, 1);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('new reading input retires the permission handoff after completed Send travel', async t => {
  const routes = ['none', 'Shift', 'prevented Tab', 'wheel', 'pointerdown', 'dragstart', 'touchmove',
    'selection at paint', 'selection then collapse', 'blur and return', 'hide and return', 'scroll and return'];
  for (const [route, delayed] of [...routes.map(route => [route, false]),
    ...['none', 'Shift', 'selection then collapse'].map(route => [route, true])]) {
    await t.test(`${route}${delayed ? ', delayed permission readback' : ''}`, async subtest => {
      const removed = event(), added = event(), readback = deferred();
      const off = {permissions: [], data_collection: []};
      subtest.after(() => readback.resolve(off));
      let withdrawing = false;
      const {popup, doc, view, scroll, read, send, destination, statement, box} = await mountCurrentDecision(subtest, {
        permission: {onRemoved: removed, onAdded: added,
          async getAll() { return withdrawing ? delayed ? readback.promise : off : firefoxGrants; }},
      });
      box(destination, 460, 540); box(statement, 545, 585); box(send, 716, 760);
      read.focus();
      assert.equal(popup.nextTabTarget(), send);
      startTab(popup); popup.travelTo(send);
      scroll.scrollTop = 529; view.dispatchEvent(new Event('scroll'));
      releaseTab(popup, send); popup.reveal();
      assert.equal(scroll.scrollTop, 460);
      containsAction(send, destination, 389);

      const focusCalls = [], focusRead = read.focus;
      read.focus = function (options) { focusCalls.push(options); focusRead.call(this, options); };
      box(statement, 160, 220);
      withdrawing = true; removed.emit(); await flush();
      assert.equal(doc.activeElement, read);
      assert.notEqual(send.closest('[hidden]'), null);
      assert.deepEqual(focusCalls, [{preventScroll: true}]);
      assert.match(statement.textContent, delayed ? /Checking Firefox delivery permission/ : /^Local delivery is off/);
      assert.equal(scroll.scrollTop, 460);
      assert.ok(read.getBoundingClientRect().bottom < 0, 'the permission reveal still has visible work to do');

      let selected = false;
      doc.getSelection = () => ({isCollapsed: !selected});
      if (route === 'Shift') {
        popup.dispatch('keydown', {key: 'Shift', code: 'ShiftLeft', target: read, shiftKey: true, isTrusted: true});
        popup.dispatch('keyup', {key: 'Shift', code: 'ShiftLeft', target: read, isTrusted: true});
      } else if (route === 'prevented Tab') {
        const prevented = startTab(popup);
        prevented.preventDefault(); releaseTab(popup, read);
      } else if (['wheel', 'pointerdown', 'dragstart', 'touchmove'].includes(route)) {
        popup.dispatch(route, {target: statement, isTrusted: true});
      } else if (route === 'selection at paint' || route === 'selection then collapse') {
        selected = true;
        if (route === 'selection then collapse') {
          doc.dispatchEvent(new Event('selectionchange'));
          selected = false; doc.dispatchEvent(new Event('selectionchange'));
        }
      } else if (route === 'blur and return') {
        doc.focused = false; view.dispatchEvent(new Event('blur'));
        doc.focused = true;
      } else if (route === 'hide and return') {
        doc.hidden = true; doc.dispatchEvent(new Event('visibilitychange'));
        doc.hidden = false; doc.dispatchEvent(new Event('visibilitychange'));
      } else if (route === 'scroll and return') {
        scroll.scrollTop += 12; view.dispatchEvent(new Event('scroll'));
        scroll.scrollTop -= 12; view.dispatchEvent(new Event('scroll'));
      }
      assert.equal(doc.activeElement, read);
      assert.equal(scroll.scrollTop, 460, 'the interruption leaves the same position before paint');
      if (delayed) { readback.resolve(off); await flush(); }
      assert.match(statement.textContent, /^Local delivery is off/);
      const description = read.getAttribute('aria-describedby');
      popup.reveal();
      const expected = route === 'none' ? 90 : 460;
      assert.equal(scroll.scrollTop, expected, 'only uninterrupted permission recovery may reveal Read');
      if (route === 'none') containsAction(read, statement, 389);
      if (route === 'selection at paint') {
        assert.equal(doc.getSelection().isCollapsed, false);
        selected = false; doc.dispatchEvent(new Event('selectionchange'));
      }
      doc.documentElement.clientHeight = view.visualViewport.height = 600;
      view.dispatchEvent(new Event('resize')); popup.reveal();
      assert.equal(scroll.scrollTop, expected, 'resize cannot revive a retired permission reveal');
      added.emit(); await flush(); popup.reveal();
      assert.equal(scroll.scrollTop, expected, 'a later passive permission readback cannot revive it');
      assert.equal(doc.activeElement, read);
      assert.deepEqual(focusCalls, [{preventScroll: true}], 'the original handoff is the only focus assignment');
      assert.equal(read.getAttribute('aria-describedby'), description);
      assert.match(statement.textContent, /^Local delivery is off/);
      assert.notEqual(send.closest('[hidden]'), null);
      assert.equal(popup.reads.length, 1);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('an intervening key retires the queued automatic changed-page reveal through resize and permission refresh', async t => {
  for (const key of ['Shift', 'prevented Tab']) await t.test(key, async subtest => {
    const added = event();
    const {popup, doc, view, scroll, read, send, destination, warning, pair, statement, box} = await mountCurrentDecision(subtest, {
      permission: {onAdded: added},
    });
    box(destination, 460, 540); box(statement, 545, 585); box(send, 716, 760);
    read.focus(); startTab(popup); popup.travelTo(send);
    scroll.scrollTop = 529; view.dispatchEvent(new Event('scroll'));
    releaseTab(popup, send); popup.reveal();
    assert.equal(scroll.scrollTop, 460);
    box(warning, 100, 230); box(read, 240, 300); box(statement, 310, 405); box(pair, 425, 470);
    popup.events.updated.emit(5, {status: 'loading'});
    assert.equal(doc.activeElement, read);
    assert.equal(warning.hidden, false);
    const beforePaint = scroll.scrollTop;
    assert.ok(warning.getBoundingClientRect().top < 0, 'the queued reveal still has visible work to do');
    if (key === 'Shift') {
      popup.dispatch('keydown', {key: 'Shift', code: 'ShiftLeft', target: read, shiftKey: true, isTrusted: true});
      popup.dispatch('keyup', {key: 'Shift', code: 'ShiftLeft', target: read, isTrusted: true});
    } else {
      const prevented = startTab(popup);
      prevented.preventDefault();
      releaseTab(popup, read);
    }
    assert.equal(doc.activeElement, read);
    popup.reveal();
    assert.equal(scroll.scrollTop, beforePaint, 'no late reveal after the newer key');
    doc.documentElement.clientHeight = view.visualViewport.height = 600;
    view.dispatchEvent(new Event('resize')); popup.reveal();
    assert.equal(scroll.scrollTop, beforePaint);
    added.emit(); await flush(); popup.reveal();
    assert.equal(scroll.scrollTop, beforePaint, 'a passive reply cannot revive the cancelled position');
    assert.equal(doc.activeElement, read);
    assert.equal(warning.hidden, false);
    assert.equal(popup.nextTabTarget(), pair);
    startTab(popup); popup.travelTo(pair, {nativeScroll: 100}); releaseTab(popup, pair); popup.reveal();
    assert.equal(doc.activeElement, pair);
    containsAction(pair, warning, 600);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('an unidentified reverse key cannot authorize the narrow changed-page warning reveal', async t => {
  const {popup, doc, view, scroll, read, send, warning, pair, statement, box} = await mountCurrentDecision(t);
  doc.documentElement.clientWidth = 320;
  box(send, 160, 204); send.focus();
  box(warning, 100, 230); box(read, 240, 300); box(statement, 310, 415); box(pair, 455, 515);
  popup.events.updated.emit(5, {status: 'loading'}); popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.equal(popup.nextTabTarget(), pair);
  startTab(popup); popup.travelTo(pair);
  scroll.scrollTop = 131; view.dispatchEvent(new Event('scroll'));
  releaseTab(popup, pair); popup.reveal();
  assert.equal(scroll.scrollTop, 131);
  assert.equal(popup.nextTabTarget('backward'), read);
  popup.tabKey('backward', {key: 'Unidentified', code: 'Tab', location: 0});
  popup.travelTo(read);
  releaseTab(popup, read, true, {key: 'Unidentified'}); popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.equal(scroll.scrollTop, 131);
  assert.ok(warning.getBoundingClientRect().top < 0, 'retain the literal incomplete outcome');
  assert.ok(read.getBoundingClientRect().top >= 5);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});

// The browser supplies the default summary activation, its trusted click and
// subsequent toggle notice. Neither the mounted product nor the fixture asks
// the summary to take focus again.
function nativeNodeEvent(popup, target, type, properties = {}) {
  const notice = popup.dispatch(type, {target, isTrusted: true, ...properties});
  const listener = target.listeners.get(type);
  if (listener) {
    Object.defineProperty(notice, 'currentTarget', {value: target});
    listener.call(target, notice);
  }
  return notice;
}

function keyboardHelp(popup, pair, key, {cancel = false, contract = () => {}} = {}) {
  const details = pair.parentElement;
  const old = details.open;
  const properties = {key, code: key === ' ' ? 'Space' : 'Enter', location: 0,
    repeat: false, shiftKey: false, altKey: false, ctrlKey: false, metaKey: false, isComposing: false};
  assert.ok(popup.doc.activeElement === pair, 'keyboard help begins on its actual focused summary');
  const press = nativeNodeEvent(popup, pair, 'keydown', properties);
  if (cancel) press.preventDefault();
  const activate = () => {
    if (!nativeNodeEvent(popup, pair, 'click', {detail: 0, button: 0}).defaultPrevented) {
      details.open = !old;
      contract();
    }
  };
  if (key === 'Enter' && !press.defaultPrevented) activate();
  const release = nativeNodeEvent(popup, pair, 'keyup', properties);
  if (key === ' ' && !press.defaultPrevented && !release.defaultPrevented) activate();
  if (details.open !== old) {
    nativeNodeEvent(popup, details, 'toggle', {oldState: old ? 'open' : 'closed', newState: details.open ? 'open' : 'closed'});
  }
}

async function narrowChangedReturn(t, {fractional = false, fitting = false, permission = {}} = {}) {
  const fixture = await mountCurrentDecision(t, {permission});
  const {popup, doc, view, scroll, read, send, destination, statement, warning, pair, box} = fixture;
  doc.documentElement.clientWidth = 320;
  pair.parentElement.open = false;
  box(destination, 460, 540); box(statement, 545, 585); box(send, 716, 760);
  read.focus(); startTab(popup); popup.travelTo(send, {nativeScroll: 529});
  view.dispatchEvent(new Event('scroll')); releaseTab(popup, send); popup.reveal();
  assert.equal(scroll.scrollTop, 460);
  containsAction(send, destination, 389);
  box(warning, 97.25, 235); box(read, 244, 307); box(statement, 318, 406.625);
  box(pair, fitting ? 415 : 416, fitting ? 480 : fractional ? 502.09375 : 502);
  popup.events.updated.emit(5, {status: 'loading'}); popup.reveal();
  assert.ok(doc.activeElement === read, 'the changed page returns to Read');
  assert.equal(scroll.scrollTop, 97);
  containsAction(read, warning, 389); containsAction(read, statement, 389);
  assert.equal(firefoxActionDescription(popup.root, read), 'Local delivery is allowed. ' + warning.textContent);
  read.focus = () => assert.fail('native travel requires no second Read focus');
  pair.focus = () => assert.fail('native travel requires no second summary focus');
  assert.ok(popup.nextTabTarget() === pair, 'pairing is the adjacent enabled target');
  startTab(popup); popup.travelTo(pair, {nativeScroll: fitting ? 97 : 118});
  view.dispatchEvent(new Event('scroll')); releaseTab(popup, pair); popup.reveal();
  assert.ok(doc.activeElement === pair, 'native Tab reaches the pairing summary');
  return fixture;
}

test('the retained changed-page decision reflects only the current allowed Firefox answer after pairing help', async t => {
  const added = event(), removed = event();
  const off = {permissions: [], data_collection: []};
  let grants = firefoxGrants, unavailable = false;
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    onAdded: added, onRemoved: removed,
    async getAll() {
      if (unavailable) throw new Error('permission read unavailable');
      return grants;
    },
    async request() { assert.fail('help and passive changes must not request permission'); },
  }});
  const {elements, root} = popup;
  const [read, send, warning] = ['read', 'send', 'changed-page-warning'].map(id => elements.get(id));
  const [allow, statement] = root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  const pair = root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
  send.focus();
  popup.events.updated.emit(5, {status: 'loading'}); popup.reveal();
  assert.equal(popup.doc.activeElement, read);
  const reason = warning.textContent;
  assert.equal(reason, 'The page changed. Open the listing you want and read it again.');
  const observed = [];
  const observe = (step, answer, allowHidden) => {
    assert.equal(warning.hidden, false);
    assert.equal(warning.textContent, reason);
    assert.match(statement.textContent, answer);
    assert.equal(allow.hidden, allowHidden);
    assert.notEqual(send.closest('[hidden]'), null, 'the changed listing still needs to be read again');
    assert.equal(read.getAttribute('aria-disabled'), 'false');
    observed.push([step, statement.getAttribute('data-allowed')]);
  };

  observe('changed page', /^Local delivery is allowed\.$/, true);
  pair.focus();
  keyboardHelp(popup, pair, 'Enter'); popup.reveal();
  assert.equal(pair.parentElement.open, true);
  keyboardHelp(popup, pair, ' '); popup.reveal();
  assert.equal(pair.parentElement.open, false);
  observe('after help', /^Local delivery is allowed\.$/, true);
  assert.equal(firefoxActionDescription(popup.root, read), 'Local delivery is allowed. ' + reason);

  grants = off;
  removed.emit();
  observe('revocation readback', /^Checking Firefox delivery permission/, true);
  await flush(); popup.reveal();
  observe('revoked', /^Local delivery is off/, false);

  unavailable = true;
  removed.emit();
  await flush(); popup.reveal();
  observe('unavailable', /^Firefox delivery permission is unavailable/, true);

  unavailable = false; grants = firefoxGrants;
  added.emit();
  observe('renewal readback', /^Checking Firefox delivery permission/, true);
  await flush(); popup.reveal();
  observe('renewed', /^Local delivery is allowed\.$/, true);
  assert.equal(firefoxActionDescription(popup.root, read), 'Local delivery is allowed. ' + reason);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
  assert.deepEqual(observed, [
    ['changed page', 'true'], ['after help', 'true'], ['revocation readback', null], ['revoked', null],
    ['unavailable', null], ['renewal readback', null], ['renewed', 'true'],
  ]);
});

test('changing the Firefox presentation hint cannot grant delivery or change the permission dismissal', async t => {
  const added = event();
  const off = {permissions: [], data_collection: []};
  let grants = off, requests = 0;
  const popup = await mountDeliveryPopup(t, {}, {firefoxPermission: {
    onAdded: added, async getAll() { return grants; },
    async request() { requests++; throw new Error('dialog closed'); },
  }});
  const {elements, root} = popup;
  const [allow, statement] = root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  const send = elements.get('send');
  assert.equal(statement.getAttribute('data-allowed'), null);
  assert.match(statement.textContent, /^Local delivery is off/);
  statement.setAttribute('data-allowed', 'true');
  assert.notEqual(send.closest('[hidden]'), null);
  assert.equal(allow.hidden, false);
  await popup.press('send');
  assert.deepEqual(popup.calls, ['load'], 'forging the hint cannot pass the mounted Send guard');

  allow.focus();
  allow.listeners.get('click')({isTrusted: true});
  await flush(); popup.reveal();
  assert.equal(requests, 1);
  assert.equal(popup.doc.activeElement, allow);
  assert.equal(allow.hidden, false);
  assert.equal(allow.disabled, false);
  assert.match(statement.textContent, /^Local delivery is off\. You can still read listings/);
  assert.notEqual(send.closest('[hidden]'), null);
  const afterDismissal = statement.getAttribute('data-allowed');

  grants = firefoxGrants;
  added.emit(); await flush(); popup.reveal();
  assert.equal(allow.hidden, true);
  assert.equal(send.closest('[hidden]'), null);
  assert.equal(statement.textContent, 'Local delivery is allowed.');
  const afterRenewal = statement.getAttribute('data-allowed');
  statement.removeAttribute('data-allowed');
  send.focus();
  assert.equal(allow.hidden, true);
  assert.equal(send.closest('[hidden]'), null);
  assert.match(firefoxActionDescription(root, send), /^Local delivery is allowed\./);
  popup.view.dispatchEvent(new Event('pagehide'));
  assert.equal(added.size(), 0);
  assert.equal(requests, 1);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
  assert.deepEqual([afterDismissal, afterRenewal], [null, 'true']);
});

test('a fractional last edge of the pairing summary is included on completed forward travel', async t => {
  const {popup, scroll, pair} = await narrowChangedReturn(t, {fractional: true});
  assert.equal(scroll.scrollTop, 119, 'outward rounding includes the fractional last edge of the outline');
  containsAction(pair, pair, 389);
  popup.reveal(); assert.equal(scroll.scrollTop, 119);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});

test('physical shifted Tab returns from the collapsed pairing summary only with its matching named release', async t => {
  const routes = ['Shift released first', 'Tab released first after help', 'already fitting group', 'wrong physical code',
    'wrong location', 'untrusted press', 'modified press', 'composing', 'repeat', 'prevented press', 'unlinked arrival',
    'untrusted arrival', 'late arrival', 'mismatched release', 'prevented release', 'later key', 'selection then collapse',
    'independent scroll', 'reopened help', 'lost permission'];
  for (const route of routes) await t.test(route, async subtest => {
    const removed = event();
    let grants = firefoxGrants;
    const fitting = route === 'already fitting group';
    const {popup, doc, view, scroll, read, warning, pair, statement} = await narrowChangedReturn(subtest, {fitting, permission: {
      onRemoved: removed, async getAll() { return grants; },
    }});
    assert.equal(scroll.scrollTop, fitting ? 97 : 118);
    containsAction(pair, pair, 389);
    if (route === 'Tab released first after help') {
      keyboardHelp(popup, pair, 'Enter'); popup.reveal();
      assert.equal(pair.parentElement.open, true);
      scroll.scrollTop = 119; view.dispatchEvent(new Event('scroll')); popup.reveal();
      keyboardHelp(popup, pair, ' '); popup.reveal();
      assert.equal(pair.parentElement.open, false);
      assert.equal(scroll.scrollTop, 119, 'a fitting keyboard collapse keeps the position after help');
    }
    const initial = scroll.scrollTop;
    assert.ok(popup.nextTabTarget('backward') === read, 'Read is the adjacent reverse target');
    popup.dispatch('keydown', {key: 'Shift', code: 'ShiftLeft', location: 1, shiftKey: true, target: pair, isTrusted: true});
    const location = route === 'wrong location' ? 1 : 0;
    const press = popup.tabKey('backward', {key: 'Unidentified', code: route === 'wrong physical code' ? 'KeyT' : 'Tab',
      location, repeat: route === 'repeat', isTrusted: route !== 'untrusted press',
      altKey: route === 'modified press', ctrlKey: false, metaKey: false, isComposing: route === 'composing'});
    if (route === 'prevented press') press.preventDefault();
    popup.reveal();
    assert.equal(scroll.scrollTop, initial, 'the physical press alone must never move the warning');
    if (route === 'late arrival') await nextTask();
    popup.travelTo(read, {related: route !== 'unlinked arrival', trusted: route !== 'untrusted arrival'});
    if (route === 'Shift released first') {
      popup.reveal();
      assert.equal(scroll.scrollTop, initial, 'reciprocal arrival still needs its matching release');
    }
    const shiftUp = () => popup.dispatch('keyup', {key: 'Shift', code: 'ShiftLeft', location: 1,
      shiftKey: false, target: read, isTrusted: true});
    if (route !== 'Tab released first after help') shiftUp();
    const release = releaseTab(popup, read, route === 'Tab released first after help', {
      location: route === 'mismatched release' ? 2 : location,
    });
    if (route === 'Tab released first after help') shiftUp();
    if (route === 'prevented release') release.preventDefault();
    if (route === 'later key') popup.dispatch('keydown', {key: 'PageDown', code: 'PageDown', target: read, isTrusted: true});
    if (route === 'selection then collapse') {
      doc.getSelection = () => ({isCollapsed: false}); doc.dispatchEvent(new Event('selectionchange'));
      doc.getSelection = () => ({isCollapsed: true}); doc.dispatchEvent(new Event('selectionchange'));
    }
    if (route === 'independent scroll') { scroll.scrollTop += 12; view.dispatchEvent(new Event('scroll')); }
    if (route === 'reopened help') {
      pair.parentElement.open = true;
      nativeNodeEvent(popup, pair.parentElement, 'toggle', {oldState: 'closed', newState: 'open'});
    }
    if (route === 'lost permission') { grants = {permissions: [], data_collection: []}; removed.emit(); await flush(); }
    const beforePaint = scroll.scrollTop;
    popup.reveal();
    const completed = route === 'Shift released first' || route === 'Tab released first after help' || fitting;
    if (completed) {
      assert.equal(scroll.scrollTop, 97, 'the completed native reverse journey restores only the clipped warning group');
      containsAction(read, warning, 389); containsAction(read, statement, 389);
      assert.equal(firefoxActionDescription(popup.root, read), 'Local delivery is allowed. ' + warning.textContent);
    } else assert.equal(scroll.scrollTop, beforePaint, 'an unidentified or interrupted journey confers no reveal authority');
    const settled = scroll.scrollTop;
    popup.reveal(); assert.equal(scroll.scrollTop, settled);
    assert.ok(doc.activeElement === read, 'native reverse travel retains Read focus');
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('a forward physical unidentified Tab cannot reveal the ordinary Send context', async t => {
  const {popup, doc, view, scroll, read, send, destination, statement, box} = await mountCurrentDecision(t);
  box(destination, 460, 540); box(statement, 545, 585); box(send, 716, 760);
  read.focus();
  popup.tabKey('forward', {key: 'Unidentified', code: 'Tab', location: 0});
  popup.travelTo(send, {nativeScroll: 529}); view.dispatchEvent(new Event('scroll'));
  releaseTab(popup, send); popup.reveal();
  assert.ok(doc.activeElement === send, 'the ordinary browser travel keeps Send focused');
  assert.equal(scroll.scrollTop, 529);
  assert.ok(destination.getBoundingClientRect().top < 0);
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});

test('the unidentified reverse journey before a changed-page recovery cannot reveal other Read context', async t => {
  const popup = await mountDeliveryPopup(t, {}, {readInitially: false, flow: false, firefoxPermission: {
    async getAll() { return firefoxGrants; }, async request() { assert.fail('reading help cannot request permission'); },
  }});
  const {doc, view, scroll, elements} = popup;
  doc.documentElement.clientHeight = view.visualViewport.height = 389;
  doc.documentElement.clientWidth = 352;
  const read = elements.get('read'), warning = elements.get('changed-page-warning');
  const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
  const statement = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission')
    .children.find(node => node.id === 'local-delivery-status');
  assert.ok(elements.get('send').closest('[hidden]') !== null, 'there is no enabled Send before the first Read');
  documentBox(read, scroll, 165, 225); documentBox(statement, scroll, 395, 450); documentBox(pair, scroll, 455, 515);
  pair.parentElement.open = false;
  read.focus();
  assert.ok(popup.nextTabTarget() === pair, 'the pre-Read pairing summary is adjacent');
  startTab(popup); popup.travelTo(pair, {nativeScroll: 131});
  view.dispatchEvent(new Event('scroll')); releaseTab(popup, pair); popup.reveal();
  assert.equal(scroll.scrollTop, 131);
  assert.ok(doc.activeElement === pair, 'ordinary Tab reaches the summary before Read');
  // A later deliberate Page Up leaves the summary below the viewport while
  // Read is already visible. The next native reverse journey is stationary.
  popup.dispatch('keydown', {key: 'PageUp', code: 'PageUp', target: pair, isTrusted: true});
  scroll.scrollTop = 0; view.dispatchEvent(new Event('scroll'));
  popup.dispatch('keyup', {key: 'PageUp', code: 'PageUp', target: pair, isTrusted: true}); popup.reveal();
  assert.equal(scroll.scrollTop, 0);
  assert.ok(doc.activeElement === pair, 'deliberate reading retains the summary focus');
  assert.ok(popup.nextTabTarget('backward') === read, 'the pre-Read reverse target is adjacent');
  popup.tabKey('backward', {key: 'Unidentified', code: 'Tab', location: 0});
  popup.travelTo(read); releaseTab(popup, read, true); popup.reveal();
  assert.ok(doc.activeElement === read, 'native reverse travel reaches Read');
  assert.equal(scroll.scrollTop, 0);
  assert.ok(statement.getBoundingClientRect().top > 389);
  assert.equal(warning.hidden, true);
  assert.equal(popup.reads.length, 0);
  assert.deepEqual(popup.calls, ['load']);
});

test('a real keyboard collapse reveals only its still focused summary after scrolling open help before Read', async t => {
  for (const route of ['Enter opens, Space closes', 'Space opens, Enter closes', 'already fits', 'prevented close',
    'scripted close', 'reopened', 'later wheel and scroll', 'selection then collapse', 'focus and back']) await t.test(route, async subtest => {
    const popup = await mountDeliveryPopup(subtest, {}, {readInitially: false, flow: false, firefoxPermission: {
      async getAll() { return firefoxGrants; }, async request() { assert.fail('reading help cannot request permission'); },
    }});
    const {doc, view, scroll, elements} = popup;
    doc.documentElement.clientWidth = 352;
    doc.documentElement.clientHeight = view.visualViewport.height = 389;
    const read = elements.get('read');
    const pair = popup.root.children.find(node => node.className === 'local-delivery-disclosure').children[0].children[0];
    const details = pair.parentElement;
    details.open = false;
    Object.defineProperty(scroll, 'scrollHeight', {get: () => details.open ? 1370 : 1024});
    scroll.clientHeight = 389;
    documentBox(read, scroll, 165, 225);
    documentBox(pair, scroll, 423.6875, 510.15625);
    read.focus();
    assert.ok(popup.nextTabTarget() === pair, 'pairing is adjacent before Read');
    startTab(popup); popup.travelTo(pair, {nativeScroll: 128}); view.dispatchEvent(new Event('scroll'));
    releaseTab(popup, pair); popup.reveal();
    assert.ok(doc.activeElement === pair, 'native Tab reaches the summary');
    assert.equal(scroll.scrollTop, 128);
    containsAction(pair, pair, 389);
    pair.focus = () => assert.fail('closing details retains the existing summary focus');
    const spaceFirst = route === 'Space opens, Enter closes';
    keyboardHelp(popup, pair, spaceFirst ? ' ' : 'Enter'); popup.reveal();
    assert.equal(details.open, true);
    assert.equal(scroll.scrollTop, 128);
    if (route !== 'already fits') for (const position of [410, 710, 981]) {
      const pageKey = {key: 'PageDown', code: 'PageDown', location: 0, target: pair, isTrusted: true};
      popup.dispatch('keydown', pageKey);
      scroll.scrollTop = position; view.dispatchEvent(new Event('scroll'));
      popup.dispatch('keyup', pageKey); popup.reveal();
      assert.equal(scroll.scrollTop, position, 'open help remains normally scrollable');
      assert.ok(doc.activeElement === pair, 'reading open help retains the focus owner');
    }
    const contract = () => {
      scroll.scrollTop = Math.min(scroll.scrollTop, scroll.scrollHeight - scroll.clientHeight);
      view.dispatchEvent(new Event('scroll'));
    };
    if (route === 'scripted close') {
      details.open = false; contract();
      nativeNodeEvent(popup, details, 'toggle', {oldState: 'open', newState: 'closed'});
    } else keyboardHelp(popup, pair, spaceFirst ? 'Enter' : ' ', {cancel: route === 'prevented close', contract});
    assert.equal(details.open, route === 'prevented close');
    const native = route === 'already fits' ? 128 : route === 'prevented close' ? 981 : 635;
    assert.equal(scroll.scrollTop, native, 'the real contraction precedes the popup reveal');
    if (native === 635) assert.ok(pair.getBoundingClientRect().bottom < 0);
    if (route === 'reopened') keyboardHelp(popup, pair, 'Enter');
    if (route === 'later wheel and scroll') {
      popup.dispatch('wheel', {target: details, isTrusted: true}); scroll.scrollTop = 621; view.dispatchEvent(new Event('scroll'));
    }
    if (route === 'selection then collapse') {
      doc.getSelection = () => ({isCollapsed: false}); doc.dispatchEvent(new Event('selectionchange'));
      doc.getSelection = () => ({isCollapsed: true}); doc.dispatchEvent(new Event('selectionchange'));
    }
    if (route === 'focus and back') { popup.travelTo(read); popup.travelTo(pair); }
    const beforePaint = scroll.scrollTop;
    popup.reveal();
    if (route.includes('opens,')) {
      assert.equal(scroll.scrollTop, 418, 'only reveal the missing top part of the summary and outline');
      containsAction(pair, pair, 389);
    } else assert.equal(scroll.scrollTop, beforePaint, 'a fitting, cancelled or superseded collapse never changes a reading position');
    const settled = scroll.scrollTop;
    popup.reveal(); assert.equal(scroll.scrollTop, settled);
    assert.ok(doc.activeElement === pair, 'the summary retains focus after collapse');
    assert.equal(elements.get('changed-page-warning').hidden, true);
    assert.equal(elements.get('preview').hidden, true);
    assert.equal(popup.reads.length, 0);
    assert.deepEqual(popup.calls, ['load']);
  });
});

function nativeFreshIdentity(popup, {nativePosition = 0, longSource = false} = {}) {
  const {elements, scroll} = popup;
  const panel = elements.get('read-panel'), setAttribute = panel.setAttribute;
  let published = 0;
  panel.setAttribute = function (attribute, value) {
    setAttribute.call(this, attribute, value);
    if (attribute === 'data-preview' && value === 'true') {
      published++;
      for (const [id, top, bottom] of [['read', 95.25, 155.25], ['role', 166, 232], ['company', 241, 290],
        ['origin', 300, longSource ? 570 : 394.296875]]) documentBox(elements.get(id), scroll, top, bottom);
      // Publication contracts the header. Observe the actual native offset,
      // including its delayed notification, rather than adding a second shift.
      scroll.scrollTop = nativePosition;
    }
  };
  return () => published;
}

test('the first fresh Chromium Read includes the complete fitting source before any later reading input', async t => {
  for (const route of ['fractional source edge', 'partial native adjustment', 'native already fits', 'overlong source',
    'later wheel', 'independent scroll', 'selection then collapse', 'newer key', 'superseded']) await t.test(route, async subtest => {
    const {popup, doc, view, scroll, read, send, destination, role, company, origin, warning, elements, box} =
      await mountCurrentDecision(subtest, {firefox: false});
    doc.documentElement.clientWidth = 320;
    const status = elements.get('status');
    const originalSource = origin.textContent;
    box(destination, 450, 530); box(send, 666, 710);
    read.focus(); startTab(popup); popup.travelTo(send, {nativeScroll: 484});
    view.dispatchEvent(new Event('scroll')); releaseTab(popup, send); popup.reveal();
    assert.equal(scroll.scrollTop, 450);
    containsAction(send, destination, 389);
    box(read, 79, 139); box(status, 146, 250);
    popup.setDocument('document-b');
    popup.events.updated.emit(5, {status: 'loading'}); popup.reveal();
    assert.ok(doc.activeElement === read, 'the changed Chromium page returns to Read');
    assert.equal(scroll.scrollTop, 74);
    assert.equal(warning.hidden, true);
    assert.equal(status.textContent, 'The page changed. Open the listing you want and read it again.');
    assert.equal(elements.get('preview').hidden, true);
    read.focus = () => assert.fail('refreshing an explicitly chosen Read needs no second focus');
    const nativePosition = route === 'native already fits' ? 6 : route === 'partial native adjustment' ? 3 : 0;
    const published = nativeFreshIdentity(popup, {nativePosition, longSource: route === 'overlong source'});
    popup.setListing({...observation, title: 'Water Quality Analyst', employer: 'Cedar River Lab', excerpt: 'A new synthetic excerpt.'});
    await popup.press('read');
    assert.equal(published(), 1);
    assert.equal(role.textContent, 'Water Quality Analyst');
    assert.equal(company.textContent, 'Cedar River Lab');
    assert.equal(origin.textContent, originalSource);
    assert.equal(elements.get('preview').hidden, false);
    assert.equal(scroll.scrollTop, nativePosition);
    view.dispatchEvent(new Event('scroll'));
    if (route === 'later wheel') popup.dispatch('wheel', {target: role, isTrusted: true});
    if (route === 'independent scroll') { scroll.scrollTop = 2; view.dispatchEvent(new Event('scroll')); }
    if (route === 'selection then collapse') {
      const selected = {isCollapsed: false, anchorNode: role, anchorOffset: 9, focusNode: role, focusOffset: 1};
      doc.getSelection = () => selected; doc.dispatchEvent(new Event('selectionchange'));
      assert.equal(role.textContent.slice(selected.focusOffset, selected.anchorOffset), 'ater Qua');
      doc.getSelection = () => ({isCollapsed: true}); doc.dispatchEvent(new Event('selectionchange'));
    }
    if (route === 'newer key') popup.dispatch('keydown', {key: 'PageDown', code: 'PageDown', target: read, isTrusted: true});
    if (route === 'superseded') { popup.setDocument('document-c'); popup.events.updated.emit(5, {status: 'loading'}); }
    const beforePaint = scroll.scrollTop;
    popup.reveal();
    if (['fractional source edge', 'partial native adjustment', 'native already fits'].includes(route)) {
      assert.equal(scroll.scrollTop, 6, 'include the whole source with the smallest outward-rounded residual movement');
      for (const node of [role, company, origin]) containsAction(read, node, 389);
    } else if (route === 'overlong source') {
      assert.equal(scroll.scrollTop, beforePaint, 'an overlong source must not displace a fitting action and role');
      containsAction(read, role, 389); containsAction(read, company, 389);
      assert.ok(origin.getBoundingClientRect().bottom > 389);
    } else assert.equal(scroll.scrollTop, beforePaint, 'later reading input or a replacement document retires the pending reveal');
    const settled = scroll.scrollTop;
    view.dispatchEvent(new Event('scroll')); popup.reveal(); assert.equal(scroll.scrollTop, settled);
    assert.ok(doc.activeElement === read, 'the explicit new Read retains focus');
    assert.equal(warning.hidden, true);
    assert.equal(elements.get('preview').hidden, route === 'superseded');
    assert.equal(popup.reads.length, 2);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('the first ordinary Chromium Read retains its original action position without a changed-page identity reveal', async t => {
  const popup = await mountDeliveryPopup(t, {}, {readInitially: false, flow: false});
  const {doc, view, scroll, elements} = popup;
  doc.documentElement.clientWidth = 320;
  doc.documentElement.clientHeight = view.visualViewport.height = 389;
  const read = elements.get('read'), origin = elements.get('origin');
  read.focus();
  nativeFreshIdentity(popup);
  await popup.press('read'); popup.reveal();
  assert.equal(scroll.scrollTop, 0);
  containsAction(read, read, 389);
  assert.ok(origin.getBoundingClientRect().bottom > 389);
  assert.ok(doc.activeElement === read, 'ordinary first Read retains focus');
  assert.equal(popup.reads.length, 1);
  assert.deepEqual(popup.calls, ['load']);
});

// Join the real popup controller and delivery broker through the same mocked
// Firefox message boundary. Native replies are controlled data, not a native
// host or an installed Firefox background lifecycle.
const recoveryId = n => '123e4567-e89b-42d3-a456-' + String(n).padStart(12, '0');
const recoveryEmpty = {state: 'EMPTY', checkedAt};
const recoveryOther = {state: 'OTHER', checkedAt};
const recoveryGrant = recoveryId(801), replacementGrant = recoveryId(802);
const earlierReceipt = recoveryId(901), recoveredReceipt = recoveryId(902);
const recoveryListing = {...observation, title: 'Synthetic materials analyst', employer: 'Synthetic laboratory',
  excerpt: 'A distinct reviewed listing for the local fixture.'};
const recoveryAnswer = (request, outcome, extra = {}) => ({
  version: 1, kind: request.kind + '_RESULT', operationId: request.operationId,
  exchangeId: request.exchangeId, payloadSha256: request.payloadSha256,
  ...(request.kind === 'STATUS' ? {currentSlot: recoveryEmpty} : {}), outcome, ...extra,
});

async function mountRetryRecoveryHistory(t, history = 'missing') {
  const requests = [], writes = [], actions = [], replies = [], faults = [], removed = event(), added = event();
  const response = deferred(), recoveryStarted = deferred();
  let api, broker, stored = null, serial = 100, allowed = true, a, b;
  let nativeRetry = false, recovering = false;
  const storage = {
    readRecord: async () => structuredClone(stored),
    writeRecord: async value => { stored = structuredClone(value); writes.push(structuredClone(value)); },
  };
  function nativeReply(request) {
    requests.push(structuredClone(request));
    try {
      if (!a) {
        assert.equal(request.kind, 'SUBMIT');
        a = request;
        return recoveryAnswer(request, 'COMMITTED', {
          commitReceiptId: earlierReceipt, committedExchangeId: a.exchangeId,
        });
      }
      if (!b && request.kind === 'STATUS') {
        assert.equal(request.operationId, a.operationId);
        assert.equal(request.payloadSha256, a.payloadSha256);
        return recoveryAnswer(request, 'RECORDED_FOR_THIS_SEND', {
          commitReceiptId: earlierReceipt, committedExchangeId: a.exchangeId,
        });
      }
      if (!b) {
        assert.equal(request.kind, 'SUBMIT');
        assert.notEqual(request.operationId, a.operationId);
        assert.notEqual(request.payloadSha256, a.payloadSha256);
        b = request;
        // The inbox was empty at A's Check, but is occupied at B's Send.
        return recoveryAnswer(request, 'OCCUPIED_DIFFERENT');
      }
      assert.equal(request.operationId, b.operationId);
      assert.equal(request.payloadSha256, b.payloadSha256);
      if (request.kind === 'SUBMIT') {
        assert.equal(recovering, false);
        assert.equal(nativeRetry, false);
        assert.notEqual(history, 'missing');
        assert.deepEqual(request, {...b, exchangeId: recoveryGrant});
        nativeRetry = true;
        return history === 'lost' ? undefined : recoveryAnswer(request, 'OCCUPIED_DIFFERENT');
      }
      assert.equal(request.kind, 'STATUS');
      assert.equal(Object.hasOwn(request, 'payload'), false);
      if (requests.length === 4) {
        return recoveryAnswer(request, 'VERIFIED_EMPTY_NOT_COMMITTED', {retryExchangeId: recoveryGrant});
      }
      assert.equal(recovering, true);
      recoveryStarted.resolve(request);
      return response.promise;
    } catch (error) {
      // The real broker converts transport failures to uncertainty. Preserve
      // any fixture assertion separately so that it cannot produce a false pass.
      faults.push(error);
      throw error;
    }
  }
  const create = (recordStorage = storage) => createDeliveryBroker({
    ...recordStorage, mintId: () => recoveryId(++serial), now: () => Date.parse(checkedAt),
    timeoutMs: 30000, checkCapture: (capture, signal) => captureIsCurrent(api, capture, signal, hasFirefoxTransfer),
    checkStatusPermission: () => hasFirefoxTransfer(api), sendNative: nativeReply,
  });
  const forward = message => {
    actions.push(structuredClone(message));
    return broker(message).then(result => { replies.push({action: message.action, result: structuredClone(result)}); return result; });
  };
  const popup = await mountDeliveryPopup(t, {
    configureApi(value) {
      api = value;
      api.windows.get = async id => ({id, focused: true});
      broker = create();
    },
    load: () => forward({channel: 'listing-delivery', action: 'load'}),
    send: forward, check: forward, retry: forward,
  }, {firefoxPermission: {
    async getAll() { return allowed ? firefoxGrants : {permissions: [], data_collection: []}; },
    async request() { assert.fail('Unexpected permission request'); },
    onRemoved: removed, onAdded: added,
  }});
  t.after(() => { response.resolve(null); assert.deepEqual(faults, []); });
  const get = name => popup.elements.get(name);
  // Retain the actual separate previous-receipt paragraph in the test document.
  const earlier = get('earlier-receipt');
  earlier.textContent = 'An earlier send reached Kareero on this device.';
  get('delivery').append(earlier);
  popup.doc.documentElement.clientHeight = 600;
  const check = get('check'), retry = get('retry'), result = get('delivery-message');
  get('send').focus(); await popup.press('send'); popup.reveal();
  await popup.press('check');
  assert.equal(get('send').hidden, true, 'A is still the current reviewed capture');
  const storageA = structuredClone(stored);
  assert.deepEqual(storageA.receipt, {commitReceiptId: earlierReceipt, committedExchangeId: a.exchangeId});
  popup.setListing(recoveryListing);
  popup.setDocument('document-b');
  popup.events.updated.emit(tab.id, {status: 'loading'});
  get('read').focus(); await popup.press('read'); popup.reveal();
  assert.equal(get('send').hidden, false);
  get('send').focus(); await popup.press('send'); popup.reveal();
  assert.equal(get('role').textContent, recoveryListing.title);
  assert.equal(get('company').textContent, recoveryListing.employer);
  const aReceipt = {
    operationId: a.operationId, payloadSha256: a.payloadSha256, ...storageA.receipt,
  };
  assert.deepEqual(stored.priorReceipt, aReceipt);
  assert.equal(stored.receipt, null);
  assert.equal(stored.attemptExchangeId, b.exchangeId);
  assert.equal(earlier.hidden, false);
  await popup.press('check'); popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  assert.equal(retry.hidden, false);
  popup.tab(); popup.reveal();
  assert.equal(popup.doc.activeElement, retry);
  const authorized = structuredClone(stored);
  assert.deepEqual(requests.map(({kind, operationId}) => [kind, operationId]), [
    ['SUBMIT', a.operationId], ['STATUS', a.operationId], ['SUBMIT', b.operationId], ['STATUS', b.operationId],
  ]);
  assert.equal(authorized.payloadSha256, await listingDigest(canonicalListing(actions.find(
    message => message.action === 'send' && message.operationToken === b.operationId).capture.observation).bytes));

  if (history === 'missing') broker = create();
  const writesBeforeRetry = writes.length;
  await popup.press('retry'); popup.reveal();
  assert.equal(popup.doc.activeElement, check);
  assert.equal(check.getAttribute('aria-label'), 'Check review status');
  assert.equal(check.getAttribute('aria-disabled'), 'false');
  assert.equal(retry.hidden, true);
  assert.equal(get('send').hidden, true);
  assert.equal(earlier.hidden, false);
  assert.match(result.textContent, history === 'occupied' ? /A listing was waiting/ : /Couldn’t confirm this send/);
  assert.doesNotMatch(result.textContent, /This send reached Kareero/);
  assert.equal(requests.length, history === 'missing' ? 4 : 5);
  assert.equal(actions.at(-1).action, 'retry');
  assert.equal(actions.at(-1).retryToken, recoveryGrant);
  assert.deepEqual(actions.at(-1).capture, actions.find(message =>
    message.action === 'send' && message.operationToken === b.operationId).capture);
  if (history === 'missing') {
    assert.equal(writes.length, writesBeforeRetry);
    assert.deepEqual(stored, authorized);
  } else {
    assert.equal(stored.attemptExchangeId, recoveryGrant);
    assert.deepEqual(stored.priorReceipt, aReceipt);
    assert.equal(stored.receipt, null);
  }
  containsAction(check, get('delivery-status'), 389);

  const begin = async () => {
    recovering = true;
    const completion = popup.press('check');
    const request = await Promise.race([recoveryStarted.promise, completion.then(() => assert.fail('The explicit Check sent no STATUS'))]);
    return {completion, request};
  };
  const settle = (request, edit) => {
    const reply = history === 'lost' ? recoveryAnswer(request, 'RECORDED_FOR_THIS_SEND', {
      currentSlot: {state: 'MATCHING_CURRENT', checkedAt}, commitReceiptId: recoveredReceipt,
      committedExchangeId: recoveryGrant,
    }) : history === 'occupied' ? recoveryAnswer(request, 'OCCUPIED_DIFFERENT', {currentSlot: recoveryOther})
      : recoveryAnswer(request, 'VERIFIED_EMPTY_NOT_COMMITTED', {retryExchangeId: replacementGrant});
    response.resolve(edit ? edit(reply) : reply);
  };
  return {popup, get, check, retry, result, earlier, requests, actions, replies, writes, a, b, authorized, aReceipt,
    begin, settle, snapshot: () => structuredClone(stored),
    loadFreshBroker: () => create()({channel: 'listing-delivery', action: 'load'}),
    loadSeparateProfile: () => create({readRecord: async () => null,
      writeRecord: async () => assert.fail('A metadata load must not write')})({channel: 'listing-delivery', action: 'load'}),
    revoke() { allowed = false; removed.emit(firefoxGrants); },
    regrant() { allowed = true; added.emit(firefoxGrants); },
  };
}

test('Firefox Check after Retry preserves the shared previous receipt and exact second operation', async t => {
  for (const history of ['missing', 'lost', 'occupied']) await t.test(history, async subtest => {
    const f = await mountRetryRecoveryHistory(subtest, history);
    const {popup, check, retry, result, earlier, requests, actions, replies, writes, b} = f;
    const storedBefore = f.snapshot(), writesBefore = writes.length;
    const count = requests.length, notices = [], arrivals = [];
    popup.doc.ariaNotify = text => notices.push(text);
    popup.doc.addEventListener('focusin', () => arrivals.push(popup.doc.activeElement));
    const {completion, request} = await f.begin();
    assert.equal(result.textContent, 'Checking review status…');
    assert.equal(retry.hidden, true);
    assert.deepEqual(request, {version: 1, kind: 'STATUS', exchangeId: request.exchangeId,
      operationId: b.operationId, payloadSha256: b.payloadSha256});
    assert.notEqual(request.exchangeId, recoveryGrant);
    assert.equal(requests.length, count + 1);
    assert.deepEqual(f.snapshot(), storedBefore);
    f.settle(request); await completion; popup.reveal();
    const expected = {
      missing: 'This send was not recorded and no listing was waiting at the last check.',
      lost: 'This send reached Kareero on this device. The listing was waiting at the last check.\nOpen Browser inbox in Kareero.',
      occupied: 'A listing was waiting in Kareero when this send was checked, so this one was not saved. Review the Browser inbox in Kareero, then check again.',
    }[history];
    assert.equal(result.textContent, expected);
    assert.deepEqual(notices, [expected]);
    assert.deepEqual(arrivals, []);
    assert.equal(popup.doc.activeElement, check);
    assert.equal(earlier.hidden, false);
    assert.equal(retry.hidden, history !== 'missing');
    if (history === 'missing') assert.equal(popup.nextTabTarget(), retry);
    else assert.equal(popup.nextTabTarget()?.textContent, 'Pair with the desktop');
    assert.equal(check.getAttribute('aria-label'), 'Check review status');
    assert.equal(replies.at(-1).action, 'check');
    assert.equal(replies.at(-1).result.operationToken, b.operationId);
    assert.equal(replies.at(-1).result.retryToken, history === 'missing' ? replacementGrant : null);
    assert.equal(requests.length, count + 1);
    assert.deepEqual(actions.filter(message => message.action === 'check').map(message => message.operationToken),
      [f.a.operationId, b.operationId, b.operationId]);
    const after = f.snapshot();
    assert.deepEqual(after, history === 'lost' ? {...storedBefore,
      receipt: {commitReceiptId: recoveredReceipt, committedExchangeId: recoveryGrant}} : storedBefore);
    assert.equal(writes.length, writesBefore + (history === 'lost' ? 1 : 0));
    const messageWrites = result.writes;
    popup.controller.refreshPermission(false); popup.reveal();
    assert.equal(result.writes, messageWrites);
    assert.equal(retry.hidden, history !== 'missing');
    assert.deepEqual(notices, [expected]);
    popup.tab('backward'); popup.tab(); popup.reveal();
    assert.equal(popup.doc.activeElement, check);
    assert.match(check.getAttribute('aria-describedby'), /delivery-message/);
    const fresh = await f.loadFreshBroker();
    assert.equal(fresh.operationToken, b.operationId);
    assert.equal(fresh.priorReceived, true);
    assert.equal(fresh.received, history === 'lost');
    assert.equal(fresh.canRetry, false);
    assert.equal(fresh.retryToken, null);
    const separate = await f.loadSeparateProfile();
    assert.equal(separate.outcome, 'EMPTY');
    assert.equal(separate.priorReceived, false);
    assert.equal(separate.received, false);
    assert.equal(requests.length, count + 1);
    assert.deepEqual(f.snapshot(), after);
  });
});


test('a late or crossed Check after unconfirmed Retry cannot renew the old Firefox action', async t => {
  for (const change of ['new preview', 'permission loss', 'timeout', 'closed popup', 'crossed receipt']) await t.test(change, async subtest => {
    const f = await mountRetryRecoveryHistory(subtest);
    const {popup, check, retry, result, earlier, requests, get} = f;
    const count = requests.length, before = f.snapshot(), notices = [];
    popup.doc.ariaNotify = text => notices.push(text);
    if (change === 'timeout') subtest.mock.timers.enable({apis: ['setTimeout']});
    const {completion, request} = await f.begin();
    if (change === 'new preview') {
      popup.setTitle('New synthetic preview');
      popup.setDocument('document-c');
      popup.events.updated.emit(tab.id, {status: 'loading'});
      get('read').focus(); await popup.press('read'); popup.reveal();
    } else if (change === 'permission loss') {
      f.revoke(); await flush(); popup.reveal();
      f.regrant(); await flush(); popup.reveal();
    } else if (change === 'timeout') {
      subtest.mock.timers.tick(8000);
      await completion; popup.reveal();
      assert.match(result.textContent, /Couldn’t confirm this send/);
    } else if (change === 'closed popup') {
      popup.view.dispatchEvent(new Event('pagehide'));
    }
    const position = popup.doc.activeElement, text = result.textContent, written = result.writes;
    f.settle(request, change === 'crossed receipt' ? () => recoveryAnswer(request, 'RECORDED_FOR_THIS_SEND', {
      commitReceiptId: earlierReceipt, committedExchangeId: f.a.exchangeId,
    }) : undefined);
    await completion; await flush(); popup.reveal();
    assert.equal(retry.hidden, true);
    assert.equal(popup.doc.activeElement, position);
    assert.equal(earlier.hidden, false);
    if (['timeout', 'closed popup'].includes(change)) {
      assert.equal(result.textContent, text);
      assert.equal(result.writes, written);
    } else if (change === 'new preview') {
      assert.equal(get('role').textContent, 'New synthetic preview');
      assert.equal(get('read'), position);
      assert.doesNotMatch(result.textContent, /no listing was waiting at the last check/);
    } else if (change === 'crossed receipt') {
      assert.equal(position, check);
      assert.match(result.textContent, /Couldn’t confirm this send/);
      assert.doesNotMatch(result.textContent, /This send reached Kareero/);
    }
    assert.equal(requests.length, count + 1);
    assert.equal(requests.at(-1).kind, 'STATUS');
    assert.deepEqual(f.snapshot(), before);
  });
});

test('Firefox permission denial before a recovery Check sends no status or listing', async t => {
  const f = await mountRetryRecoveryHistory(t);
  const {popup, requests, actions, retry} = f;
  const before = f.snapshot(), requestCount = requests.length, actionCount = actions.length;
  f.revoke(); await flush(); popup.reveal();
  await popup.press('check');
  f.regrant(); await flush(); popup.reveal();
  assert.equal(retry.hidden, true);
  assert.equal(requests.length, requestCount);
  assert.equal(actions.length, actionCount);
  assert.deepEqual(f.snapshot(), before);
});

test('Chromium describes the owned changed listing once through Help and clears it on a fresh Read', async t => {
  const popup = await mountDeliveryPopup(t, {}, {flow: false});
  const {doc, elements, events, root} = popup;
  const [read, send, status, delivery, preview] = ['read', 'send', 'status', 'delivery', 'preview']
    .map(id => elements.get(id));
  const reason = 'The page changed. Open the listing you want and read it again.';
  const details = elements.get('transfer-info');
  const summary = doc.createElement('summary');
  summary.textContent = 'What goes to Kareero';
  details.append(summary); root.children.push(details); details.parentElement = root;
  assert.equal(details.hidden, false);
  assert.equal(send.closest('[hidden]'), null);
  const reads = popup.reads.length;
  const calls = [...popup.calls];
  const originalFocus = read.focus;
  const arrivals = [];
  read.focus = function (...args) {
    arrivals.push({description: this.getAttribute('aria-describedby'), text: status.textContent,
      role: status.getAttribute('role'), live: status.getAttribute('aria-live'),
      atomic: status.getAttribute('aria-atomic'), visible: status.closest('[hidden]') === null});
    return originalFocus.apply(this, args);
  };
  send.focus();
  popup.setDocument('document-b'); events.updated.emit(5, {status: 'loading'}); popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.deepEqual(arrivals, [{description: 'status', text: reason, role: null, live: null, atomic: null, visible: true}],
    'the existing visible warning is the one plain description before focus arrives');
  assert.equal(read.getAttribute('aria-describedby'), 'status');
  assert.equal(firefoxActionDescription(root, read), reason);
  assert.equal(status.textContent, reason);
  assert.notEqual(send.closest('[hidden]'), null);
  assert.equal(preview.hidden, true);

  const writes = status.writes;
  events.updated.emit(5, {status: 'loading'}); popup.reveal();
  assert.equal(status.writes, writes, 'a repeated invalidation cannot repeat the warning');
  popup.controller.refreshPermission(false); popup.reveal();
  assert.equal(arrivals.length, 1, 'rendering the same state does not refocus Read');
  assert.equal(read.getAttribute('aria-describedby'), 'status');
  assert.equal(status.textContent, reason);
  assert.equal(status.writes, writes, 'an unchanged render cannot repeat the warning');
  assert.equal(status.getAttribute('role'), null);
  assert.equal(status.getAttribute('aria-live'), null);
  startTab(popup); popup.travelTo(summary); releaseTab(popup, summary); popup.reveal();
  assert.equal(doc.activeElement, summary);
  keyboardHelp(popup, summary, 'Enter'); keyboardHelp(popup, summary, ' '); popup.reveal();
  startTab(popup, true); popup.travelTo(read); releaseTab(popup, read, true); popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.equal(read.getAttribute('aria-describedby'), 'status');
  assert.equal(firefoxActionDescription(root, read), reason);
  assert.equal(status.writes, writes);
  assert.equal(status.getAttribute('role'), null);
  assert.equal(status.getAttribute('aria-live'), null);
  assert.deepEqual(popup.calls, calls);
  assert.equal(popup.reads.length, reads);

  popup.setListing({...observation, title: 'Revised synthetic listing'});
  await popup.press('read'); popup.reveal();
  assert.equal(popup.reads.length, reads + 1);
  assert.equal(preview.hidden, false);
  assert.equal(elements.get('title').textContent, 'Revised synthetic listing');
  assert.notEqual(read.getAttribute('aria-describedby'), 'status');
  assert.equal(status.textContent, 'Listing ready to review.');
  assert.equal(status.getAttribute('role'), 'status');
  assert.equal(status.getAttribute('aria-live'), 'polite');
  assert.equal(status.getAttribute('aria-atomic'), 'true');
  assert.deepEqual(popup.calls, calls);
});

test('Chromium leaves ordinary and abandoned changed-listing feedback live', async t => {
  for (const route of ['other focus', 'lost focus', 'hidden popup', 'earlier receipt']) await t.test(route, async subtest => {
    const prior = route === 'earlier receipt';
    const popup = await mountDeliveryPopup(subtest, prior ? {
      load: () => deliveryState('RECORDED_FOR_THIS_SEND', {received: true, operationToken: previousOperation, canCheck: true}),
    } : {});
    const {doc, view, elements, events} = popup;
    const [read, send, status, message] = ['read', 'send', 'status', 'delivery-message'].map(id => elements.get(id));
    if (prior) assert.equal(message.textContent,
      'This send reached Kareero. Check the previous send before sending this listing.');
    if (route === 'other focus' || prior) read.focus();
    else send.focus();
    if (route === 'lost focus') { doc.focused = false; view.dispatchEvent(new Event('blur')); }
    if (route === 'hidden popup') doc.hidden = true;
    popup.setDocument('document-b'); events.updated.emit(5, {status: 'loading'}); popup.reveal();
    assert.notEqual(read.getAttribute('aria-describedby'), 'status', 'no unowned warning is attached to Read');
    assert.equal(status.textContent, 'The page changed. Open the listing you want and read it again.');
    assert.equal(status.getAttribute('role'), 'status');
    assert.equal(status.getAttribute('aria-live'), 'polite');
    assert.equal(status.getAttribute('aria-atomic'), 'true');
    assert.equal(doc.activeElement === read, route === 'other focus' || prior, 'respect the current focus owner');
    if (prior) assert.equal(message.textContent,
      'This send reached Kareero on this device.\nOpen Browser inbox in Kareero.',
      'the original delivery confirmation survives removal of the replacement preview');
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(popup.calls, ['load']);
  });
});

const leverPreview = {
  schemaVersion: 2, title: 'Technicienne de laboratoire – Genève', employer: null, excerpt: null, observedAt: timestamp,
  source: { kind: 'lever-posting', listingId: '46c6285e-c15b-4bdb-b7eb-9cf1f990bd9d', origin: 'https://jobs.lever.co',
    originalUrl: 'https://jobs.lever.co/linden-lab/46c6285e-c15b-4bdb-b7eb-9cf1f990bd9d' },
};
const publicTab = { ...tab, url: leverPreview.source.originalUrl };
const leverPage = {
  query: () => [publicTab],
  read: listing => ({ kind: 'preview', observation: { ...leverPreview, observedAt: listing.observation.observedAt } }),
};
const leverRead = job => request => [{ frameId: 0, documentId: 'public-job', result: request.args
  ? { kind: 'preview', observation: { ...job, observedAt: request.args[1] } } : true }];

const localKey = (popup, type, target, key = 'Enter', extra = {}) =>
  popup.dispatch(type, {target, key, isTrusted: true, repeat: false, ...extra});
const localPointer = (popup, type, target, pointerId = 1) =>
  popup.dispatch(type, {target, pointerId, isPrimary: true, button: 0, isTrusted: true});
const localClick = (target, detail = 0) => target.listeners.get('click')({
  target, currentTarget: target, detail, isTrusted: true, button: 0, preventDefault() {},
});

test('paired Lever job details return to the same decision using ordinary Tab and a non-activating focus target', async t => {
  for (const [name, height] of [['Firefox', 389], ['Chromium', 600]]) await t.test(name, async subtest => {
    const title = 'Technicienne de laboratoire – '.repeat(6) + 'Genève';
    const titleTop = 590, titleBottom = height === 389 ? 1025 : 649;
    const extraTitleHeight = titleBottom - 649;
    const popup = await mountDeliveryPopup(subtest, {...leverPage, read: listing => {
      const read = leverPage.read(listing);
      read.observation.title = title;
      return read;
    }}, {flow: false, firefoxPermission: name === 'Firefox' ? {
      getAll: async () => firefoxGrants, request: () => assert.fail('Navigation requested permission'),
    } : null});
    const {doc, view, scroll, elements} = popup;
    doc.documentElement.clientWidth = height === 389 ? 320 : 352;
    doc.documentElement.clientHeight = view.visualViewport.height = height;
    const get = id => elements.get(id);
    const read = get('read'), send = get('send'), details = get('review-job-details');
    const heading = get('details-heading'), back = get('back-to-decision'), destination = get('destination');
    assert.equal(details?.hidden, false);
    assert.equal(back?.hidden, false);
    for (const [node, top, bottom] of [[read, 40, 84], [get('identity'), 94, 174], [destination, 186, 257],
      [send, 270, 314], [details, 325, 377], [heading, 540, 576], [get('full-title'), titleTop, titleBottom],
      [get('job-identity'), 660 + extraTitleHeight, 704 + extraTitleHeight],
      [get('url'), 714 + extraTitleHeight, 772 + extraTitleHeight],
      [get('time'), 786 + extraTitleHeight, 816 + extraTitleHeight], [back, 828 + extraTitleHeight, 872 + extraTitleHeight]]) {
      documentBox(node, scroll, top, bottom);
    }
    if (name === 'Firefox') {
      const group = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission');
      documentBox(group.children[1], scroll, 175, 185);
    }
    const feedback = ['status', 'delivery-message', 'delivery-announcement'].map(id => [get(id).textContent, get(id).writes]);
    read.focus();
    popup.tab();
    assert.equal(doc.activeElement, send);
    popup.tab();
    assert.equal(doc.activeElement, details);
    if (name === 'Firefox') {
      localKey(popup, 'keydown', details);
      localClick(details);
      localKey(popup, 'keyup', heading);
    } else {
      localPointer(popup, 'pointerdown', details);
      localPointer(popup, 'pointerup', details);
      localClick(details, 1);
    }
    popup.reveal();
    assert.equal(doc.activeElement, heading);
    containsAction(heading, heading, height);
    const titleBox = get('full-title').getBoundingClientRect();
    assert.ok(titleBox.top >= heading.getBoundingClientRect().bottom && titleBox.top + 36 <= height,
      'the heading outline and the first line of the full title are visible together');
    if (height === 389) assert.ok(titleBox.bottom > height, 'the doubled title exceeds the toolbar');
    assert.equal(get('full-title').hidden, false);
    assert.equal(get('title').textContent, title);
    assert.equal(get('job-id').textContent, leverPreview.source.listingId);
    assert.equal(get('url').tag, 'dd');
    assert.equal(get('url').getAttribute('dir'), 'ltr');
    assert.equal(get('url').getAttribute('href'), null);
    assert.equal(get('url').textContent, publicTab.url);
    assert.equal(get('time').textContent, `${popup.reads[0]} (UTC)`);
    popup.tab();
    assert.equal(doc.activeElement, back);
    if (name === 'Firefox') {
      const address = get('url');
      doc.getSelection = () => ({isCollapsed: false, anchorNode: address, focusNode: address,
        anchorOffset: 0, focusOffset: address.textContent.length, toString: () => address.textContent});
      popup.dispatch('selectionchange', {isTrusted: true});
      localKey(popup, 'keydown', back, 'c', {ctrlKey: true});
      popup.dispatch('copy', {target: address, isTrusted: true});
      assert.equal(doc.getSelection().toString(), publicTab.url);
      localPointer(popup, 'pointerdown', back);
      doc.getSelection = () => ({isCollapsed: true});
      popup.dispatch('selectionchange', {isTrusted: true});
      localPointer(popup, 'pointerup', back);
      localClick(back, 1);
    } else {
      localKey(popup, 'keydown', back, ' ');
      localKey(popup, 'keyup', back, ' ');
      localClick(back);
    }
    popup.reveal();
    assert.equal(doc.activeElement, destination);
    containsAction(send, destination, height);
    assert.equal(destination.tabIndex, -1);
    popup.tab();
    assert.equal(doc.activeElement, send);
    assert.deepEqual(popup.calls, ['load']);
    assert.equal(popup.reads.length, 1);
    assert.deepEqual(['status', 'delivery-message', 'delivery-announcement'].map(id => [get(id).textContent, get(id).writes]), feedback);
  });
});

test('a previous receipt keeps its Check when a different Lever job with the same title becomes sendable', async t => {
  const listingId = '93e73c1c-8812-49e2-b1d2-dbe5e31fbd68';
  const newAddress = publicTab.url.replace(leverPreview.source.listingId, listingId);
  let job = leverPreview;
  const sends = [], checks = [];
  const popup = await mountDeliveryPopup(t, {
    query: () => [{...publicTab, url: job.source.originalUrl}],
    read: listing => ({kind: 'preview', observation: {...job, observedAt: listing.observation.observedAt}}),
    send({operationToken}) {
      sends.push(operationToken);
      return deliveryState('COMMITTED', {operationToken, received: true, canCheck: true});
    },
    check({operationToken}) {
      checks.push(operationToken);
      return deliveryState('RECORDED_FOR_THIS_SEND', {operationToken, received: true, canCheck: true, canSend: true,
        currentSlot: {state: 'EMPTY', checkedAt}});
    },
  }, {flow: false, firefoxPermission: {
    getAll: async () => firefoxGrants, request: () => assert.fail('Navigation requested permission'),
  }});
  const get = id => popup.elements.get(id);
  await popup.press('send');
  assert.equal(sends.length, 1);
  job = {...leverPreview, source: {...leverPreview.source, listingId, originalUrl: newAddress}};
  popup.setDocument('document-b');
  popup.events.updated.emit(publicTab.id, {status: 'loading'});
  await popup.controller.read();
  assert.equal(get('title').textContent, leverPreview.title);
  assert.equal(get('send').hidden, true);
  assert.equal(get('review-job-details').hidden, true);
  await popup.press('check');
  assert.equal(get('check').getAttribute('aria-label'), 'Check review status for previous send');
  assert.equal(get('check').getAttribute('aria-describedby'), 'previous-send delivery-message');
  assert.equal(get('previous-send').hidden, false);
  assert.match(get('delivery-message').textContent, /This send reached Kareero/);
  assert.equal(get('send').getAttribute('aria-disabled'), 'false');
  assert.equal(get('send').hidden, false);
  assert.match(get('send').getAttribute('aria-describedby'), /role company origin read-time destination/);
  assert.doesNotMatch(get('send').getAttribute('aria-describedby'), /previous-send|delivery-message/);
  assert.equal(get('review-job-details').hidden, false);
  get('read').focus();
  popup.tab();
  assert.equal(popup.doc.activeElement, get('send'));
  popup.tab();
  assert.equal(popup.doc.activeElement, get('review-job-details'));
  localKey(popup, 'keydown', get('review-job-details'));
  localClick(get('review-job-details'));
  localKey(popup, 'keyup', get('details-heading'));
  assert.equal(popup.doc.activeElement, get('details-heading'));
  assert.equal(get('job-id').textContent, listingId);
  assert.equal(get('url').textContent, newAddress);
  popup.tab();
  localPointer(popup, 'pointerdown', get('back-to-decision'));
  localPointer(popup, 'pointerup', get('back-to-decision'));
  localClick(get('back-to-decision'), 1);
  assert.equal(popup.doc.activeElement, get('destination'));
  popup.tab();
  assert.equal(popup.doc.activeElement, get('send'));
  assert.deepEqual(checks, sends);
  assert.deepEqual(popup.calls, ['load', 'send', 'check']);
  assert.equal(popup.reads.length, 2);
});

test('older Lever detail input cannot move focus after a new capture, selection or permission loss', async t => {
  for (const interruption of ['new same-title job', 'selection', 'scroll away and back', 'permission loss', 'disposal', 'held Enter', 'held Space']) {
    await t.test(interruption, async subtest => {
      const removed = event(), off = {permissions: [], data_collection: []};
      let granted = true, current = leverPreview;
      const popup = await mountDeliveryPopup(subtest, {
        query: () => [{...publicTab, url: current.source.originalUrl}],
        read: listing => ({kind: 'preview', observation: {...current, observedAt: listing.observation.observedAt}}),
      }, {flow: false, firefoxPermission: {getAll: async () => granted ? firefoxGrants : off, onRemoved: removed,
        request: () => assert.fail('Navigation requested permission')}});
      const {doc, scroll, elements} = popup;
      const read = elements.get('read'), details = elements.get('review-job-details');
      const back = elements.get('back-to-decision');
      assert.equal(details?.hidden, false);
      details.focus();
      const held = interruption.startsWith('held ');
      if (held) {
        const key = interruption === 'held Enter' ? 'Enter' : ' ';
        localKey(popup, 'keydown', read, key);
        localKey(popup, 'keydown', details, key, {repeat: true});
        if (key === ' ') localKey(popup, 'keyup', details, key);
      } else localPointer(popup, 'pointerdown', details);
      if (interruption === 'selection') {
        doc.getSelection = () => ({isCollapsed: false});
        popup.dispatch('selectionchange', {isTrusted: true});
        doc.getSelection = () => ({isCollapsed: true});
      } else if (interruption === 'scroll away and back') {
        const start = scroll.scrollTop;
        scroll.scrollTop = start + 40;
        popup.view.dispatchEvent(new Event('scroll'));
        scroll.scrollTop = start;
      } else if (interruption === 'new same-title job') {
        const listingId = '93e73c1c-8812-49e2-b1d2-dbe5e31fbd68';
        current = {...leverPreview, source: {...leverPreview.source, listingId,
          originalUrl: publicTab.url.replace(leverPreview.source.listingId, listingId)}};
        popup.events.updated.emit(publicTab.id, {status: 'loading'});
        assert.equal(details.hidden, true);
        assert.equal(back.hidden, true);
        await popup.controller.read();
        assert.equal(elements.get('job-id').textContent, listingId);
        assert.equal(elements.get('url').textContent, current.source.originalUrl);
      } else if (interruption === 'permission loss') {
        granted = false;
        removed.emit(firefoxGrants);
        await flush();
        assert.equal(details.hidden, true);
        assert.equal(back.hidden, true);
      } else if (interruption === 'disposal') {
        popup.controller.dispose();
        assert.equal(details.hidden, true);
        assert.equal(back.hidden, true);
      }
      const expectedFocus = doc.activeElement, expectedScroll = scroll.scrollTop;
      if (!held) localPointer(popup, 'pointerup', details);
      if (details.listeners.has('click')) localClick(details, held ? 0 : 1);
      assert.equal(doc.activeElement, expectedFocus);
      assert.equal(scroll.scrollTop, expectedScroll);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('a later focus change owns the position during local Lever navigation', async t => {
  const popup = await mountDeliveryPopup(t, leverPage, {flow: false});
  const {doc, elements, scroll} = popup;
  const review = elements.get('review-job-details'), heading = elements.get('details-heading'), read = elements.get('read');
  assert.equal(review?.hidden, false);
  documentBox(heading, scroll, 620, 670);
  review.focus();
  doc.addEventListener('focusin', event => { if (event.target === heading) read.focus(); });
  const position = scroll.scrollTop;
  localKey(popup, 'keydown', review);
  localClick(review);
  popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.equal(scroll.scrollTop, position);
  assert.deepEqual(popup.calls, ['load']);
});

test('Odoo, read-only Lever and Lever with a previous check keep both local controls hidden', async t => {
  for (const route of ['Odoo', 'read-only', 'previous check']) await t.test(route, async subtest => {
    const popup = await mountDeliveryPopup(subtest, route === 'Odoo' ? {} : {...leverPage,
      ...(route === 'previous check' && {load: () => deliveryState('PREVIOUS_CHECK_REQUIRED', {canCheck: true, operationToken: previousOperation})}),
    }, {firefoxPreview: route === 'read-only'});
    assert.equal(popup.elements.get('review-job-details')?.hidden, true);
    assert.equal(popup.elements.get('back-to-decision')?.hidden, true);
    assert.equal(popup.elements.get('job-identity')?.hidden, true);
    assert.equal(popup.elements.get('destination').getAttribute('tabindex'), null);
    assert.equal(popup.elements.get('details-heading').getAttribute('tabindex'), null);
    if (route !== 'Odoo') assert.match(popup.elements.get('source').textContent, new RegExp(leverPreview.source.listingId));
  });
});

test('granting access keeps the Odoo permission answer in view when the full decision is too tall', async t => {
  const grant = deferred();
  t.after(() => grant.resolve(true));
  let effective = {permissions: [], data_collection: []};
  const popup = await mountDeliveryPopup(t, {}, {flow: false, firefoxPermission: {
    async getAll() { return effective; },
    request() { return grant.promise; },
  }});
  const {doc, view, scroll, elements} = popup;
  const [allow, answer] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
  const send = elements.get('send'), destination = elements.get('destination');
  doc.documentElement.clientHeight = view.visualViewport.height = 260;
  documentBox(allow, scroll, 300, 358);
  documentBox(destination, scroll, 60, 235);
  documentBox(answer, scroll, 243, 314);
  documentBox(send, scroll, 330, 389);
  scroll.scrollTop = 260;
  view.dispatchEvent(new Event('scroll'));
  allow.focus();
  await allow.listeners.get('click')({isTrusted: true});
  effective = firefoxGrants;
  grant.resolve(true);
  await flush();
  popup.reveal();
  assert.equal(doc.activeElement, send);
  containsAction(send, answer, 260);
  assert.equal(scroll.scrollTop, 243);
  assert.deepEqual(popup.calls, ['load']);
});

test('granting local delivery keeps the full destination above the focused Send when it fits', async t => {
  for (const route of ['direct grant', 'onAdded readback', 'short toolbar', 'later scroll', 'selection']) {
    await t.test(route, async subtest => {
      const pending = deferred(), added = event();
      subtest.after(() => pending.resolve(true));
      let effective = {permissions: [], data_collection: []}, requests = 0;
      const popup = await mountDeliveryPopup(subtest, leverPage, {flow: false, firefoxPermission: {
        async getAll() { return effective; },
        request() { requests++; return pending.promise; },
        onAdded: added,
      }});
      const {doc, view, scroll, elements} = popup;
      const [allow, answer] = popup.root.children.find(node => node.getAttribute('aria-label') === 'Local delivery permission').children;
      const send = elements.get('send'), destination = elements.get('destination');
      const height = route === 'short toolbar' ? 260 : 389;
      doc.documentElement.clientHeight = view.visualViewport.height = height;
      doc.documentElement.clientWidth = 320;
      // The toolbar has already scrolled to Allow at doubled text. After
      // permission, Send fits but the first line naming the inbox is above it.
      documentBox(allow, scroll, 700, 758);
      documentBox(answer, scroll, 547.3, 620.2);
      documentBox(destination, scroll, 626.2, 884.4);
      documentBox(send, scroll, 892.4, 950.9);
      scroll.scrollTop = 680;
      view.dispatchEvent(new Event('scroll'));
      allow.focus();
      await allow.listeners.get('click')({isTrusted: true});
      effective = firefoxGrants;
      if (route === 'onAdded readback') { added.emit(); await flush(); }
      pending.resolve(true);
      await flush();
      assert.equal(doc.activeElement, send);
      assert.equal(elements.get('inbox-compatibility').hidden, false);
      assert.match(send.getAttribute('aria-describedby'), /role company origin read-time destination/);
      if (route === 'later scroll') {
        scroll.scrollTop = 720;
        view.dispatchEvent(new Event('scroll'));
      } else if (route === 'selection') {
        doc.getSelection = () => ({isCollapsed: false});
        doc.dispatchEvent(new Event('selectionchange'));
      }
      popup.reveal();
      if (route === 'short toolbar') containsAction(send, send, height);
      else if (route === 'later scroll') assert.equal(scroll.scrollTop, 720);
      else if (route === 'selection') assert.equal(scroll.scrollTop, 680);
      else {
        containsAction(send, destination, height);
        assert.equal(scroll.scrollTop, 626, 'only reveal the missing edge');
        view.dispatchEvent(new Event('scroll'));
        popup.reveal();
        assert.equal(scroll.scrollTop, 626);
      }
      assert.equal(requests, 1);
      assert.deepEqual(popup.calls, ['load']);
    });
  }
});

test('the public posting starts unread and shows only the reviewed identity before a separate Send', async t => {
  const popup = await mountDeliveryPopup(t, leverPage, { readInitially: false });
  const node = id => popup.elements.get(id);
  assert.match(node('read-scope').textContent, /Lever/);
  assert.match(node('read-scope').textContent, /Odoo/);
  assert.deepEqual(popup.reads, []);
  assert.deepEqual(popup.calls, ['load']);
  await popup.controller.read();
  assert.equal(node('send').hidden, false);
  assert.equal(node('role').textContent, leverPreview.title);
  assert.equal(node('url').textContent, publicTab.url);
  assert.match(node('origin').textContent, /Lever/);
  assert.doesNotMatch(node('origin').textContent, /Odoo/);
  assert.match(node('source').textContent, /Lever/);
  assert.equal(node('job-id')?.textContent, leverPreview.source.listingId);
  assert.match(node('company').textContent, /not captured/i);
  assert.match(node('excerpt').textContent, /not captured/i);
  assert.equal(node('inbox-compatibility').hidden, false);
  assert.match(node('send').getAttribute('aria-describedby'), /destination/);
  assert.deepEqual(popup.calls, ['load']);
  await popup.controller.send(); await flush();
  assert.deepEqual(popup.calls, ['load', 'send']);
  assert.equal(node('delivery-message').textContent, 'Listing saved. Open Browser inbox in Kareero to choose a goal.');
  assert.equal(node('destination').hidden, true);
});

test('the read-only package previews the public job without a delivery offer or upgrade warning', async t => {
  const popup = await mountDeliveryPopup(t, leverPage, { firefoxPreview: true });
  assert.equal(popup.elements.get('role').textContent, leverPreview.title);
  assert.equal(popup.elements.get('destination').hidden, true);
  assert.equal(popup.elements.get('delivery').hidden, true);
  assert.deepEqual(popup.calls, []);
});

test('a same-title job, mixed version or decorated address cannot supply another tab’s preview', async () => {
  const otherId = '93e73c1c-8812-49e2-b1d2-dbe5e31fbd68';
  const other = { ...leverPreview, source: { ...leverPreview.source,
    listingId: otherId, originalUrl: publicTab.url.replace(leverPreview.source.listingId, otherId) } };
  for (const [page, job] of [[publicTab, other], [publicTab, observation], [tab, leverPreview],
    [publicTab, { ...leverPreview, employer: 'From site name' }], [publicTab, { ...leverPreview, source: { ...leverPreview.source, token: 'extra' } }]]) {
    const f = setup({ query: () => [page], execute: leverRead(job) });
    await f.controller.read();
    assert.equal(f.states.at(-1).state, 'unverifiable');
    assert.equal(f.states.at(-1).observation, null);
    f.controller.dispose();
  }
  for (const suffix of ['?private=test', '/apply', '#fragment', '/']) {
    const f = setup({ query: () => [{ ...publicTab, url: publicTab.url + suffix }] });
    await f.controller.read();
    assert.deepEqual(scripts(f.calls), []);
    assert.match(f.states.at(-1).message, /Lever/);
    f.controller.dispose();
  }
});

test('a missing compatible desktop explains the next step without inventing a pending send', async () => {
  const d = deliveryFixture({ send: async () => deliveryState('SUPPORT_UNAVAILABLE', { operationToken: null, canSend: true }) });
  const f = setup({ query: leverPage.query, execute: leverRead(leverPreview), delivery: d.client });
  await flush(); await f.controller.read(); await f.controller.send();
  const result = f.states.at(-1);
  assert.match(result.delivery.message, /update|compatible/i);
  assert.match(result.delivery.message, /not sent|wasn’t sent|didn’t send/i);
  assert.equal(result.delivery.received, false);
  assert.equal(result.delivery.check, false);
  assert.equal(result.delivery.retry, false);
  assert.equal(result.delivery.send, true);
  assert.equal(result.observation.title, leverPreview.title);
  f.controller.dispose();
});

test('an unsupported desktop leaves Check attached to the original receipt', async () => {
  const earlier = { operationToken: previousOperation, canCheck: true, received: true, canSend: true };
  const checked = [];
  const d = deliveryFixture({
    load: async () => deliveryState('RECORDED_FOR_THIS_SEND', earlier),
    send: async () => deliveryState('SUPPORT_UNAVAILABLE', earlier),
    check: async token => { checked.push(token); return deliveryState('RECORDED_FOR_THIS_SEND', earlier); },
  });
  const f = setup({ query: leverPage.query, execute: leverRead(leverPreview), delivery: d.client });
  await flush(); await f.controller.read(); await f.controller.send();
  const state = f.states.at(-1).delivery;
  assert.equal(state.previous, true);
  assert.equal(state.check, true);
  assert.match(state.message, /compatible|update/i);
  assert.match(state.message, /earlier|previous/i);
  await f.controller.check();
  assert.deepEqual(checked, [previousOperation]);
  f.controller.dispose();
});

test('keyboard arrival reveals the whole Review and Back focus outline at either viewport edge', async t => {
  for (const [id, backward, top, bottom, expected] of [
    ['review-job-details', true, 0, 44, 95],
    ['back-to-decision', false, 556, 600, 105],
    ['back-to-decision', false, 556, 600, 100],
  ]) await t.test(id + ' at ' + top + ' to ' + expected, async subtest => {
    const {popup, scroll, elements, box} = await mountCurrentDecision(subtest, {firefox: false, height: 600, responses: leverPage});
    const target = elements.get(id);
    assert.equal(target.closest('[hidden]'), null);
    const from = elements.get(backward ? 'back-to-decision' : 'details-heading');
    from.focus();
    assert.equal(popup.nextTabTarget(backward ? 'backward' : 'forward'), target);
    scroll.scrollTop = backward ? 110 : 90;
    box(target, top + 100, bottom + 100);
    startTab(popup, backward);
    popup.travelTo(target, {nativeScroll: 100});
    releaseTab(popup, target, backward);
    if (expected === 100) popup.dispatch('wheel', {target, isTrusted: true});
    popup.reveal();
    assert.equal(popup.doc.activeElement, target);
    assert.equal(scroll.scrollTop, expected);
    assert.deepEqual(popup.calls, ['load']);
  });
});

test('after returning to the destination the next Tab exposes Send without delivering', async t => {
  for (const firefox of [false, true]) for (const movement of ['before focus', 'after focus', 'later wheel']) {
    await t.test(`Firefox permission ${firefox}, ${movement}`, async subtest => {
      const {popup, scroll, doc, box, send, destination, statement} = await mountCurrentDecision(subtest,
        {firefox, height: 389, responses: leverPage});
      doc.documentElement.clientWidth = 320;
      box(destination, 105, 432);
      if (statement) box(statement, 432, 442);
      box(send, 445, 489);
      destination.focus();
      assert.equal(popup.nextTabTarget(), send);
      scroll.scrollTop = 90;
      startTab(popup);
      popup.travelTo(send, movement === 'before focus' ? {nativeScroll: 100} : {});
      scroll.scrollTop = 100;
      popup.view.dispatchEvent(new Event('scroll'));
      releaseTab(popup, send);
      if (movement === 'later wheel') popup.dispatch('wheel', {target: send, isTrusted: true});
      popup.reveal();
      assert.equal(doc.activeElement, send);
      assert.equal(scroll.scrollTop, movement === 'later wheel' ? 100 : 105);
      assert.deepEqual(popup.calls, ['load']);
      assert.equal(popup.reads.length, 1);
    });
  }
});

test('a same-title Lever replacement returns one current Chromium warning through Help after reviewing the original posting', async t => {
  const otherId = '93e73c1c-8812-49e2-b1d2-dbe5e31fbd68';
  const replacement = {...leverPreview, source: {...leverPreview.source, listingId: otherId,
    originalUrl: publicTab.url.replace(leverPreview.source.listingId, otherId)}};
  let job = leverPreview;
  const {popup, doc, elements, read, send, destination, box} = await mountCurrentDecision(t, {
    firefox: false, height: 389, responses: {
      query: () => [{...publicTab, url: job.source.originalUrl}],
      read: ({observation}) => ({kind: 'preview', observation: {...job, observedAt: observation.observedAt}}),
    },
  });
  const get = id => elements.get(id);
  const review = get('review-job-details'), back = get('back-to-decision'), heading = get('details-heading');
  const status = get('status'), help = get('transfer-info'), helpSummary = doc.createElement('summary');
  helpSummary.textContent = 'What goes to Kareero';
  help.append(helpSummary); popup.root.children.push(help); help.parentElement = popup.root;
  doc.documentElement.clientWidth = 320;
  for (const [node, top, bottom] of [[status, 158, 195], [destination, 215, 258], [send, 270, 320],
    [review, 340, 390], [heading, 465, 515], [get('full-title'), 525, 580],
    [get('job-identity'), 590, 620], [get('url'), 625, 655], [get('time'), 662, 693],
    [back, 701, 746], [helpSummary, 755, 800]]) box(node, top, bottom);
  send.focus();
  popup.tab();
  assert.equal(doc.activeElement, review);
  localKey(popup, 'keydown', review); localClick(review); localKey(popup, 'keyup', heading);
  popup.reveal();
  assert.equal(doc.activeElement, heading);
  containsAction(heading, heading, 389);
  assert.equal(get('title').textContent, leverPreview.title);
  assert.equal(get('url').textContent, publicTab.url);
  assert.equal(get('job-id').textContent, leverPreview.source.listingId);
  assert.equal(get('employer').textContent, 'Employer not captured.');
  assert.equal(get('time').textContent, `${popup.reads[0]} (UTC)`);
  popup.tab();
  assert.equal(doc.activeElement, back);
  localKey(popup, 'keydown', back); localClick(back); localKey(popup, 'keyup', destination);
  popup.reveal();
  assert.equal(doc.activeElement, destination);
  containsAction(send, destination, 389);
  popup.tab();
  assert.equal(doc.activeElement, send);

  job = replacement;
  popup.setDocument('same-title-different-document');
  popup.events.updated.emit(publicTab.id, {url: replacement.source.originalUrl});
  popup.reveal();
  const reason = 'The page changed. Open the listing you want and read it again.';
  assert.equal(doc.activeElement, read);
  containsAction(read, status, 389);
  assert.equal(read.getAttribute('aria-describedby'), 'status');
  assert.equal(firefoxActionDescription(popup.root, read), reason);
  assert.equal(status.textContent, reason);
  assert.equal(status.getAttribute('role'), null);
  assert.equal(status.getAttribute('aria-live'), null);
  assert.equal(get('url').textContent, '');
  assert.equal(review.hidden, true);
  assert.equal(back.hidden, true);
  assert.notEqual(send.closest('[hidden]'), null);

  const writes = status.writes;
  startTab(popup); popup.travelTo(helpSummary); releaseTab(popup, helpSummary); popup.reveal();
  keyboardHelp(popup, helpSummary, 'Enter');
  assert.equal(help.open, true);
  keyboardHelp(popup, helpSummary, ' ');
  assert.equal(help.open, false);
  startTab(popup, true); popup.travelTo(read); releaseTab(popup, read, true); popup.reveal();
  assert.equal(doc.activeElement, read);
  assert.equal(firefoxActionDescription(popup.root, read), reason);
  assert.equal(status.writes, writes);
  assert.deepEqual(popup.calls, ['load']);
  assert.equal(popup.reads.length, 1);

  await popup.press('read'); popup.reveal();
  assert.equal(popup.reads.length, 2);
  assert.equal(get('title').textContent, leverPreview.title);
  assert.equal(get('url').textContent, replacement.source.originalUrl);
  assert.equal(get('job-id').textContent, otherId);
  assert.notEqual(read.getAttribute('aria-describedby'), 'status');
  assert.equal(status.getAttribute('role'), 'status');
  assert.equal(send.closest('[hidden]'), null);
  assert.deepEqual(popup.calls, ['load']);
});

test('both popup message adapters keep the original uncertain Lever operation through an Odoo read and reopen', async t => {
  for (const firefox of [false, true]) for (const confirmed of [false, true]) {
    await t.test(`${firefox ? 'Firefox' : 'Chromium'} ${confirmed ? 'confirmed' : 'refused'}`, async subtest => {
      let active = publicTab, stored = null, serial = 100, statusCalls = 0, broker;
      const requests = [];
      const forward = message => broker(message);
      const responses = {
        query: () => [active],
        read: listing => active === publicTab ? leverPage.read(listing) : listing,
        configureApi(api) {
          api.windows.get = async id => ({id, focused: true});
          broker = createDeliveryBroker({
            readRecord: async () => structuredClone(stored),
            writeRecord: async value => { stored = structuredClone(value); },
            mintId: () => recoveryId(++serial), now: () => Date.parse(checkedAt),
            checkCapture: (capture, signal) => captureIsCurrent(api, capture, signal, firefox ? hasFirefoxTransfer : null),
            checkStatusPermission: firefox ? () => hasFirefoxTransfer(api) : null,
            sendNative(request) {
              requests.push(structuredClone(request));
              if (request.kind === 'LISTING_SUPPORT') return {version: 1, kind: 'LISTING_SUPPORT_RESULT',
                exchangeId: request.exchangeId, schemaVersion: 2, sourceKind: 'lever-posting'};
              if (request.kind !== 'STATUS' || ++statusCalls === 1) return undefined;
              return confirmed ? recoveryAnswer(request, 'RECORDED_FOR_THIS_SEND', {
                commitReceiptId: earlierReceipt, committedExchangeId: requests[1].exchangeId,
              }) : recoveryAnswer(request, 'VERIFIED_EMPTY_NOT_COMMITTED', {retryExchangeId: recoveryGrant});
            },
          });
        },
        load: () => forward({channel: 'listing-delivery', action: 'load'}),
        send: forward, check: forward, retry: forward,
      };
      const options = {flow: false, firefoxPermission: firefox ? {
        getAll: async () => firefoxGrants, request: () => assert.fail('Check requested permission'),
        onRemoved: event(), onAdded: event(),
      } : null};
      const first = await mountDeliveryPopup(subtest, responses, options);
      first.elements.get('send').focus();
      await first.press('send');
      assert.deepEqual(requests.map(({kind}) => kind), ['LISTING_SUPPORT', 'SUBMIT']);
      const original = requests[1];
      assert.deepEqual(original.payload.source, leverPreview.source);
      assert.equal(original.payload.employer, null);
      assert.equal(stored.operationId, original.operationId);
      assert.equal(stored.payloadSha256, original.payloadSha256);
      assert.equal(original.payloadSha256, await listingDigest(canonicalListing(original.payload).bytes));
      assert.equal(stored.receipt, null);
      assert.match(first.elements.get('delivery-message').textContent, /Couldn’t confirm this send/);

      active = {...tab, id: tab.id + 1};
      first.setDocument('odoo-other-tab');
      first.events.activated.emit({tabId: active.id, windowId: active.windowId});
      await first.press('read');
      const assertOdoo = popup => {
        assert.equal(popup.elements.get('url').textContent, tab.url);
        assert.equal(popup.elements.get('title').textContent, observation.title);
        assert.equal(popup.elements.get('check').getAttribute('aria-label'), 'Check review status for previous send');
        assert.equal(popup.elements.get('retry').hidden, true);
      };
      const checkOnly = async popup => {
        const before = popup.reads.length;
        popup.elements.get('check').focus();
        await popup.press('check');
        assert.equal(popup.reads.length, before, 'Check does not read the Odoo tab');
        assertOdoo(popup);
      };
      assertOdoo(first);
      await checkOnly(first);
      assert.match(first.elements.get('delivery-message').textContent, /Couldn’t confirm the previous send/);
      first.controller.dispose();

      const reopened = await mountDeliveryPopup(subtest, responses, options);
      assertOdoo(reopened);
      await checkOnly(reopened);
      assert.match(reopened.elements.get('delivery-message').textContent, confirmed
        ? /This send reached Kareero on this device/ : /This send was not recorded and no listing was waiting at the last check\. You can send this listing\./);
      if (!confirmed) assert.equal(reopened.elements.get('send').hidden, false);
      assert.equal(reopened.elements.get('retry').hidden, true);
      assert.deepEqual(first.calls, ['load', 'send', 'check']);
      assert.deepEqual(reopened.calls, ['load', 'check']);
      assert.deepEqual(requests.map(({kind}) => kind), ['LISTING_SUPPORT', 'SUBMIT', 'STATUS', 'STATUS']);
      for (const status of requests.slice(2)) {
        assert.equal(status.operationId, original.operationId);
        assert.equal(status.payloadSha256, original.payloadSha256);
        assert.equal(Object.hasOwn(status, 'payload'), false);
      }
      assert.equal(new Set(requests.map(({exchangeId}) => exchangeId)).size, requests.length);
    });
  }
});
