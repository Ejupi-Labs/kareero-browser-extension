import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {installDelivery} from '../src/listing-delivery-background.mjs';
import {canonicalListing, HOST_NAME as listingHost, listingDigest} from '../src/listing-delivery-protocol.mjs';
import {HOST_NAME as readerHost} from '../src/browser-session-wire.mjs';
import {FIXTURE_URL} from '../src/listing.mjs';

const manifests = ['chromium', 'browser-session'].map(name =>
  JSON.parse(readFileSync(new URL('../src/manifest.' + name + '.json', import.meta.url), 'utf8')));
const origin = 'https://workshop.example';
const readId = '11111111-1111-4111-8111-111111111111';
const nextReadId = '66666666-6666-4666-8666-666666666666';
const operationId = '22222222-2222-4222-8222-222222222222';
const receiptId = '33333333-3333-4333-8333-333333333333';
const goalId = '44444444-4444-4444-8444-444444444444';
const jobId = '55555555-5555-4555-8555-555555555555';
const listingUrl = 'https://jobs.lever.co/synthetic/' + jobId;
const observation = {schemaVersion: 2, title: 'Synthetic laboratory role', employer: null, excerpt: null,
  observedAt: '2026-04-20T08:30:45.123Z',
  source: {kind: 'lever-posting', listingId: jobId, origin: 'https://jobs.lever.co', originalUrl: listingUrl}};
const offer = readId => ({type: 'automatic_reader_offer', version: 2, readId, goalId, grantRevision: 3,
  origin, selectionDigest: 'a'.repeat(64), expiresAt: Math.floor(Date.now() / 1000) + 60});
const hello = {type: 'automatic_reader_hello', version: 2};

function event() {
  const handlers = new Set();
  return {addListener: listener => handlers.add(listener), removeListener: listener => handlers.delete(listener),
    fire: (...args) => [...handlers].map(listener => listener(...args))};
}

function port(name, sender) {
  const onMessage = event(), onDisconnect = event(), sent = [];
  let closed = false;
  return {name, sender, onMessage, onDisconnect, sent, closed: () => closed,
    postMessage(value) { assert.equal(closed, false); sent.push(structuredClone(value)); },
    disconnect() { if (!closed) { closed = true; onDisconnect.fire(); } },
  };
}

async function until(predicate, label) {
  const deadline = performance.now() + 1500;
  while (!predicate() && performance.now() < deadline) await new Promise(resolve => setTimeout(resolve, 2));
  assert.ok(predicate(), label);
}

function send(api, sender, message) {
  return new Promise((resolve, reject) => {
    const results = api.runtime.onMessage.fire(message, sender, resolve);
    if (!results.includes(true)) resolve(undefined);
    for (const result of results) if (result?.then) result.catch(reject);
  });
}

let workerSequence = 0;
async function fixture(t) {
  const hostWindow = {id: 7, type: 'normal', incognito: false, focused: true};
  let activeTab = {id: 11, windowId: hostWindow.id, active: true, incognito: false,
    status: 'complete', url: listingUrl, documentId: 'original-listing'};
  const tabs = {query: async () => [{...activeTab}], onActivated: event(), onRemoved: event(),
    onReplaced: event(), onUpdated: event(), onDetached: event()};
  const windows = {getLastFocused: async () => ({...hostWindow}), get: async () => ({...hostWindow}),
    onRemoved: event(), onFocusChanged: event()};
  const nativeListing = [], nativeReaders = [], storage = new Map(), writes = [], scriptReads = [];
  const permissionReads = [], readerPageCalls = [];
  let siteGrant = false, focusSample;
  function runtime(id, manifest) {
    return {id, getURL: page => 'chrome-extension://' + id + '/' + page, getManifest: () => manifest,
      onConnect: event(), onMessage: event()};
  }
  const listingRuntime = runtime('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', manifests[0]);
  const readerRuntime = runtime('bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', manifests[1]);
  const listingSender = {id: listingRuntime.id, url: listingRuntime.getURL('popup.html')};
  const readerSender = {id: readerRuntime.id, url: readerRuntime.getURL('browser-session.html')};
  const clientFor = postMessage => async ({type, includeUncontrolled}) => {
    assert.equal(type, 'window');
    assert.equal(includeUncontrolled, true);
    return [{id: 'listing-popup', url: listingSender.url, focused: true, visibilityState: 'visible', postMessage},
      {id: 'reader-popup', url: readerSender.url, focused: true, visibilityState: 'visible', postMessage}];
  };
  listingRuntime.sendNativeMessage = (host, request, reply) => {
    assert.equal(host, listingHost);
    nativeListing.push(structuredClone(request));
    if (request.kind === 'LISTING_SUPPORT') {
      reply({version: 1, kind: 'LISTING_SUPPORT_RESULT', exchangeId: request.exchangeId,
        schemaVersion: 2, sourceKind: 'lever-posting'});
    } else if (request.kind === 'SUBMIT') reply(undefined);
    else {
      assert.equal(request.kind, 'STATUS');
      reply({version: 1, kind: 'STATUS_RESULT', exchangeId: request.exchangeId,
        operationId: request.operationId, payloadSha256: request.payloadSha256, outcome: 'RECORDED_FOR_THIS_SEND',
        currentSlot: {state: 'EMPTY', checkedAt: new Date().toISOString()},
        commitReceiptId: receiptId, committedExchangeId: nativeListing[1].exchangeId});
    }
  };
  const listingApi = {runtime: listingRuntime, tabs, windows,
    storage: {local: {
      get: async key => ({[key]: structuredClone(storage.get(key))}),
      set: async value => {
        for (const [key, record] of Object.entries(value)) storage.set(key, structuredClone(record));
        writes.push(structuredClone(value));
      },
      remove: async key => { storage.delete(key); writes.push(null); },
    }},
    scripting: {executeScript: async ({target, args}) => {
      scriptReads.push({target, args});
      assert.equal(target.tabId, activeTab.id);
      assert.equal(args?.[0], listingUrl);
      assert.equal(activeTab.url, listingUrl);
      if (target.documentIds) assert.deepEqual(target.documentIds, [activeTab.documentId]);
      return [{frameId: 0, documentId: activeTab.documentId, result: {kind: 'preview', observation}}];
    }},
  };
  installDelivery(listingApi, null, {matchAll: clientFor(message => focusSample?.(message))});
  readerRuntime.connectNative = name => {
    assert.equal(name, readerHost);
    const native = port(name);
    nativeReaders.push(native);
    return native;
  };
  const readerApi = {runtime: readerRuntime,
    tabs: {...tabs, create: data => readerPageCalls.push(data)}, windows,
    permissions: {contains: async permission => {
      permissionReads.push(permission);
      assert.deepEqual(permission, {origins: [origin + '/*']});
      return siteGrant;
    }},
    scripting: {executeScript: data => readerPageCalls.push(data)},
  };
  const old = new Map(['chrome', 'clients'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  let readerSample;
  try {
    globalThis.chrome = readerApi;
    globalThis.clients = {matchAll: clientFor(message => { readerSample = message; })};
    await import('../src/browser-session.mjs?combined=' + (++workerSequence));
  } finally {
    for (const key of ['chrome', 'clients']) {
      if (old.get(key)) Object.defineProperty(globalThis, key, old.get(key));
      else delete globalThis[key];
    }
  }
  const listing = (message, sender = listingSender) => send(listingApi, sender, message);
  const reader = (message, sender = readerSender) => send(readerApi, sender, message);
  t.after(() => reader({type: 'end'}));

  async function submitListing() {
    const action = port('listing-delivery', listingSender);
    focusSample = message => {
      assert.equal(message.action, 'sample-popup-focus');
      assert.equal(message.windowId, hostWindow.id);
      queueMicrotask(() => action.onMessage.fire({sample: message.sample, focused: true}));
    };
    listingRuntime.onConnect.fire(action);
    action.onMessage.fire({channel: 'listing-delivery', action: 'send', operationToken: operationId,
      capture: {binding: {tabId: activeTab.id, windowId: activeTab.windowId, documentId: activeTab.documentId},
        observation}});
    try {
      await until(() => action.sent.length === 1, 'one original listing outcome');
      return action.sent[0];
    } finally { action.disconnect(); focusSample = null; }
  }

  function startReader() {
    readerSample = null;
    const opening = port('approved_read_open', readerSender);
    readerRuntime.onConnect.fire(opening);
    opening.onMessage.fire({type: 'start_approved_read', windowId: activeTab.windowId, tabId: activeTab.id,
      expiresAt: Math.floor(performance.timeOrigin + performance.now()) + 5000});
    return opening;
  }

  async function receiveOffer(expectedReadId) {
    const attached = nativeReaders.length;
    const opening = startReader();
    await until(() => readerSample, 'approved toolbar owner sample');
    opening.onMessage.fire({type: 'approved_popup_checked', sample: readerSample.sample, focused: true});
    await until(() => nativeReaders.length === attached + 1 && nativeReaders[attached].sent.length === 1,
      'one hello on the approved native host');
    const native = nativeReaders.at(-1);
    assert.deepEqual(native.sent, [hello]);
    native.onMessage.fire(offer(expectedReadId));
    await until(() => opening.closed(), 'opening port stops after the permission offer');
    assert.deepEqual(opening.sent, [{state: 'permission_required', origin, readId: expectedReadId}]);
    return native;
  }

  function switchTab() {
    activeTab = {...activeTab, id: 12, url: FIXTURE_URL, documentId: 'other-odoo-listing'};
    tabs.onActivated.fire({tabId: activeTab.id, windowId: activeTab.windowId});
  }

  return {listing, reader, submitListing, receiveOffer, startReader, switchTab, nativeListing, nativeReaders, storage,
    writes, scriptReads, readerPageCalls, permissionReads, listingSender, readerSender,
    readerSample: () => readerSample, grant: () => { siteGrant = true; },
    decision(sender = readerSender) {
      const decision = port('approved_read_decision', sender);
      readerRuntime.onConnect.fire(decision);
      return decision;
    }};
}

test('the installed package routes keep approval, listing submission, and original status separate', async t => {
  assert.deepEqual(manifests.map(manifest => manifest.background.service_worker),
    ['listing-delivery-background.mjs', 'browser-session.mjs']);
  assert.deepEqual(manifests.map(manifest => manifest.action.default_popup), ['popup.html', 'browser-session.html']);
  const f = await fixture(t);
  const load = {channel: 'listing-delivery', action: 'load'};
  const recover = {type: 'approved_read_recovery'};
  const approve = {type: 'approve_read_origin', readId, granted: false};
  const check = {channel: 'listing-delivery', action: 'check', operationToken: operationId};
  assert.equal((await f.listing(load)).canSend, true);
  assert.deepEqual(await f.reader(recover), {state: 'none'});
  const initial = await f.submitListing();
  assert.equal(initial.outcome, 'UNCONFIRMED');
  assert.equal(initial.operationToken, operationId);
  assert.deepEqual(f.nativeListing.map(request => request.kind), ['LISTING_SUPPORT', 'SUBMIT']);
  const original = f.nativeListing[1];
  assert.deepEqual(original.payload, observation);
  assert.equal(original.payloadSha256, await listingDigest(canonicalListing(observation).bytes));
  assert.equal(f.storage.get('listingDelivery').operationId, operationId);
  const writes = f.writes.length, pageReads = f.scriptReads.length;

  // Switching away before the first ownership proof spends that opening.
  const stale = f.startReader();
  await until(f.readerSample, 'first reviewed popup sample');
  f.switchTab();
  stale.onMessage.fire({type: 'approved_popup_checked', sample: f.readerSample().sample, focused: true});
  assert.equal(stale.closed(), true);
  assert.deepEqual(f.nativeReaders, []);

  const denied = await f.receiveOffer(readId);
  assert.deepEqual(await f.reader(recover), {state: 'permission_pending'});
  assert.equal(await f.reader(approve, f.listingSender), undefined);
  assert.equal(await f.listing(check, f.readerSender), undefined);
  assert.equal(f.decision(f.listingSender).closed(), true);
  const decision = f.decision();
  decision.onMessage.fire({readId, origin});
  assert.equal(decision.sent.length, 1);
  assert.equal(decision.sent[0].state, 'current');
  assert.ok(decision.sent[0].deadline > Date.now());
  decision.disconnect();
  assert.deepEqual(await f.reader(approve), {state: 'unavailable'});
  assert.deepEqual(await f.reader(recover), {state: 'access_unconfirmed'});
  assert.equal(denied.sent.length, 2);
  assert.equal(denied.sent[1].state, 'permission_required');
  assert.deepEqual(await f.reader({...approve, granted: true}), {state: 'unavailable'});
  assert.deepEqual(await f.reader({type: 'end'}), {state: 'ended'});
  assert.equal(denied.closed(), true);

  const allowed = await f.receiveOffer(nextReadId);
  f.grant();
  assert.deepEqual(await f.reader({...approve, granted: true}), {state: 'unavailable'});
  assert.deepEqual(await f.reader(recover), {state: 'permission_pending'});
  assert.deepEqual(await f.reader({...approve, readId: nextReadId, granted: true}), {state: 'waiting_for_read'});
  assert.deepEqual(await f.reader(recover), {state: 'in_use'}, 'a reopened toolbar is told the approved read still holds the session');
  assert.equal(allowed.sent[1].state, 'ready');
  assert.deepEqual(f.nativeListing.map(request => request.kind), ['LISTING_SUPPORT', 'SUBMIT']);
  assert.equal(f.writes.length, writes);
  assert.equal(f.scriptReads.length, pageReads);
  assert.deepEqual(f.readerPageCalls, []);

  const checked = await f.listing(check);
  assert.equal(checked.outcome, 'RECORDED_FOR_THIS_SEND');
  assert.equal(checked.operationToken, operationId);
  assert.deepEqual(f.nativeListing.map(request => request.kind), ['LISTING_SUPPORT', 'SUBMIT', 'STATUS']);
  const status = f.nativeListing[2];
  assert.deepEqual(status, {version: 1, kind: 'STATUS', exchangeId: status.exchangeId,
    operationId, payloadSha256: original.payloadSha256});
  assert.notEqual(status.exchangeId, original.exchangeId);
  assert.deepEqual(f.storage.get('listingDelivery').receipt,
    {commitReceiptId: receiptId, committedExchangeId: original.exchangeId});
  assert.equal(f.scriptReads.length, pageReads);
  assert.deepEqual(f.readerPageCalls, []);
  assert.equal(f.nativeReaders.length, 2);
  assert.equal(allowed.sent.length, 2, 'the listing Check sends nothing on the approved page native port');
  assert.equal(f.permissionReads.length, 3, 'two offers and one affirmative approved-site permission check');
});
