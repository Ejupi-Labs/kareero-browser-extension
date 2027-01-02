import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createDeliveryBroker, captureIsCurrent, installDelivery } from '../src/listing-delivery-background.mjs';
import { createDeliveryClient } from '../src/listing-delivery-client.mjs';
import { hasFirefoxTransfer } from '../src/firefox-transfer-permission.mjs';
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
  let handler = () => null, current = () => true, rejectRemoval = false, losePromotion = false, count = 1, clock = checkMs;
  const storage = {
    readRecord: async () => structuredClone(retained),
    writeRecord: async value => {
      if (value === null && rejectRemoval) throw new Error('Temporary rollback failure');
      retained = structuredClone(value); dataWrites.push(retained);
      if (value?.prepared === false && losePromotion) throw new Error('Promotion acknowledgment lost');
    },
  };
  const create = () => createDeliveryBroker({
    ...storage, mintId: () => id(++count), now: () => clock, timeoutMs: 10,
    checkCapture: async () => current(), sendNative: envelope => { outbound.push(envelope); return handler(envelope); },
  });
  return {
    broker: create(), create, outbound, dataWrites, share: () => retained,
    host(fn) { handler = fn; }, current(value) { current = typeof value === 'function' ? value : () => value; },
    rejectRemoval() { rejectRemoval = true; }, losePromotion() { losePromotion = true; }, clock(value) { clock = value; },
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
  assert.deepEqual(Object.keys(h.share()).sort(), ['approvedAt', 'attemptExchangeId', 'initialRefused', 'operationId', 'payloadSha256', 'prepared', 'priorReceipt', 'receipt', 'version']);
  assert.equal(JSON.stringify(h.dataWrites).includes('owned-listing'), false);
  assert.equal(JSON.stringify(h.dataWrites).includes(observation.title), false);
});

test('a late Firefox permission read cannot dispatch a timed-out status check', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'COMMITTED', commit));
  assert.equal((await h.broker(message('send', capture))).outcome, 'COMMITTED');
  const pending = latch(), outbound = [];
  const broker = createDeliveryBroker({
    readRecord: async () => structuredClone(h.share()), writeRecord: async () => {},
    checkCapture: async () => true, checkStatusPermission: () => pending.wait.then(() => true),
    sendNative: request => { outbound.push(request); },
    timeoutMs: 8, mintId: () => id(3), now: () => checkMs,
  });
  const result = await broker(message('check'));
  assert.equal(result.received, true);
  assert.equal(result.canRetry, false);
  pending.open();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(outbound, []);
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
  assert.deepEqual(unavailable.currentSlot, empty);
  assert.equal(unavailable.canSend, false);
  assert.equal(unavailable.canRetry, false);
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
  assert.equal(later.priorReceived, true);
  assert.deepEqual(h.share().priorReceipt, { operationId, payloadSha256: digest, ...commit });
  const unrelated = await h.broker(message('check'));
  assert.equal(unrelated.operationToken, null);
  assert.equal(unrelated.outcome, 'UNCONFIRMED');
  assert.equal(h.outbound.length, 3);
  const reopened = h.create();
  const restored = await reopened(message('load'));
  assert.equal(restored.operationToken, otherOperation);
  assert.equal(restored.received, false);
  assert.equal(restored.priorReceived, true);
  h.host(sent => answer(sent, 'UNAVAILABLE', { currentSlot: empty }));
  const checked = await reopened(message('check', null, null, otherOperation));
  assert.equal(checked.outcome, 'UNCONFIRMED');
  assert.equal(checked.received, false);
  assert.equal(checked.priorReceived, true);
  assert.deepEqual(checked.currentSlot, empty);
  assert.equal(checked.canSend, false);
  assert.equal(checked.canRetry, false);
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

test('a wait alone preserves the in-memory grant and a new broker requires another deliberate Check', async t => {
  for (const delay of [24000, 105000]) for (const restart of [false, true]) {
    await t.test(delay + (restart ? ' with restart' : ' in place'), async () => {
      const h = harness();
      h.host(sent => answer(sent, 'OCCUPIED_DIFFERENT'));
      await h.broker(message('send', capture));
      h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: id(57) }));
      const checked = await h.broker(message('check'));
      assert.equal(checked.retryToken, id(57));
      const saved = structuredClone(h.share()), writes = h.dataWrites.length;
      h.clock(checkMs + delay);
      const broker = restart ? h.create() : h.broker;
      h.host(sent => answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: id(57) }));
      const outcome = await broker(message('retry', capture, checked.retryToken));
      assert.equal(outcome.canRetry, false);
      assert.equal(outcome.received, !restart);
      if (restart) {
        assert.equal(outcome.outcome, 'UNCONFIRMED');
        assert.equal(outcome.canCheck, true);
        assert.equal(outcome.operationToken, operationId);
        assert.deepEqual(h.share(), saved);
        assert.equal(h.dataWrites.length, writes);
        assert.deepEqual(h.outbound.map(item => item.kind), ['SUBMIT', 'STATUS']);
      } else {
        assert.equal(outcome.outcome, 'COMMITTED');
        assert.deepEqual(h.outbound.map(item => item.kind), ['SUBMIT', 'STATUS', 'SUBMIT']);
        assert.deepEqual(h.outbound[2], {...h.outbound[0], exchangeId: id(57)});
      }
    });
  }
});

test('withholds stale or expired retries and makes zero native calls on a stale initial preview', async () => {
  const h = harness();
  h.current(false);
  assert.equal((await h.broker(message('send', capture))).outcome, 'STALE_PREVIEW');
  assert.equal(h.share(), null);
  assert.deepEqual(h.outbound, []);
  assert.deepEqual(h.dataWrites, []);
  h.current(true);
  h.host(sent => answer(sent, 'OCCUPIED_DIFFERENT'));
  await h.broker(message('send', capture));
  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: id(51) }));
  await h.broker(message('check'));
  h.clock(checkMs + 24 * 60 * 60 * 1000);
  assert.equal((await h.broker(message('retry', capture, id(51)))).canRetry, false);
  assert.equal(h.outbound.filter(sent => sent.kind === 'SUBMIT').length, 1);
});

test('a failed final witness and rollback still prove that no submit left the browser', async () => {
  const h = harness();
  let witnesses = 0;
  h.current(() => ++witnesses === 1);
  h.rejectRemoval();
  const refused = await h.broker(message('send', capture));
  assert.equal(witnesses, 2);
  assert.equal(refused.outcome, 'STALE_PREVIEW');
  assert.equal(refused.operationToken, operationId);
  assert.equal(h.share().prepared, true);
  assert.deepEqual(h.outbound, []);

  const reopened = h.create();
  const restored = await reopened(message('load'));
  assert.equal(restored.outcome, 'NOT_DISPATCHED');
  assert.equal(restored.operationToken, operationId);
  assert.equal(restored.canSend, true);
  assert.equal(restored.canRetry, false);
  assert.deepEqual(await reopened(message('check')), restored);
  assert.deepEqual(h.outbound, []);
  h.current(true);
  h.host(sent => {
    assert.equal(h.share().prepared, false);
    return answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId });
  });
  const freshCapture = { ...capture, observation: { ...observation, observedAt: observedCheck } };
  const sent = await reopened(message('send', freshCapture, null, id(60)));
  assert.equal(sent.outcome, 'COMMITTED');
  assert.deepEqual(h.outbound.map(value => value.operationId), [id(60)]);
});

test('an unacknowledged possible-dispatch write never dispatches and stays unconfirmed across restart', async () => {
  const h = harness();
  h.losePromotion();
  const refused = await h.broker(message('send', capture));
  assert.equal(refused.outcome, 'UNCONFIRMED');
  assert.equal(refused.operationToken, operationId);
  assert.equal(h.share().prepared, false);
  assert.deepEqual(h.outbound, []);
  const reopened = h.create();
  const retained = await reopened(message('load'));
  assert.equal(retained.outcome, 'UNCONFIRMED');
  assert.equal(retained.operationToken, operationId);
  assert.equal(retained.canSend, false);
  assert.equal(retained.canRetry, false);
  h.host(sent => answer(sent, 'UNAVAILABLE', { currentSlot: empty }));
  assert.equal((await reopened(message('check'))).outcome, 'UNCONFIRMED');
  assert.deepEqual(h.outbound.map(value => [value.kind, value.operationId]), [['STATUS', operationId]]);
});

test('a failed last retry witness keeps the earlier attempt and requires another exact Check', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'OCCUPIED_DIFFERENT'));
  await h.broker(message('send', capture));
  const grant = id(80);
  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: grant }));
  assert.equal((await h.broker(message('check'))).retryToken, grant);
  h.current(false);
  assert.equal((await h.broker(message('retry', capture, grant))).outcome, 'STALE_PREVIEW');
  assert.equal(h.share().attemptExchangeId, attempt);
  h.current(true);
  assert.equal((await h.broker(message('retry', capture, grant))).canRetry, false);
  assert.deepEqual(h.outbound.map(value => value.kind), ['SUBMIT', 'STATUS']);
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

function browserEvent() {
  const listeners = new Set();
  return {
    addListener(listener) { listeners.add(listener); },
    removeListener(listener) { listeners.delete(listener); },
    emit(...args) { for (const listener of [...listeners]) listener(...args); },
    get size() { return listeners.size; },
  };
}

test('rejoins the visible tab and the approved source values immediately before dispatch', async () => {
  const active = { id: 7, windowId: 3, active: true, url: FIXTURE_URL };
  const binding = capture.binding;
  const approved = { ...canonicalListing(observation), binding };
  const makeApi = ({ tab = active, changed = observation, final = changed, witness = binding.documentId } = {}) => ({
    tabs: { query: async () => [tab], onActivated: browserEvent() },
    windows: { onFocusChanged: browserEvent(), get: async id => ({ id, focused: true }) },
    scripting: { executeScript: async ({ target, args }) => [{
      frameId: 0, documentId: target.documentIds ? binding.documentId : witness,
      result: { kind: 'preview', observation: { ...(target.documentIds ? changed : final), observedAt: args[1] } },
    }] },
  });
  assert.equal(await captureIsCurrent(makeApi(), approved), true);
  const displaced = makeApi();
  displaced.windows.get = async () => ({ id: 4, focused: true });
  assert.equal(await captureIsCurrent(displaced, approved), false);
  assert.equal(await captureIsCurrent(makeApi({ tab: { ...active, id: 8 } }), approved), false);
  assert.equal(await captureIsCurrent(makeApi({ changed: { ...observation, employer: 'Changed' } }), approved), false);
  assert.equal(await captureIsCurrent(makeApi({ witness: 'replaced-document' }), approved), false);
  assert.equal(await captureIsCurrent(makeApi({ final: { ...observation, title: 'Changed at the final read' } }), approved), false);
});

test('one-shot Chromium messages can load metadata but cannot submit or retry', async () => {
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
    tabs: { query: async () => [{ id: 7, windowId: 3, url: FIXTURE_URL, active: true }], onActivated: browserEvent() },
    windows: { onFocusChanged: browserEvent(), get: async id => ({ id, focused: true }) },
    scripting: { executeScript: async () => [{ frameId: 0, documentId: capture.binding.documentId,
      result: { kind: 'preview', observation } }] },
  });
  for (const sender of [{ id: 'foreign', url: popup }, { id: extension, url: FIXTURE_URL }, { id: extension, url: popup, tab: { id: 7 } }]) {
    assert.equal(listener(message('send', capture), sender, () => assert.fail('foreign sender')), false);
  }
  const client = createDeliveryClient({ runtime });
  assert.equal((await client.load()).outcome, 'EMPTY');
  assert.equal(sends, 0);
  assert.equal((await client.send(capture, operationId)).received, false);
  for (const action of ['send', 'retry']) {
    assert.equal(listener(message(action, capture), {id: extension, url: popup}, () => assert.fail('one-shot approval')), false);
  }
  assert.equal(sends, 0);
});

test('paired Firefox uses its own popup UUID, Promise transport and a live permission check', async () => {
  const addon = 'listing-inbox@kareero.org', popup = 'moz-extension://'+id(87)+'/popup.html';
  let listener, stored = {}, reads = 0, allow = false, revokeDuring = 0;
  let liveObservation = observation, changeDuringGrantRead = false;
  const sent = [], removed = browserEvent();
  const sender = {id:addon, url:popup};
  const runtime = {
    id:addon, getURL:() => popup, onMessage:{addListener:fn => {listener=fn;}},
    async sendMessage(request) {return listener(request,sender);},
    async sendNativeMessage(...args) {
      assert.equal(args.length,2);
      assert.equal(args[0],HOST_NAME);
      const request=args[1]; sent.push(request);
      return answer(request,'COMMITTED',{commitReceiptId:receiptId, committedExchangeId:request.exchangeId});
    },
  };
  const api = {
    runtime, storage:{local:{get:async () => stored,set:async value => {stored=value;},remove:async () => {stored={};}}},
    windows:{get:async id => ({id,focused:true}), onFocusChanged:browserEvent()},
    tabs:{query:async () => [{id:7,windowId:3,active:true,url:FIXTURE_URL}],
      onActivated:browserEvent(),onUpdated:browserEvent(),onRemoved:browserEvent()},
    scripting:{executeScript:async () => [{frameId:0,documentId:capture.binding.documentId,result:{kind:'preview',observation:liveObservation}}]},
    permissions:{onRemoved:removed, getAll:async () => {
      if (++reads===revokeDuring) removed.emit({permissions:['nativeMessaging']});
      if (changeDuringGrantRead && stored.listingDelivery?.prepared === false) {
        liveObservation = {...observation, title: 'The posting changed during the permission read'};
      }
      return allow ? {permissions:['nativeMessaging'],data_collection:['browsingActivity','websiteContent']} : {};
    }},
  };
  installDelivery(api,hasFirefoxTransfer);
  for (const foreign of [{...sender,id:'listing-preview@kareero.org'}, {...sender,url:'moz-extension://'+id(88)+'/popup.html'},
    {...sender,tab:{id:7}}]) assert.equal(listener(message('send',capture),foreign),false);
  const client=createDeliveryClient(api,true);
  assert.equal((await client.load()).outcome,'EMPTY');
  assert.equal(sent.length,0);
  assert.equal((await client.send(capture,operationId)).received,false);
  assert.equal(sent.length,0);
  allow=true;
  revokeDuring=reads+2;
  assert.equal((await client.send(capture,operationId)).received,false);
  assert.equal(sent.length,0);
  assert.equal((await client.load()).outcome,'EMPTY');
  revokeDuring=0;
  changeDuringGrantRead=true;
  assert.equal((await client.send(capture,id(74))).received,false);
  assert.notEqual(liveObservation.title,observation.title);
  assert.equal(sent.length,0);
  changeDuringGrantRead=false;
  liveObservation=observation;
  const confirmed=await client.send(capture,id(75));
  assert.equal(confirmed.received,true);
  assert.equal(sent.length,1);
  assert.equal(sent[0].payload.observedAt,observation.observedAt);
  allow=false;
  const check=await client.check(confirmed.operationToken);
  assert.equal(check.received,true);
  assert.equal(check.currentSlot.state,'UNKNOWN');
  assert.equal(sent.length,1);
});

async function popupSurface(nativeReply, operations = [operationId], timeoutMs = 8000) {
  const calls = [], faults = {};
  let receive, storage = {}, view, observedAt = observation.observedAt, operationIndex = 0, controller;
  const extension = 'abcdefghijklmnopabcdefghijklmnop';
  const popup = 'chrome-extension://' + extension + '/popup.html';
  const onActivated = browserEvent(), onFocusChanged = browserEvent();
  const windows = { onFocusChanged, getCurrent: async () => ({id: faults.popupWindowId ?? 3}), async get(id) {
    faults.onWindowQuery?.(id);
    return { id, focused: faults.windowFocused !== false };
  } };
  const tabs = { onActivated, onRemoved: browserEvent(), onUpdated: browserEvent(), onReplaced: browserEvent(), query: async () => {
    faults.onTabQuery?.();
    return [{ id: 7, windowId: 3, active: true, url: FIXTURE_URL }];
  } };
  const scripting = { executeScript: async ({ target, args }) => {
    const changed = faults.finalWitness && storage.listingDelivery?.prepared && target.frameIds;
    const title = changed ? 'Listing changed after review' : faults.currentTitle ?? observation.title;
    if (args) faults.onFieldsRead?.();
    if (args?.[2] === true) await faults.awaitDeliveryFields?.(target);
    const result = args?.[2] === true && faults.documentVisible === false ? { kind: 'unverifiable' }
      : args ? { kind: 'preview', observation: { ...observation, title, observedAt: args[1] } } : true;
    return [{ frameId: 0, documentId: capture.binding.documentId, result }];
  } };
  const runtime = {
    id: extension, getURL: path => 'chrome-extension://' + extension + '/' + path,
    onMessage: { addListener: listener => { receive = listener; } },
    sendMessage: (message, reply) => receive(message, { id: extension, url: popup }, reply),
    sendNativeMessage: (host, sent, reply) => {
      assert.equal(host, HOST_NAME);
      calls.push(sent);
      reply(nativeReply(sent, calls));
    },
  };
  const popupWindow = new EventTarget();
  popupWindow.document = Object.assign(new EventTarget(), {
    visibilityState: 'visible', hasFocus: () => faults.popupFocused !== false,
  });
  popupWindow.navigator = {serviceWorker: new EventTarget()};
  const extensionViews = { getViews: ({type}) => type === 'popup' && !faults.foreignView ? [popupWindow] : [] };
  runtime.connect = ({name}) => {
    const makePort = () => ({name, onMessage: browserEvent(), onDisconnect: browserEvent()});
    const client = makePort(), worker = makePort();
    worker.sender = faults.sender ?? {id: extension, url: popup};
    let connected = true;
    function disconnect() {
      if (!connected) return;
      connected = false;
      client.onDisconnect.emit();
      worker.onDisconnect.emit();
    }
    for (const [from, to] of [[client, worker], [worker, client]]) {
      from.disconnect = disconnect;
      from.postMessage = value => {
        if (!connected) throw new Error('Port closed');
        if (faults.writeFailed && from === client) throw new Error('Port write failed');
        queueMicrotask(() => { if (connected) to.onMessage.emit(structuredClone(value)); });
      };
    }
    faults.disconnect = disconnect;
    runtime.onConnect.emit(worker);
    return client;
  };
  const windowClient = {url: popup, id: 'popup-client', focused: true, visibilityState: 'visible',
    postMessage(data) {
      const event = Object.assign(new Event('message'), {data, source: {scriptURL: runtime.getURL('listing-delivery-background.mjs')}});
      queueMicrotask(() => popupWindow.navigator.serviceWorker.dispatchEvent(event));
    },
  };
  const windowClients = {matchAll: async () => faults.popupClients ?? [windowClient]};
  const local = {
    get: async () => {
      if (faults.readbackFailed) {
        faults.readbackFailed = false;
        throw new Error('Temporary read failure');
      }
      if (faults.pauseReadback) {
        const pause = faults.pauseReadback;
        faults.pauseReadback = null;
        await pause();
      }
      return structuredClone(storage);
    },
    set: async value => {
      const current = storage.listingDelivery;
      const incoming = value.listingDelivery;
      if (incoming.receipt && faults.rejectReceipt) throw new Error('Receipt cache write failed before commit');
      if (current?.prepared === false && incoming.prepared && current.operationId === incoming.operationId && faults.rejectWithheld) {
        throw new Error('No-dispatch marker could not be persisted');
      }
      if (incoming.prepared && faults.rejectPrepare) {
        if (faults.pausePrepare) await faults.pausePrepare();
        faults.readbackFailed = faults.failNextReadback;
        throw new Error('Prepared write failed before commit');
      }
      storage = structuredClone(value);
      if (current?.prepared && incoming.prepared === false && current.operationId !== incoming.operationId && faults.loseRestore) {
        await faults.loseRestore();
        throw new Error('Restoration acknowledgment lost');
      }
      if (incoming.prepared === false && current?.prepared) {
        if (faults.pausePromotion) await faults.pausePromotion();
        if (faults.promotion) throw new Error('Promotion acknowledgment lost');
      }
    },
    remove: async () => {
      if (faults.restore) throw new Error('Temporary rollback failure');
      storage = {};
    },
  };
  const restartWorker = () => {
    runtime.onConnect = browserEvent();
    installDelivery({ runtime, tabs, windows, scripting, storage: {local} }, null, windowClients);
  };
  async function reopenPopup() {
    controller?.dispose();
    controller = createController({
      api: { tabs, windows, scripting }, delivery: createDeliveryClient({ runtime, tabs, windows, extension: extensionViews }, false, popupWindow), view: { render: next => { view = next; } },
      now: () => new Date(observedAt), makeOperationId: () => operations[operationIndex++], timeoutMs,
    });
    await new Promise(resolve => setImmediate(resolve));
    return controller;
  }
  restartWorker();
  await reopenPopup();
  return { calls, controller, faults, popupWindow, tabs, view: () => view, restartWorker, reopenPopup, onActivated, onFocusChanged,
    setObservedAt: value => { observedAt = value; } };
}

const freshEmpty = () => ({ state: 'EMPTY', checkedAt: new Date().toISOString() });

test('Chrome delivers once from its focused action popup when its owning window reports blurred', async () => {
  const {controller, calls, faults, view} = await popupSurface(firstReceipt);
  faults.windowFocused = false;
  await controller.read();
  await controller.send();
  await controller.send();
  assert.deepEqual(calls.map(call => call.kind), ['SUBMIT']);
  assert.equal(calls[0].operationId, operationId);
  assert.equal(view().delivery.send, false);
});

test('Chrome requires the live original popup throughout delivery', async () => {
  for (const change of [
    ({faults}) => { faults.popupWindowId = 4; },
    ({faults}) => { faults.popupFocused = false; },
    ({popupWindow}) => { popupWindow.document.visibilityState = 'hidden'; },
    ({popupWindow}) => { popupWindow.dispatchEvent(new Event('blur')); },
    ({faults}) => { faults.disconnect(); },
    ({onFocusChanged}) => { onFocusChanged.emit(4); },
    ({tabs}) => { tabs.onUpdated.emit(7, {status: 'loading'}); },
    ({tabs}) => { tabs.onReplaced.emit(8, 7); },
    ({tabs}) => { tabs.onRemoved.emit(7); },
    ({faults}) => { faults.foreignView = true; },
    ({faults}) => { faults.popupClients = []; },
    ({faults}) => { faults.popupClients = [1, 2].map(n => ({
      url: 'chrome-extension://abcdefghijklmnopabcdefghijklmnop/popup.html',
      id: 'popup-' + n, focused: true, visibilityState: 'visible',
    })); },
    ({faults}) => { faults.popupClients = [
      {url: 'chrome-extension://abcdefghijklmnopabcdefghijklmnop/popup.html',
       id: 'replacement', focused: true, visibilityState: 'visible'},
    ]; },
  ]) {
    const surface = await popupSurface(firstReceipt);
    surface.faults.windowFocused = false;
    await surface.controller.read();
    surface.faults.pausePromotion = () => change(surface);
    await surface.controller.send();
    assert.equal(surface.calls.length, 0);
    surface.controller.dispose();
  }
});

test('a foreign Chrome port or a failed initial write cannot start delivery', async () => {
  for (const fault of [{sender: {id: 'foreign'}}, {writeFailed: true}]) {
    const surface = await popupSurface(firstReceipt);
    await surface.controller.read();
    Object.assign(surface.faults, fault);
    await surface.controller.send();
    assert.deepEqual(surface.calls, []);
    assert.equal(surface.onFocusChanged.size, 1);
    surface.controller.dispose();
  }
});

test('the popup uses the exact native grant only on a separate Retry action', async () => {
  const grant = id(80);
  const surface = await popupSurface((sent, calls) => {
    if (sent.kind === 'STATUS') return answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', {
      currentSlot: freshEmpty(), retryExchangeId: grant,
    });
    if (calls.length === 1) return answer(sent, 'OCCUPIED_DIFFERENT');
    return answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId });
  });
  const { calls, controller, view } = surface;
  await controller.read();
  assert.equal(view().delivery.send, true);
  assert.deepEqual(calls, []);
  await controller.send();
  await controller.check();
  assert.equal(view().delivery.retry, true);
  assert.deepEqual(calls.map(call => call.kind), ['SUBMIT', 'STATUS']);
  assert.equal(Object.hasOwn(calls[1], 'payload'), false);
  await controller.retry();
  assert.deepEqual(calls[2], { ...calls[0], exchangeId: grant });
  assert.equal(calls[2].operationId, operationId);
  const browserObservation = { ...observation, observedAt: new Date(observation.observedAt).toISOString() };
  const expected = canonicalListing(browserObservation);
  assert.deepEqual(calls[2].payload, expected.payload);
  assert.equal(calls[2].payloadSha256, await listingDigest(expected.bytes));
  assert.equal(view().delivery.retry, false);
  assert.match(view().delivery.message, /reached Kareero/);
  assert.doesNotMatch(JSON.stringify(view().delivery), new RegExp(operationId + '|' + grant));
  controller.dispose();
});

test('after a worker restart the popup checks the original receipt before it can send a new preview', async () => {
  const refusedOperation = id(60), newOperation = id(61), newReceipt = id(91);
  const surface = await popupSurface((sent, calls) => {
    if (sent.kind === 'STATUS') return answer(sent, 'RECORDED_FOR_THIS_SEND', {
      commitReceiptId: receiptId, committedExchangeId: calls[0].exchangeId, currentSlot: freshEmpty(),
    });
    return answer(sent, 'COMMITTED', {
      commitReceiptId: sent.operationId === operationId ? receiptId : newReceipt, committedExchangeId: sent.exchangeId,
    });
  }, [operationId, refusedOperation, newOperation]);
  const { calls, controller, view, setObservedAt, restartWorker } = surface;
  await controller.read();
  await controller.send();
  await controller.check();
  setObservedAt(observedCheck);
  await controller.read();
  assert.equal(view().delivery.send, true);
  restartWorker();
  await controller.send();
  assert.equal(view().delivery.send, true);
  assert.equal(view().delivery.sendDisabled, true);
  assert.equal(view().delivery.check, true);
  await controller.send();
  assert.equal(view().observation.observedAt, new Date(observedCheck).toISOString());
  assert.deepEqual(calls.map(call => call.kind), ['SUBMIT', 'STATUS']);
  await controller.check();
  assert.equal(calls[2].operationId, operationId);
  assert.equal(view().delivery.send, true);
  await controller.send();
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
    ['SUBMIT', operationId], ['STATUS', operationId], ['STATUS', operationId], ['SUBMIT', newOperation],
  ]);
  assert.match(view().delivery.message, /reached Kareero/);
  controller.dispose();
});

test('a reopened popup can start a fresh reviewed send after a prepared rollback failure', async () => {
  const subsequentOperation = id(60);
  const surface = await popupSurface(sent => answer(sent, 'COMMITTED', {
    commitReceiptId: receiptId, committedExchangeId: sent.exchangeId,
  }), [operationId, subsequentOperation]);
  const { calls, controller, view, faults, restartWorker, reopenPopup, setObservedAt } = surface;
  faults.finalWitness = true;
  faults.restore = true;
  await controller.read();
  await controller.send();
  assert.equal(view().state, 'stale');
  assert.deepEqual(calls, []);
  restartWorker();
  const reopened = await reopenPopup();
  faults.finalWitness = false;
  setObservedAt(observedCheck);
  await reopened.read();
  await reopened.check();
  assert.match(view().delivery.message, /didn’t reach Kareero|wasn’t sent|did not reach Kareero/i);
  assert.equal(view().delivery.send, true);
  assert.equal(view().delivery.retry, false);
  assert.equal(view().observation.observedAt, new Date(observedCheck).toISOString());
  assert.deepEqual(calls, []);
  await reopened.send();
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [['SUBMIT', subsequentOperation]]);
  reopened.dispose();
});

test('a reopened popup checks an uncertain exact operation after a promotion or reply is lost', async () => {
  for (const losePromotion of [true, false]) {
    const surface = await popupSurface(sent => sent.kind === 'STATUS' ? answer(sent, 'UNAVAILABLE', { currentSlot: freshEmpty() }) : undefined);
    const { calls, controller, view, faults, restartWorker, reopenPopup } = surface;
    faults.promotion = losePromotion;
    await controller.read();
    await controller.send();
    assert.equal(calls.length, losePromotion ? 0 : 1);
    restartWorker();
    const reopened = await reopenPopup();
    assert.equal(view().delivery.check, true);
    assert.equal(view().delivery.send, false);
    await reopened.check();
    assert.deepEqual(calls.map(call => [call.kind, call.operationId]),
      losePromotion ? [['STATUS', operationId]] : [['SUBMIT', operationId], ['STATUS', operationId]]);
    assert.match(view().delivery.message, /Couldn’t confirm/);
    assert.equal(view().delivery.send, false);
    assert.equal(view().delivery.retry, false);
    reopened.dispose();
  }
});

function latch() {
  let open;
  const wait = new Promise(resolve => { open = resolve; });
  return { wait, open };
}

function firstReceipt(sent, calls) {
  return sent.kind === 'STATUS' ? answer(sent, 'RECORDED_FOR_THIS_SEND', {
    commitReceiptId: receiptId, committedExchangeId: calls[0].exchangeId, currentSlot: freshEmpty(),
  }) : answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId });
}

async function startReplacement(surface) {
  const { controller, setObservedAt } = surface;
  await controller.read();
  await controller.send();
  await controller.check();
  setObservedAt(observedCheck);
  await controller.read();
  assert.equal(surface.view().delivery.send, true);
}

test('a failed prepared write rebinds the previous receipt, with a read-only retry if readback was unavailable', async () => {
  for (const failNextReadback of [false, true]) {
    const next = id(60);
    const surface = await popupSurface(firstReceipt, [operationId, next]);
    const { controller, calls, view, faults } = surface;
    await startReplacement(surface);
    faults.rejectPrepare = true;
    faults.failNextReadback = failNextReadback;
    await controller.send();
    if (failNextReadback) {
      assert.match(view().delivery.message, /Couldn’t confirm/);
      await controller.check();
    }
    assert.equal(view().delivery.check, true);
    assert.equal(view().delivery.sendDisabled, true);
    assert.match(view().delivery.message, /Check the previous send/);
    assert.equal(view().observation.observedAt, new Date(observedCheck).toISOString());
    assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
      ['SUBMIT', operationId], ['STATUS', operationId],
    ]);
    await controller.check();
    assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
      ['SUBMIT', operationId], ['STATUS', operationId], ['STATUS', operationId],
    ]);
    assert.equal(view().delivery.send, true);
    controller.dispose();
  }
});

test('a lost stale-restoration reply rebinds the exact prior receipt without clearing the later preview', async () => {
  const next = id(60);
  const surface = await popupSurface(firstReceipt, [operationId, next]);
  const { controller, calls, view, faults, setObservedAt } = surface;
  await startReplacement(surface);
  const restoring = latch(), finish = latch();
  faults.finalWitness = true;
  faults.loseRestore = () => {
    restoring.open();
    return finish.wait;
  };
  const sending = controller.send();
  await restoring.wait;
  faults.finalWitness = false;
  const later = '2026-12-01T10:01:00Z';
  setObservedAt(later);
  await controller.read();
  finish.open();
  await sending;
  assert.equal(view().state, 'preview');
  assert.equal(view().observation.observedAt, new Date(later).toISOString());
  assert.equal(view().delivery.check, true);
  assert.equal(calls.length, 2);
  await controller.check();
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
    ['SUBMIT', operationId], ['STATUS', operationId], ['STATUS', operationId],
  ]);
  assert.equal(view().delivery.send, true);
  controller.dispose();
});

test('a same-document title change during durable promotion blocks native submit', async () => {
  const surface = await popupSurface(firstReceipt);
  const { controller, calls, view, faults } = surface;
  const promoting = latch(), finish = latch();
  faults.pausePromotion = () => {
    promoting.open();
    return finish.wait;
  };
  await controller.read();
  const sending = controller.send();
  await promoting.wait;
  faults.currentTitle = 'Changed while the promotion was pending';
  finish.open();
  await sending;
  assert.equal(view().state, 'stale');
  assert.equal(view().observation, null);
  assert.deepEqual(calls, []);
  controller.dispose();
});

test('a late local refusal rebinds the previous receipt after a check of the timed-out send', async () => {
  const next = id(60);
  const surface = await popupSurface(firstReceipt, [operationId, next], 150);
  const { controller, calls, view, faults } = surface;
  await startReplacement(surface);
  const preparing = latch(), finish = latch();
  faults.rejectPrepare = true;
  faults.pausePrepare = () => {
    preparing.open();
    return finish.wait;
  };
  const sending = controller.send();
  await preparing.wait;
  await sending;
  assert.match(view().delivery.message, /Couldn’t confirm/);
  const checking = controller.check();
  finish.open();
  await checking;
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(view().delivery.sendDisabled, true);
  assert.match(view().delivery.message, /Check the previous send/);
  assert.equal(view().observation.observedAt, new Date(observedCheck).toISOString());
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
    ['SUBMIT', operationId], ['STATUS', operationId],
  ]);
  await controller.check();
  assert.equal(calls[2].operationId, operationId);
  assert.equal(view().delivery.send, true);
  controller.dispose();
});

test('an earlier native confirmation survives failed browser receipt cache writes on predecessor rebind', async () => {
  const surface = await popupSurface(firstReceipt, [operationId, id(60)]);
  const { controller, calls, view, faults } = surface;
  faults.rejectReceipt = true;
  await startReplacement(surface);
  faults.rejectPrepare = true;
  await controller.send();
  assert.equal(view().delivery.check, true);
  assert.equal(view().delivery.sendDisabled, true);
  assert.match(view().delivery.message, /An earlier send reached Kareero/);
  assert.match(view().delivery.message, /Check the previous send/);
  assert.equal(calls.length, 2);
  await controller.check();
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
    ['SUBMIT', operationId], ['STATUS', operationId], ['STATUS', operationId],
  ]);
  assert.equal(view().delivery.send, true);
  controller.dispose();
});

test('a local predecessor readback can settle while a newer preview remains visible', async () => {
  const surface = await popupSurface(firstReceipt, [operationId, id(60)]);
  const { controller, calls, view, faults, setObservedAt } = surface;
  await startReplacement(surface);
  faults.rejectPrepare = true;
  faults.failNextReadback = true;
  await controller.send();
  assert.match(view().delivery.message, /Couldn’t confirm/);
  const started = latch(), finish = latch();
  faults.pauseReadback = () => {
    started.open();
    return finish.wait;
  };
  const checking = controller.check();
  await started.wait;
  const later = '2026-12-01T10:01:00Z';
  setObservedAt(later);
  await controller.read();
  finish.open();
  await checking;
  assert.equal(view().state, 'preview');
  assert.equal(view().observation.observedAt, new Date(later).toISOString());
  assert.equal(view().delivery.sendDisabled, true);
  assert.match(view().delivery.message, /Check the previous send/);
  assert.equal(calls.length, 2);
  await controller.check();
  assert.equal(calls[2].operationId, operationId);
  assert.equal(view().delivery.send, true);
  controller.dispose();
});

test('a late stale-restoration reply still restores the original check after a newer read', async () => {
  const surface = await popupSurface(firstReceipt, [operationId, id(60)], 150);
  const { controller, calls, view, faults, setObservedAt } = surface;
  await startReplacement(surface);
  const restoring = latch(), finish = latch();
  faults.finalWitness = true;
  faults.loseRestore = () => {
    restoring.open();
    return finish.wait;
  };
  const sending = controller.send();
  await restoring.wait;
  await sending;
  faults.finalWitness = false;
  const later = '2026-12-01T10:01:00Z';
  setObservedAt(later);
  await controller.read();
  const checking = controller.check();
  finish.open();
  await checking;
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(view().state, 'preview');
  assert.equal(view().observation.observedAt, new Date(later).toISOString());
  assert.equal(view().delivery.send, false);
  assert.equal(view().delivery.retry, false);
  assert.equal(calls.length, 2);
  await controller.check();
  assert.equal(calls[2].operationId, operationId);
  assert.equal(view().delivery.send, true);
  controller.dispose();
});

test('a same-live receipt remains confirmed through an unavailable status after its cache write fails', async () => {
  const surface = await popupSurface((sent, calls) => sent.kind === 'STATUS'
    ? answer(sent, 'UNAVAILABLE', { currentSlot: freshEmpty() }) : firstReceipt(sent, calls));
  const { controller, calls, view, faults } = surface;
  faults.rejectReceipt = true;
  await controller.read();
  await controller.send();
  assert.match(view().delivery.message, /This send reached Kareero/);
  await controller.check();
  assert.match(view().delivery.message, /This send reached Kareero/);
  assert.match(view().delivery.message, /No listing was waiting at the last check/);
  assert.deepEqual(calls.map(call => call.kind), ['SUBMIT', 'STATUS']);
  assert.equal(view().delivery.retry, false);
  assert.equal(view().delivery.send, false);
  controller.dispose();
});

test('a newer uncertain send carries the exact observed prior receipt through worker and popup restart', async () => {
  const next = id(60);
  const surface = await popupSurface((sent, calls) => sent.operationId === next
    ? sent.kind === 'STATUS' ? answer(sent, 'UNAVAILABLE', { currentSlot: freshEmpty() }) : undefined
    : firstReceipt(sent, calls), [operationId, next]);
  const { controller, calls, view, faults, restartWorker, reopenPopup } = surface;
  faults.rejectReceipt = true;
  await startReplacement(surface);
  await controller.send();
  assert.match(view().delivery.message, /An earlier send reached Kareero.*Couldn’t confirm this send/);
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [
    ['SUBMIT', operationId], ['STATUS', operationId], ['SUBMIT', next],
  ]);
  restartWorker();
  const reopened = await reopenPopup();
  assert.match(view().delivery.message, /An earlier send reached Kareero.*Couldn’t confirm this send/);
  assert.doesNotMatch(view().delivery.message, /This send reached Kareero/);
  assert.equal(calls.length, 3);
  assert.equal(view().delivery.retry, false);
  await reopened.check();
  assert.equal(calls[3].operationId, next);
  assert.equal(calls[3].kind, 'STATUS');
  assert.match(view().delivery.message, /An earlier send reached Kareero.*Couldn’t confirm this send/);
  reopened.dispose();
});

test('after storage promotion the final browser observation rejoins the reviewed fields', async () => {
  for (const change of [false, true]) {
    const trace = [];
    let promoted = false, windowChecks = 0;
    const surface = await popupSurface((sent, calls) => {
      trace.push('submit');
      return firstReceipt(sent, calls);
    });
    const { controller, calls, faults } = surface;
    faults.pausePromotion = () => { promoted = true; };
    faults.onTabQuery = () => {
      if (!promoted) return;
      trace.push('window');
      if (++windowChecks === 2 && change) faults.currentTitle = 'Changed during the last window check';
    };
    faults.onWindowQuery = () => { if (promoted) trace.push('focus'); };
    faults.onFieldsRead = () => { if (promoted) trace.push('fields'); };
    await controller.read();
    await controller.send();
    assert.deepEqual(trace, change
      ? ['window', 'focus', 'fields', 'window', 'focus', 'fields']
      : ['window', 'focus', 'fields', 'window', 'focus', 'fields', 'submit']);
    assert.equal(calls.length, change ? 0 : 1);
    controller.dispose();
  }
});

test('a stale post-promotion attempt stays cold-unknown until live local withholding is durably resolved', async () => {
  for (const restart of [false, true]) {
    const surface = await popupSurface(sent => answer(sent, 'UNAVAILABLE', { currentSlot: freshEmpty() }));
    const { controller, calls, view, faults, restartWorker, reopenPopup, setObservedAt } = surface;
    faults.pausePromotion = () => { faults.currentTitle = 'Changed after promotion'; };
    faults.restore = true;
    faults.rejectWithheld = true;
    await controller.read();
    await controller.send();
    assert.match(view().delivery.message, /Couldn’t confirm/);
    assert.deepEqual(calls, []);

    const active = restart ? (restartWorker(), await reopenPopup()) : controller;
    setObservedAt(observedCheck);
    await active.read();
    faults.rejectWithheld = false;
    await active.check();
    assert.equal(view().observation.observedAt, new Date(observedCheck).toISOString());
    assert.equal(view().delivery.retry, false);
    assert.equal(view().delivery.send, !restart);
    if (restart) {
      assert.match(view().delivery.message, /Couldn’t confirm/);
      assert.deepEqual(calls.map(call => [call.kind, call.operationId]), [['STATUS', operationId]]);
    } else {
      assert.match(view().delivery.message, /didn’t reach Kareero|wasn’t sent|did not reach Kareero/i);
      assert.deepEqual(calls, []);
      restartWorker();
      const reopened = await reopenPopup();
      assert.match(view().delivery.message, /didn’t reach Kareero|wasn’t sent|did not reach Kareero/i);
      assert.deepEqual(calls, []);
      reopened.dispose();
    }
    active.dispose();
  }
});

test('the final listing sample withholds a submit after foreground loss even when fields match', async () => {
  for (const changed of ['tab', 'window', 'visibility', 'popup-blur', 'disconnect', 'navigation', 'other-window-tab']) {
    const surface = await popupSurface(firstReceipt);
    const { controller, calls, faults, onActivated, onFocusChanged } = surface;
    const reading = latch(), finish = latch();
    let promoted = false;
    faults.pausePromotion = () => { promoted = true; };
    faults.awaitDeliveryFields = target => {
      if (!promoted || !target.frameIds) return;
      reading.open();
      return finish.wait;
    };
    await controller.read();
    const sending = controller.send();
    await reading.wait;
    // The popup controller, port approval, and current source read all listen.
    assert.equal(onActivated.size, 3);
    assert.equal(onFocusChanged.size, 3);
    if (changed === 'tab') onActivated.emit({ tabId: 8, windowId: 3 });
    if (changed === 'window') onFocusChanged.emit(-1);
    if (changed === 'visibility') faults.documentVisible = false;
    if (changed === 'popup-blur') surface.popupWindow.dispatchEvent(new Event('blur'));
    if (changed === 'disconnect') faults.disconnect();
    if (changed === 'navigation') surface.tabs.onUpdated.emit(7, {status: 'loading'});
    if (changed === 'other-window-tab') onActivated.emit({ tabId: 8, windowId: 4 });
    finish.open();
    await sending;
    assert.equal(calls.length, changed === 'other-window-tab' ? 1 : 0);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(onActivated.size, 1);
    assert.equal(onFocusChanged.size, 1);
    controller.dispose();
    assert.equal(onActivated.size, 0);
    assert.equal(onFocusChanged.size, 0);
  }
});

test('abort removes the foreground monitors before a pending browser read can settle', async () => {
  const onActivated = browserEvent(), onFocusChanged = browserEvent();
  const querying = latch(), finish = latch();
  let extraReads = 0;
  const api = {
    tabs: { onActivated, async query() {
      querying.open();
      await finish.wait;
      return [{ id: 7, windowId: 3, active: true, url: FIXTURE_URL }];
    } },
    windows: { onFocusChanged, get: async id => ({ id, focused: true }) },
    scripting: { async executeScript() { extraReads++; } },
  };
  const signal = new AbortController();
  const result = captureIsCurrent(api, { ...canonicalListing(observation), binding: capture.binding }, signal.signal);
  await querying.wait;
  assert.equal(onActivated.size, 1);
  assert.equal(onFocusChanged.size, 1);
  signal.abort();
  assert.equal(onActivated.size, 0);
  assert.equal(onFocusChanged.size, 0);
  finish.open();
  assert.equal(await result, false);
  assert.equal(extraReads, 0);
});

test('a positive bound-window focus sample blocks blur during promotion even if the original tab and document remain visible', async () => {
  for (const blurred of [false, true]) {
    const { controller, calls, faults, onFocusChanged } = await popupSurface(firstReceipt);
    const trace = [];
    let promoted = false;
    faults.documentVisible = true;
    faults.pausePromotion = () => {
      promoted = true;
      assert.equal(onFocusChanged.size, 2);
      if (blurred) {
        faults.windowFocused = false;
        onFocusChanged.emit(-1);
      }
    };
    faults.onWindowQuery = id => { if (promoted) trace.push(id); };
    await controller.read();
    await controller.send();
    assert.deepEqual(trace, blurred ? [] : [3, 3]);
    assert.equal(calls.length, blurred ? 0 : 1);
    controller.dispose();
  }
});

test('only a confirmed empty replacement or a fresh refusal allows a new reviewed send', async t => {
  for (const committed of [false, true]) await t.test(committed ? 'receipt and empty' : 'uncommitted grant', async subtest => {
    const second = id(60), third = id(61), grant = id(80);
    const surface = await popupSurface((sent, calls) => {
      if (sent.operationId === operationId) return firstReceipt(sent, calls);
      if (sent.operationId === third) return answer(sent, 'COMMITTED', {
        commitReceiptId: id(92), committedExchangeId: sent.exchangeId,
      });
      if (sent.kind === 'SUBMIT') return undefined;
      return committed ? answer(sent, 'RECORDED_FOR_THIS_SEND', {
        commitReceiptId: id(91), committedExchangeId: calls[2].exchangeId, currentSlot: freshEmpty(),
      }) : answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', {currentSlot: freshEmpty(), retryExchangeId: grant});
    }, [operationId, second, third]);
    subtest.after(() => surface.controller.dispose());
    const {controller, calls, setObservedAt, view} = surface;
    await startReplacement(surface);
    await controller.send();
    setObservedAt('2026-12-01T10:00:45Z');
    await controller.read();
    assert.equal(view().observation.title, observation.title);
    assert.equal(view().delivery.send, false);
    assert.match(view().delivery.message, /An earlier send reached Kareero/);
    await controller.check();
    assert.equal(calls[3].operationId, second);
    assert.equal(calls[3].payloadSha256, calls[2].payloadSha256);
    assert.equal(view().delivery.retry, false);
    assert.equal(view().delivery.send, true);
    await controller.retry();
    await controller.send();
    assert.deepEqual(calls.map(x => [x.operationId, x.kind]), [
      [operationId, 'SUBMIT'], [operationId, 'STATUS'], [second, 'SUBMIT'], [second, 'STATUS'], [third, 'SUBMIT'],
    ]);
    assert.notEqual(calls[4].payloadSha256, calls[2].payloadSha256);
  });
});

const hours = count => count * 60 * 60 * 1000;
const otherPage = { observation: { ...observation, title: 'Synthetic Field Coordinator', observedAt: observedCheck },
  binding: { tabId: 7, windowId: 3, documentId: 'another-listing' } };
const notRecorded = (sent, grant) => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: grant });

test('a verified not-recorded answer lets one newly reviewed listing replace an attempt of any age', async t => {
  for (const [name, age, restart] of [['recent', 0, false], ['30 hours old', hours(30), false],
    ['after a background restart', 0, true]]) await t.test(name, async () => {
    const h = harness();
    h.clock(checkMs - age);
    h.host(() => null);
    assert.equal((await h.broker(message('send', capture))).outcome, 'UNCONFIRMED');
    h.clock(checkMs);
    const broker = restart ? h.create() : h.broker;
    const grant = id(80);
    h.host(sent => notRecorded(sent, grant));
    const checked = await broker(message('check'));
    assert.equal(checked.outcome, 'VERIFIED_EMPTY_NOT_COMMITTED');
    assert.equal(checked.canSend, true);
    assert.equal(checked.canRetry, age === 0);
    assert.deepEqual(Object.keys(h.share()).sort(), ['approvedAt', 'attemptExchangeId', 'initialRefused', 'operationId', 'payloadSha256', 'prepared', 'priorReceipt', 'receipt', 'version']);
    h.host(() => null);
    const next = await broker(message('send', otherPage, null, id(60)));
    assert.equal(next.outcome, 'UNCONFIRMED');
    assert.equal(next.operationToken, id(60));
    assert.equal(next.canSend, false);
    assert.equal(next.canRetry, false);
    assert.equal((await broker(message('retry', capture, grant))).canRetry, false);
    assert.equal((await broker(message('send', capture, null, id(61)))).canSend, false);
    assert.deepEqual(h.outbound.map(sent => [sent.kind, sent.operationId]),
      [['SUBMIT', operationId], ['STATUS', operationId], ['SUBMIT', id(60)]]);
    assert.notEqual(h.outbound[2].exchangeId, grant);
  });
});

test('permission to replace is forgotten with the background script until another Check', async () => {
  const h = harness();
  h.host(() => null);
  await h.broker(message('send', capture));
  h.host(sent => notRecorded(sent, id(80)));
  assert.equal((await h.broker(message('check'))).canSend, true);
  const restarted = h.create();
  assert.equal((await restarted(message('load'))).canSend, false);
  assert.equal((await restarted(message('send', otherPage, null, id(60)))).outcome, 'PREVIOUS_CHECK_REQUIRED');
  assert.equal((await restarted(message('check'))).canSend, true);
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS', 'STATUS']);
});

test('a send held back because the page changed leaves a Check as the next step', async t => {
  const surface = await popupSurface(sent => sent.kind === 'STATUS'
    ? answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: freshEmpty(), retryExchangeId: id(80) })
    : undefined, [operationId, id(60), id(61)]);
  const { calls, controller, view, faults, setObservedAt } = surface;
  t.after(() => controller.dispose());
  await controller.read();
  await controller.send();
  await controller.check();
  setObservedAt(observedCheck);
  await controller.read();
  faults.finalWitness = true;
  await controller.send();
  faults.finalWitness = false;
  await controller.read();
  assert.equal(view().delivery.send, false);
  assert.equal(view().delivery.check, true);
  assert.equal(view().delivery.message, 'Check the previous send before sending this listing.');
  await controller.check();
  assert.equal(view().delivery.send, true);
  assert.deepEqual(calls.map(call => call.kind), ['SUBMIT', 'STATUS', 'STATUS']);
});

test('a second popup on another page sends its own listing after checking the lost one', async t => {
  const next = id(60);
  const surface = await popupSurface(sent => {
    if (sent.kind === 'STATUS') return answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', {
      currentSlot: freshEmpty(), retryExchangeId: id(80),
    });
    return sent.operationId === next
      ? answer(sent, 'COMMITTED', { commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }) : undefined;
  }, [operationId, next]);
  const { calls, controller, view, faults, reopenPopup, setObservedAt } = surface;
  await controller.read();
  await controller.send();
  controller.dispose();
  const second = await reopenPopup();
  t.after(() => second.dispose());
  faults.currentTitle = 'Synthetic Field Coordinator';
  setObservedAt(observedCheck);
  await second.read();
  assert.equal(view().delivery.send, false);
  await second.check();
  assert.equal(view().delivery.send, true);
  assert.equal(view().delivery.retry, false);
  await second.send();
  assert.deepEqual(calls.map(call => [call.kind, call.operationId]),
    [['SUBMIT', operationId], ['STATUS', operationId], ['SUBMIT', next]]);
  assert.equal(calls[2].payload.title, 'Synthetic Field Coordinator');
  assert.match(view().delivery.message, /reached Kareero/);
});

test('a Check that sees a waiting listing permits nothing', async t => {
  const other = { state: 'OTHER', checkedAt: observedCheck };
  for (const [name, reply] of [['another listing', sent => answer(sent, 'OCCUPIED_DIFFERENT', { currentSlot: other })],
    ['a receipt with an occupied inbox', sent => answer(sent, 'RECORDED_FOR_THIS_SEND', { ...commit, currentSlot: other })]]) {
    await t.test(name, async () => {
      const h = harness();
      h.host(() => null);
      await h.broker(message('send', capture));
      h.host(reply);
      assert.equal((await h.broker(message('check'))).canSend, false);
      assert.equal((await h.broker(message('send', otherPage, null, id(60)))).canSend, false);
      assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS']);
    });
  }
});

test('a held receipt stays true when Kareero no longer has the listing, and the attempt can be replaced', async () => {
  const h = harness();
  h.host(sent => answer(sent, 'COMMITTED', commit));
  await h.broker(message('send', capture));
  const stored = structuredClone(h.share());
  h.host(sent => notRecorded(sent, id(80)));
  const checked = await h.broker(message('check'));
  assert.equal(checked.outcome, 'RECORDED_FOR_THIS_SEND');
  assert.equal(checked.received, true);
  assert.deepEqual(checked.currentSlot, empty);
  assert.equal(checked.canSend, true);
  assert.equal(checked.canRetry, false);
  assert.equal(checked.retryToken, null);
  assert.deepEqual(h.share(), stored);
  assert.equal((await h.broker(message('retry', capture, id(80)))).canRetry, false);
  h.host(sent => answer(sent, 'COMMITTED', { commitReceiptId: id(91), committedExchangeId: sent.exchangeId }));
  assert.equal((await h.broker(message('send', otherPage, null, id(60)))).received, true);
  assert.deepEqual(h.share().priorReceipt, { operationId, payloadSha256: digest, ...commit });
  assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS', 'SUBMIT']);
});

test('an answer with a different receipt permits nothing', async t => {
  for (const [name, edit] of [['another receipt', { commitReceiptId: id(91) }],
    ['another exchange', { committedExchangeId: id(92) }]]) await t.test(name, async () => {
    const h = harness();
    h.host(sent => answer(sent, 'COMMITTED', commit));
    await h.broker(message('send', capture));
    h.host(sent => answer(sent, 'RECORDED_FOR_THIS_SEND', { ...commit, ...edit, currentSlot: empty }));
    const checked = await h.broker(message('check'));
    assert.equal(checked.received, true);
    assert.equal(checked.canSend, false);
    assert.equal((await h.broker(message('send', otherPage, null, id(60)))).canSend, false);
    assert.deepEqual(h.outbound.map(sent => sent.kind), ['SUBMIT', 'STATUS']);
  });
});

test('Retry after contention separates grant use, occupied result and later receipt readback', async t => {
  for (const lost of [false, true]) await t.test(lost ? 'commit with lost reply' : 'occupied again', async subtest => {
    const grant = id(80);
    const surface = await popupSurface((sent, calls) => {
      if (calls.length === 1) return answer(sent, 'OCCUPIED_DIFFERENT');
      if (calls.length === 2) return answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', {currentSlot: freshEmpty(), retryExchangeId: grant});
      if (calls.length === 3 && lost) return undefined;
      if (calls.length === 4 && lost) return answer(sent, 'RECORDED_FOR_THIS_SEND', {
        commitReceiptId: receiptId, committedExchangeId: grant, currentSlot: {...freshEmpty(), state: 'MATCHING_CURRENT'},
      });
      return answer(sent, 'OCCUPIED_DIFFERENT', sent.kind === 'STATUS' ? {currentSlot: {...freshEmpty(), state: 'OTHER'}} : {});
    });
    subtest.after(() => surface.controller.dispose());
    const {controller, calls, view} = surface;
    await controller.read();
    await controller.send();
    await controller.check();
    await controller.retry();
    assert.deepEqual(calls[2], {...calls[0], exchangeId: grant});
    assert.equal(view().delivery.retry, false);
    assert.doesNotMatch(view().delivery.message, /reached Kareero/);
    await controller.retry();
    await controller.check();
    assert.equal(calls.length, 4);
    assert.equal(calls[3].kind, 'STATUS');
    assert.equal(calls[3].operationId, operationId);
    assert.equal(/reached Kareero/.test(view().delivery.message), lost);
  });
});

const leverCapture = {
  ...capture, observation: {
    schemaVersion: 2, title: 'Technicienne de laboratoire – Genève', employer: null, excerpt: null,
    observedAt: '2026-04-20T08:30:45.123Z',
    source: { origin: 'https://jobs.lever.co', kind: 'lever-posting', listingId: '46c6285e-c15b-4bdb-b7eb-9cf1f990bd9d',
      originalUrl: 'https://jobs.lever.co/linden-lab/46c6285e-c15b-4bdb-b7eb-9cf1f990bd9d' },
  },
};
const supportFor = sent => ({ version: 1, kind: 'LISTING_SUPPORT_RESULT', exchangeId: sent.exchangeId,
  schemaVersion: 2, sourceKind: 'lever-posting' });

function pairedFirefoxLever({ pauseAt = null, retry = false } = {}) {
  const addon = 'listing-inbox@kareero.org', popup = 'moz-extension://' + id(87) + '/popup.html';
  const previous = {
    version: 1, operationId, attemptExchangeId: attempt, approvedAt: Date.now(), initialRefused: false,
    payloadSha256: retry ? 'a3c5a45b90dd31379afe92b2d99553819cb9e5965fcef23638c7f30b6d6708a0' : digest,
    receipt: retry ? null : commit, priorReceipt: null, prepared: false,
  };
  let stored = structuredClone(previous), allowed = true, focused = true, activeId = capture.binding.tabId;
  const paused = latch(), resume = latch(), sent = [], writes = [];
  let listener, didPause = false;
  async function pause(boundary) {
    if (didPause || pauseAt !== boundary) return;
    didPause = true;
    paused.open();
    await resume.wait;
  }
  const tabs = { onActivated: browserEvent(), onUpdated: browserEvent(), onRemoved: browserEvent(),
    query: async () => [{ id: activeId, windowId: 3, active: true, url: leverCapture.observation.source.originalUrl }] };
  const windows = { onFocusChanged: browserEvent(), get: async id => ({ id, focused }) };
  const permissions = { onRemoved: browserEvent(), onAdded: browserEvent(),
    getAll: async () => allowed ? { permissions: ['nativeMessaging'], data_collection: ['browsingActivity', 'websiteContent'] } : {} };
  const runtime = {
    id: addon, getURL: () => popup, onMessage: { addListener: fn => { listener = fn; } },
    sendMessage: request => listener(request, { id: addon, url: popup }),
    async sendNativeMessage(host, request) {
      assert.equal(host, HOST_NAME);
      sent.push(request);
      if (request.kind === 'STATUS') return retry
        ? answer(request, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: freshEmpty(), retryExchangeId: id(62) })
        : answer(request, 'RECORDED_FOR_THIS_SEND', { ...commit, currentSlot: freshEmpty() });
      if (request.kind === 'LISTING_SUPPORT') {
        await pause('support');
        return supportFor(request);
      }
      return answer(request, 'COMMITTED', { commitReceiptId: id(91), committedExchangeId: request.exchangeId });
    },
  };
  const api = {
    runtime, tabs, windows, permissions,
    storage: { local: {
      get: async () => stored ? { listingDelivery: structuredClone(stored) } : {},
      set: async value => {
        stored = structuredClone(value.listingDelivery);
        writes.push(structuredClone(stored));
        if (stored.operationId !== previous.operationId || retry) await pause(stored.prepared ? 'prepare' : 'promote');
      },
      remove: async () => { stored = null; writes.push(null); },
    } },
    scripting: { executeScript: async () => [{ frameId: 0, documentId: capture.binding.documentId,
      result: { kind: 'preview', observation: leverCapture.observation } }] },
  };
  installDelivery(api, hasFirefoxTransfer);
  const client = createDeliveryClient(api, true);
  return {
    client, sent, writes, previous, stored: () => stored, paused, resume,
    listeners: () => [tabs.onActivated, tabs.onUpdated, tabs.onRemoved, windows.onFocusChanged, permissions.onRemoved]
      .reduce((sum, event) => sum + event.size, 0),
    async start() {
      const checked = await client.check(operationId);
      assert.equal(retry ? checked.canRetry : checked.canSend, true);
      return { result: retry ? client.retry(leverCapture, checked.retryToken) : client.send(leverCapture, id(10)) };
    },
    switchTabAndReturn() {
      activeId = 8;
      tabs.onActivated.emit({ tabId: activeId, windowId: 3 });
      activeId = capture.binding.tabId;
      tabs.onActivated.emit({ tabId: activeId, windowId: 3 });
    },
    removeAndRestorePermission() {
      allowed = false;
      permissions.onRemoved.emit({ permissions: ['nativeMessaging'] });
      allowed = true;
      permissions.onAdded.emit({ permissions: ['nativeMessaging'] });
    },
    loseAndRestoreWindowFocus() {
      focused = false;
      windows.onFocusChanged.emit(-1);
      focused = true;
      windows.onFocusChanged.emit(3);
    },
    reloadSameAddress() {
      tabs.onUpdated.emit(activeId, { status: 'loading' });
      tabs.onUpdated.emit(activeId, { status: 'complete' });
    },
  };
}

for (const [label, change] of [
  ['tab switches away and back', h => h.switchTabAndReturn()],
  ['permission is removed and restored', h => h.removeAndRestorePermission()],
  ['window focus leaves and returns', h => h.loseAndRestoreWindowFocus()],
  ['the same address reloads', h => h.reloadSameAddress()],
]) test(`Firefox withholds the public posting when ${label} during support`, async () => {
  const h = pairedFirefoxLever({ pauseAt: 'support' });
  const { result } = await h.start();
  await h.paused.wait;
  change(h);
  h.resume.open();
  assert.equal((await result).outcome, 'STALE_PREVIEW');
  assert.deepEqual(h.sent.map(request => request.kind), ['STATUS', 'LISTING_SUPPORT']);
  assert.deepEqual(h.writes, []);
  assert.deepEqual(h.stored(), h.previous);
  assert.equal(h.listeners(), 0);
});

for (const boundary of ['prepare', 'promote']) test(`Firefox restores the previous receipt when approval changes during ${boundary} write`, async () => {
  const h = pairedFirefoxLever({ pauseAt: boundary });
  const { result } = await h.start();
  await h.paused.wait;
  h.removeAndRestorePermission();
  h.switchTabAndReturn();
  h.resume.open();
  assert.equal((await result).outcome, 'STALE_PREVIEW');
  assert.deepEqual(h.sent.map(request => request.kind), ['STATUS', 'LISTING_SUPPORT']);
  assert.deepEqual(h.stored(), h.previous);
  assert.equal(h.listeners(), 0);
});

test('Firefox preserves the original granted Lever retry when permission is restored during support', async () => {
  const h = pairedFirefoxLever({ pauseAt: 'support', retry: true });
  const { result } = await h.start();
  await h.paused.wait;
  h.removeAndRestorePermission();
  h.resume.open();
  assert.equal((await result).outcome, 'STALE_PREVIEW');
  assert.deepEqual(h.sent.map(request => request.kind), ['STATUS', 'LISTING_SUPPORT']);
  assert.deepEqual(h.writes, []);
  assert.deepEqual(h.stored(), h.previous);
  assert.equal(h.listeners(), 0);
});

test('Firefox completes a still-current public posting and releases its attempt listeners', async () => {
  const h = pairedFirefoxLever();
  const { result } = await h.start();
  assert.equal((await result).outcome, 'COMMITTED');
  assert.deepEqual(h.sent.map(request => request.kind), ['STATUS', 'LISTING_SUPPORT', 'SUBMIT']);
  assert.deepEqual(h.stored().receipt, { commitReceiptId: id(91), committedExchangeId: h.sent.at(-1).exchangeId });
  assert.equal(h.listeners(), 0);
});

test('asks the paired receiver without content, then recovers one lost Lever receipt on Check', async () => {
  const h = harness();
  h.host(sent => sent.kind === 'LISTING_SUPPORT' ? supportFor(sent) : null);
  await h.broker(message('load'));
  assert.equal(h.outbound.length, 0);
  const lost = await h.broker(message('send', leverCapture));
  assert.equal(lost.outcome, 'UNCONFIRMED');
  assert.deepEqual(h.outbound.map(item => item.kind), ['LISTING_SUPPORT', 'SUBMIT']);
  const [probe, submit] = h.outbound;
  assert.deepEqual(probe, { kind: 'LISTING_SUPPORT', version: 1, exchangeId: probe.exchangeId });
  assert.equal(new Set([probe.exchangeId, submit.exchangeId, submit.operationId]).size, 3);
  assert.equal(submit.payloadSha256, 'a3c5a45b90dd31379afe92b2d99553819cb9e5965fcef23638c7f30b6d6708a0');
  assert.deepEqual(submit.payload, leverCapture.observation);
  assert.doesNotMatch(JSON.stringify(h.dataWrites), /Technicienne|jobs\.lever|linden-lab/);
  const reopened = h.create();
  h.host(sent => answer(sent, 'RECORDED_FOR_THIS_SEND', { commitReceiptId: receiptId,
    committedExchangeId: submit.exchangeId, currentSlot: { state: 'MATCHING_CURRENT', checkedAt: observedCheck } }));
  assert.equal((await reopened(message('check'))).received, true);
  assert.deepEqual(h.outbound.map(item => item.kind), ['LISTING_SUPPORT', 'SUBMIT', 'STATUS']);
  assert.equal(h.outbound[2].operationId, submit.operationId);
  assert.equal(h.outbound[2].payloadSha256, submit.payloadSha256);
});

test('missing or contradictory support never replaces a previous receipt or sends a public job', async () => {
  for (const respond of [() => null, () => { throw new Error('Older host'); },
    () => new Promise(() => {}), sent => ({ ...supportFor(sent), exchangeId: id(87) }),
    sent => ({ ...supportFor(sent), schemaVersion: 1 }), sent => ({ ...supportFor(sent), version: 2 }),
    sent => ({ ...supportFor(sent), kind: 'STATUS_RESULT' }), sent => ({ ...supportFor(sent), sourceKind: 'other' }),
    sent => ({ ...supportFor(sent), received: true })]) {
    const h = harness();
    h.host(sent => answer(sent, 'COMMITTED', commit));
    assert.equal((await h.broker(message('send', capture))).received, true);
    h.host(sent => answer(sent, 'RECORDED_FOR_THIS_SEND', { ...commit, currentSlot: empty }));
    assert.equal((await h.broker(message('check'))).canSend, true);
    const previous = structuredClone(h.share()), writes = h.dataWrites.length;
    h.host(respond);
    const withheld = await h.broker(message('send', leverCapture, null, id(10)));
    assert.equal(withheld.outcome, 'SUPPORT_UNAVAILABLE');
    assert.equal(withheld.operationToken, previous.operationId);
    assert.equal(withheld.received, true);
    assert.equal(withheld.canCheck, true);
    assert.equal(h.dataWrites.length, writes);
    assert.deepEqual(h.share(), previous);
    assert.deepEqual(h.outbound.map(item => item.kind), ['SUBMIT', 'STATUS', 'LISTING_SUPPORT']);
  }
});

test('checks the exact page on each side of the capability wait without reserving the send', async () => {
  const h = harness();
  h.current(false);
  assert.equal((await h.broker(message('send', leverCapture))).outcome, 'STALE_PREVIEW');
  assert.equal(h.outbound.length, 0);
  h.current(true);
  h.host(sent => { h.current(false); return supportFor(sent); });
  assert.equal((await h.broker(message('send', leverCapture))).outcome, 'STALE_PREVIEW');
  assert.deepEqual(h.outbound.map(item => item.kind), ['LISTING_SUPPORT']);
  assert.deepEqual(h.dataWrites, []);
});

test('a later deliberate Lever retry rechecks support and preserves the exact granted operation', async () => {
  const h = harness();
  h.host(sent => sent.kind === 'LISTING_SUPPORT' ? supportFor(sent) : null);
  await h.broker(message('send', leverCapture));
  h.host(sent => answer(sent, 'VERIFIED_EMPTY_NOT_COMMITTED', { currentSlot: empty, retryExchangeId: id(62) }));
  const status = await h.broker(message('check'));
  assert.equal(status.canRetry, true);
  const saved = structuredClone(h.share());
  h.host(() => null);
  assert.equal((await h.broker(message('retry', leverCapture, status.retryToken))).outcome, 'SUPPORT_UNAVAILABLE');
  assert.deepEqual(h.share(), saved);
  h.host(sent => sent.kind === 'LISTING_SUPPORT' ? supportFor(sent) : answer(sent, 'COMMITTED', {
    commitReceiptId: receiptId, committedExchangeId: sent.exchangeId }));
  const confirmed = await h.broker(message('retry', leverCapture, status.retryToken));
  assert.equal(confirmed.received, true);
  assert.deepEqual(h.outbound.map(item => item.kind), ['LISTING_SUPPORT', 'SUBMIT', 'STATUS', 'LISTING_SUPPORT', 'LISTING_SUPPORT', 'SUBMIT']);
  assert.equal(h.outbound.at(-1).operationId, operationId);
  assert.equal(h.outbound.at(-1).exchangeId, status.retryToken);
});

test('rechecks the actual Lever address and visible content in the reviewed document and top frame', async () => {
  const { binding, observation: job } = leverCapture;
  const approved = { ...canonicalListing(job), binding };
  const page = { id: 7, windowId: 3, active: true, url: job.source.originalUrl };
  const reads = [];
  let top = job;
  const api = {
    tabs: { query: async () => [page], onActivated: browserEvent() },
    windows: { onFocusChanged: browserEvent(), get: async id => ({ id, focused: true }) },
    scripting: { executeScript: async ({ target, args }) => {
      reads.push(args);
      return [{ frameId: 0, documentId: binding.documentId,
        result: { kind: 'preview', observation: target.documentIds ? job : top } }];
    } },
  };
  assert.equal(await captureIsCurrent(api, approved), true);
  assert.deepEqual(reads, Array(2).fill([page.url, job.observedAt, true]));
  top = { ...job, title: 'Other position' };
  assert.equal(await captureIsCurrent(api, approved), false);
  page.url += '/apply';
  const before = reads.length;
  assert.equal(await captureIsCurrent(api, approved), false);
  assert.equal(reads.length, before);
});
