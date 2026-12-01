import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createDeliveryBroker, captureIsCurrent, installDelivery } from '../src/listing-delivery-background.mjs';
import { createDeliveryClient } from '../src/listing-delivery-client.mjs';
import { canonicalListing, decodeReply, listingDigest, HOST_NAME } from '../src/listing-delivery-protocol.mjs';
import { FIXTURE_URL } from '../src/listing.mjs';
import { createController } from '../src/popup.mjs';

const digest = '77c8c396f7c2bdffacaaa768f783eb828466be43522b6c434c34debd6f0be55e';
const observation = {
  schemaVersion: 1, title: 'Kareero Fixture — Synthetic Research Associate', employer: null,
  excerpt: 'Synthetic vacancy for the local Kareero recruitment fixture.',
  observedAt: '2026-11-30T12:00:00Z',
  source: { origin: 'http://127.0.0.1:18669', originalUrl: FIXTURE_URL, kind: 'odoo-recruitment', listingId: '1' },
};
const capture = { observation, binding: { tabId: 7, windowId: 3, documentId: 'owned-listing' } };
const id = n => '123e4567-e89b-42d3-a456-' + String(n).padStart(12, '0');
const observedCheck = '2026-12-01T10:00:00Z';
const checkMs = Date.parse(observedCheck);
const empty = { state: 'EMPTY', checkedAt: observedCheck };
const unknown = { state: 'UNKNOWN', checkedAt: null };
const operationId = id(1), attempt = id(2), receiptId = id(90);
const request = { version: 1, kind: 'SUBMIT', operationId, exchangeId: attempt, payloadSha256: digest };
const statusRequest = { ...request, kind: 'STATUS', exchangeId: id(3) };
const commit = { commitReceiptId: receiptId, committedExchangeId: attempt };
function answer(sent, outcome, extra = {}) {
  return {
    version: 1, kind: sent.kind + '_RESULT', operationId: sent.operationId, exchangeId: sent.exchangeId,
    payloadSha256: sent.payloadSha256, ...(sent.kind === 'STATUS' ? { currentSlot: unknown } : {}), outcome, ...extra,
  };
}
const message = (action, selected, retryToken, operationToken = operationId) => ({
  channel: 'listing-delivery', action, ...(selected ? { capture: selected } : {}),
  ...(retryToken ? { retryToken } : {}),
  ...(['send', 'check'].includes(action) ? { operationToken } : {}),
});

function harness(initial = null) {
  let retained = initial;
  const outbound = [], dataWrites = [];
  let handler = () => null, current = true, count = 1, clock = checkMs;
  const storage = {
    readRecord: async () => structuredClone(retained),
    writeRecord: async value => { retained = structuredClone(value); dataWrites.push(retained); },
  };
  const create = () => createDeliveryBroker({
    ...storage, mintId: () => id(++count), now: () => clock, timeoutMs: 10,
    checkCapture: async () => current, sendNative: envelope => { outbound.push(envelope); return handler(envelope); },
  });
  return {
    broker: create(), create, outbound, dataWrites, share: () => retained,
    host(fn) { handler = fn; }, current(value) { current = value; }, clock(value) { clock = value; },
  };
}

test('canonical observation matches the shared native UTF-8 vector', async () => {
  const canonical = canonicalListing(observation);
  assert.equal(await listingDigest(canonical.bytes), digest);
  assert.deepEqual(Object.keys(canonical.payload), ['employer', 'excerpt', 'observedAt', 'schemaVersion', 'source', 'title']);
  assert.equal(canonicalListing({ ...observation, title: 'invalid\uD800' }), null);
  assert.equal(canonicalListing({ ...observation, excerpt: 'trailing ' }), null);
  assert.equal(canonicalListing({ ...observation, observedAt: '2026-02-30T12:00:00Z' }), null);
  assert.equal(canonicalListing({ ...observation, source: { ...observation.source, originalUrl: FIXTURE_URL + '?token=private' } }), null);
});

test('checks exact echoes, distinguishes historical receipt from current occupancy, and rejects contradictions', () => {
  const decode = (value, input = statusRequest) => decodeReply(value, input, checkMs, checkMs);
  assert.deepEqual(decode(answer(request, 'COMMITTED', commit), request), {
    outcome: 'COMMITTED', receipt: commit, currentSlot: null, retryExchangeId: null,
  });
  for (const currentSlot of [empty, unknown, { state: 'OTHER', checkedAt: observedCheck }, { state: 'MATCHING_CURRENT', checkedAt: observedCheck }]) {
    assert.deepEqual(decode(answer(statusRequest, 'RECORDED_FOR_THIS_SEND', { ...commit, currentSlot })).currentSlot, currentSlot);
  }
  const ready = answer(statusRequest, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: id(80) });
  assert.equal(decode(ready).retryExchangeId, id(80));
  for (const edit of [
    { version: 2 }, { kind: 'SUBMIT_RESULT' }, { operationId: id(4) }, { exchangeId: id(5) },
    { payloadSha256: '0'.repeat(64) }, { extra: 'unexpected' }, { retryExchangeId: statusRequest.exchangeId },
    { currentSlot: unknown }, { commitReceiptId: receiptId },
    { currentSlot: { state: 'EMPTY', checkedAt: '2026-12-01T09:59:59Z' } },
    { currentSlot: { state: 'EMPTY', checkedAt: '2026-12-01T10:00:01Z' } },
  ]) assert.equal(decode({ ...ready, ...edit }), null);
  assert.equal(decode(answer(statusRequest, 'IDENTICAL_ALREADY_WAITING', { currentSlot: empty })), null);
  assert.equal(decode(answer(statusRequest, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty })), null);
  assert.equal(decode(answer(statusRequest, 'RECORDED_FOR_THIS_SEND', { ...commit, committedExchangeId: statusRequest.exchangeId })), null);
  assert.equal(decode(answer(request, 'OCCUPIED_DIFFERENT', { ...commit }), request), null);
  assert.equal(decode(answer(request, 'COMMITTED', { ...commit, currentSlot: empty }), request), null);
  assert.equal(decode(answer(request, 'COMMITTED', { ...commit, currentSlot: null }), request), null);
});

test('reads the frozen native retry-status vector within its own exchange', () => {
  const nativeRequest = {
    version: 1, kind: 'STATUS', exchangeId: '3bc52fac-064f-4d85-8f25-261e33cb42d4',
    operationId: 'ad1177fc-b0e6-4408-81d9-43c908ec9e49', payloadSha256: digest,
  };
  const checkedAt = '2026-11-30T12:01:00Z';
  const response = answer(nativeRequest, 'VERIFIED_EMPTY_NOT_COMMITTED', {
    currentSlot: { state: 'EMPTY', checkedAt }, retryExchangeId: '0cb7ea9f-677b-4c48-a9bc-453f59a4a8f3',
  });
  const time = Date.parse(checkedAt);
  assert.deepEqual(decodeReply(response, nativeRequest, time - 1, time + 1), {
    outcome: 'VERIFIED_EMPTY_NOT_COMMITTED', receipt: null, currentSlot: { state: 'EMPTY', checkedAt },
    retryExchangeId: response.retryExchangeId,
  });
  assert.equal(decodeReply(response, { ...nativeRequest, exchangeId: id(80) }, time - 1, time + 1), null);
});

test('opening is read-only and concurrent deliberate sends commit at most one exact payload', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }));
  assert.equal((await h.broker(message('load'))).outcome, 'EMPTY');
  assert.deepEqual(h.outbound, []);
  assert.deepEqual(h.dataWrites, []);
  const [first, duplicate] = await Promise.all([h.broker(message('send', capture)), h.broker(message('send', capture))]);
  assert.equal(first.outcome, 'COMMITTED');
  assert.equal(first.operationToken, operationId);
  assert.equal(first.currentSlot, null);
  assert.equal(duplicate.received, true);
  assert.equal(h.outbound.length, 1);
  assert.deepEqual(h.outbound[0], { ...request, payload: canonicalListing(observation).payload });
  assert.deepEqual(Object.keys(h.share()).sort(), ['approvedAt', 'attemptExchangeId', 'initialRefused', 'operationId', 'payloadSha256', 'receipt', 'version']);
  assert.equal(JSON.stringify(h.dataWrites).includes('owned-listing'), false);
  assert.equal(JSON.stringify(h.dataWrites).includes(observation.title), false);
});

test('a later correlated check recovers the original lost receipt without sending again', async () => {
  const h = harness();
  let late;
  h.host(() => new Promise(resolve => { late = resolve; }));
  assert.equal((await h.broker(message('send', capture))).outcome, 'UNCONFIRMED');
  const reopened = h.create();
  const restored = await reopened(message('load'));
  assert.equal(restored.outcome, 'UNCONFIRMED');
  assert.equal(restored.operationToken, operationId);
  assert.equal(restored.canSend, false);
  assert.equal(restored.canRetry, false);
  h.host(sent => answer(sent, 'RECORDED_FOR_THIS_SEND', { ...commit, currentSlot: empty }));
  const checked = await reopened(message('check'));
  late(answer(h.outbound[0], 'COMMITTED', commit));
  assert.deepEqual(h.outbound, [{ ...request, payload: canonicalListing(observation).payload }, statusRequest]);
  assert.equal(checked.received, true);
  assert.deepEqual(checked.currentSlot, empty);
  assert.equal((await reopened(message('load'))).currentSlot, null);
  h.host(sent => answer(sent, 'UNAVAILABLE', { currentSlot: empty }));
  const unavailable = await reopened(message('check'));
  assert.equal(unavailable.received, true);
  assert.deepEqual(unavailable.currentSlot, unknown);
});

test('checking a refused or superseded popup operation cannot inspect the current record', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }));
  assert.equal((await h.broker(message('send', capture))).operationToken, operationId);
  h.host(sent => answer(sent, 'RECORDED_FOR_THIS_SEND', { ...commit, currentSlot: empty }));
  await h.broker(message('check'));
  const otherOperation = id(60), laterCapture = { ...capture, observation: { ...observation, observedAt: observedCheck } };
  h.host(() => null);
  const later = await h.broker(message('send', laterCapture, null, otherOperation));
  assert.equal(later.operationToken, otherOperation);
  assert.equal(later.received, false);
  const unrelated = await h.broker(message('check'));
  assert.equal(unrelated.operationToken, null);
  assert.equal(unrelated.outcome, 'UNCONFIRMED');
  assert.equal(h.outbound.length, 3);
  assert.equal((await h.broker(message('load'))).operationToken, otherOperation);
});

test('only the newest positive empty grant permits one same-operation, same-payload retry', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'OCCUPIED_DIFFERENT'));
  assert.equal((await h.broker(message('send', capture))).outcome, 'OCCUPIED_DIFFERENT');
  assert.equal((await h.broker(message('retry', capture))).canRetry, false);
  h.host(sent => answer(sent, 'UNAVAILABLE', { currentSlot: empty }));
  assert.equal((await h.broker(message('check'))).canRetry, false);
  const oldGrant = id(50), newest = id(51);
  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: oldGrant }));
  assert.equal((await h.broker(message('check'))).retryToken, oldGrant);
  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: newest }));
  assert.equal((await h.broker(message('check'))).retryToken, newest);
  const superseded = await h.broker(message('retry', capture, oldGrant));
  assert.equal(superseded.canRetry, false);
  assert.equal(superseded.retryToken, null);
  assert.equal((await h.broker(message('load'))).canRetry, false);
  const reread = { ...capture, observation: { ...observation, observedAt: '2026-12-01T10:00:00Z' } };
  assert.equal((await h.broker(message('retry', reread, newest))).outcome, 'STALE_PREVIEW');
  h.host(sent => answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: newest }));
  assert.equal((await h.broker(message('retry', capture, newest))).outcome, 'COMMITTED');
  assert.equal((await h.broker(message('retry', capture, newest))).canRetry, false);
  const submissions = h.outbound.filter(sent => sent.kind === 'SUBMIT');
  assert.deepEqual(submissions, [request, { ...request, exchangeId: newest }].map(sent => ({ ...sent, payload: canonicalListing(observation).payload })));
});

test('withholds stale or expired retries and makes zero native calls on a stale initial preview', async () => {
  const h = harness();
  h.current(false);
  assert.equal((await h.broker(message('send', capture))).outcome, 'STALE_PREVIEW');
  assert.equal(h.share(), null);
  assert.deepEqual(h.outbound, []);
  h.current(true);
  h.host(sent => answer(sent, 'OCCUPIED_DIFFERENT'));
  await h.broker(message('send', capture));
  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: id(51) }));
  await h.broker(message('check'));
  h.clock(checkMs + 24 * 60 * 60 * 1000);
  assert.equal((await h.broker(message('retry', capture, id(51)))).canRetry, false);
  assert.equal(h.outbound.filter(sent => sent.kind === 'SUBMIT').length, 1);
});

test('a proved initial refusal can be replaced only by a fresh reviewed send', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'BUSY_REFUSED'));
  const refused = await h.broker(message('send', capture));
  assert.equal(refused.outcome, 'BUSY_REFUSED');
  assert.equal(refused.operationToken, operationId);
  assert.equal(refused.canSend, true);
  assert.equal(refused.canRetry, false);

  const reopened = h.create();
  assert.equal((await reopened(message('load'))).canSend, true);
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT']);
  h.host(sent => answer(sent, 'UNAVAILABLE', { currentSlot: empty }));
  const checked = await reopened(message('check'));
  assert.equal(checked.outcome, 'BUSY_REFUSED');
  assert.equal(checked.canSend, true);
  assert.equal(checked.canRetry, false);
  assert.equal((await reopened(message('retry', capture, id(51)))).canRetry, false);
  const oldPreview = await reopened(message('send', capture, null, id(60)));
  assert.equal(oldPreview.outcome, 'STALE_PREVIEW');
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS']);

  const newCapture = { ...capture, observation: { ...observation, observedAt: observedCheck } };
  h.host(sent => answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }));
  const subsequent = await reopened(message('send', newCapture, null, id(61)));
  assert.equal(subsequent.received, true);
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS', 'SUBMIT']);
  assert.equal(h.outbound[2].operationId, id(61));
});

test('missing initial replies and refusal of a retry leave the original operation fenced', async () => {
  const h = harness();
  h.host(() => null);
  const uncertain = await h.broker(message('send', capture));
  assert.equal(uncertain.canSend, false);
  h.host(sent => answer(sent, 'UNAVAILABLE', { currentSlot: empty }));
  assert.equal((await h.broker(message('check'))).canSend, false);
  const newCapture = { ...capture, observation: { ...observation, observedAt: observedCheck } };
  assert.equal((await h.broker(message('send', newCapture, null, id(60)))).canSend, false);
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS']);

  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: id(51) }));
  assert.equal((await h.broker(message('check'))).canRetry, true);
  h.host(sent => answer(sent, 'BUSY_REFUSED'));
  const refusedRetry = await h.broker(message('retry', capture, id(51)));
  assert.equal(refusedRetry.outcome, 'BUSY_REFUSED');
  assert.equal(refusedRetry.canSend, false);
  assert.equal((await h.create()(message('load'))).canSend, false);
  assert.equal((await h.broker(message('send', newCapture, null, id(61)))).canSend, false);
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS', 'STATUS', 'SUBMIT']);
});

test('rejoins the visible tab and the approved source values immediately before dispatch', async () => {
  const active = { id: 7, windowId: 3, active: true, url: FIXTURE_URL };
  const binding = capture.binding;
  const approved = { ...canonicalListing(observation), binding };
  const makeApi = ({ tab = active, changed = observation, witness = binding.documentId } = {}) => ({
    tabs: { query: async () => [tab] },
    scripting: { executeScript: async ({ target, args }) => target.documentIds ?
      [{ frameId: 0, documentId: binding.documentId, result: { kind: 'preview', observation: { ...changed, observedAt: args[1] } } }] :
      [{ frameId: 0, documentId: witness, result: true }] },
  });
  assert.equal(await captureIsCurrent(makeApi(), approved), true);
  assert.equal(await captureIsCurrent(makeApi({ tab: { ...active, id: 8 } }), approved), false);
  assert.equal(await captureIsCurrent(makeApi({ changed: { ...observation, employer: 'Changed' } }), approved), false);
  assert.equal(await captureIsCurrent(makeApi({ witness: 'replaced-document' }), approved), false);
});

test('accepts only the popup sender and uses the fixed host through the browser API', async () => {
  let listener, stored = {}, sends = 0;
  const extension = 'abcdefghijklmnopabcdefghijklmnop';
  const popup = 'chrome-extension://' + extension + '/popup.html';
  const runtime = {
    id: extension, getURL: () => popup, onMessage: { addListener: value => { listener = value; } },
    sendNativeMessage: (host, sent, reply) => {
      assert.equal(host, HOST_NAME); sends++;
      reply(answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }));
    },
    sendMessage: (request, reply) => { listener(request, { id: extension, url: popup }, reply); },
  };
  installDelivery({
    runtime, storage: { local: { get: async () => stored, set: async value => { stored = value; }, remove: async () => { stored = {}; } } },
    tabs: { query: async () => [{ id: 7, windowId: 3, url: FIXTURE_URL, active: true }] },
    scripting: { executeScript: async ({ target }) => [{ frameId: 0, documentId: capture.binding.documentId,
      result: target.documentIds ? { kind: 'preview', observation } : true }] },
  });
  for (const sender of [{ id: 'foreign', url: popup }, { id: extension, url: FIXTURE_URL }, { id: extension, url: popup, tab: { id: 7 } }]) {
    assert.equal(listener(message('send', capture), sender, () => assert.fail('foreign sender')), false);
  }
  const client = createDeliveryClient({ runtime });
  assert.equal((await client.load()).outcome, 'EMPTY');
  assert.equal(sends, 0);
  assert.equal((await client.send(capture, operationId)).received, true);
  assert.equal(sends, 1);
});

test('the popup uses the exact native grant only on a separate Retry action', async () => {
  const grant = id(80);
  const calls = [];
  let receive, storage = {}, view;
  const extension = 'abcdefghijklmnopabcdefghijklmnop';
  const popup = 'chrome-extension://' + extension + '/popup.html';
  const tabs = { query: async () => [{ id: 7, windowId: 3, active: true, url: FIXTURE_URL }] };
  const scripting = { executeScript: async ({ target, args }) => [{
    frameId: 0, documentId: capture.binding.documentId,
    result: target.documentIds ? { kind: 'preview', observation: { ...observation, observedAt: args[1] } } : true,
  }] };
  const runtime = {
    id: extension, getURL: () => popup, onMessage: { addListener: listener => { receive = listener; } },
    sendMessage: (message, reply) => receive(message, { id: extension, url: popup }, reply),
    sendNativeMessage: (host, sent, reply) => {
      assert.equal(host, HOST_NAME);
      calls.push(sent);
      if (sent.kind === 'STATUS') return reply(answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', {
        currentSlot: { state: 'EMPTY', checkedAt: new Date().toISOString() }, retryExchangeId: grant,
      }));
      if (calls.length === 1) return reply(answer(sent, 'OCCUPIED_DIFFERENT'));
      return reply(answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }));
    },
  };
  installDelivery({ runtime, tabs, scripting, storage: { local: {
    get: async () => structuredClone(storage),
    set: async value => { storage = structuredClone(value); },
  } } });
  const controller = createController({
    api: { tabs, scripting }, delivery: createDeliveryClient({ runtime }), view: { render: next => { view = next; } },
    now: () => new Date(observation.observedAt), makeOperationId: () => operationId,
  });
  await new Promise(resolve => setImmediate(resolve));
  await controller.read();
  assert.equal(view.delivery.send, true);
  assert.deepEqual(calls, []);
  await controller.send();
  await controller.check();
  assert.equal(view.delivery.retry, true);
  assert.deepEqual(calls.map(call => call.kind), ['SUBMIT', 'STATUS']);
  assert.equal(Object.hasOwn(calls[1], 'payload'), false);
  await controller.retry();
  assert.deepEqual(calls[2], { ...calls[0], exchangeId: grant });
  assert.equal(calls[2].operationId, operationId);
  const browserObservation = { ...observation, observedAt: new Date(observation.observedAt).toISOString() };
  const expected = canonicalListing(browserObservation);
  assert.deepEqual(calls[2].payload, expected.payload);
  assert.equal(calls[2].payloadSha256, await listingDigest(expected.bytes));
  assert.equal(view.delivery.retry, false);
  assert.match(view.delivery.message, /reached Kareero/);
  assert.doesNotMatch(JSON.stringify(view.delivery), new RegExp(operationId + '|' + grant));
  controller.dispose();
});
