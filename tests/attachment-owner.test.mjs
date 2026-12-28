import test from 'node:test';
import assert from 'node:assert/strict';
import { attachmentOwner } from '../src/browser-session-attachment.mjs';

const origin = 'https://jobs.lever.co';
const offer = { state: 'receipt_offer', origin, employer: 'example', postingId: '11111111-1111-4111-8111-111111111111' };
const page = origin + '/example/11111111-1111-4111-8111-111111111111/apply?source=public#form';
const sender = { id: 'example', url: 'chrome-extension://example/browser-session.html' };
const settle = () => new Promise(resolve => setImmediate(resolve));
const expiry = () => Math.floor(performance.timeOrigin + performance.now()) + 5000;
const choose = (receipt = false) => ({ type: 'choose_tab', windowId: 7, tabId: 11, receipt, expiresAt: expiry() });
const grant = () => ({ type: 'receipt_granted', expiresAt: expiry() });

function fixture(t) {
  const handlers = [];
  function event() {
    const listeners = new Set();
    handlers.push(listeners);
    return { addListener: fn => listeners.add(fn), removeListener: fn => listeners.delete(fn),
      fire: (...args) => [...listeners].forEach(fn => fn(...args)) };
  }
  const challenges = [], attachments = [], permissions = [];
  const host = { id: 7, type: 'normal', incognito: false, focused: false };
  const tab = { id: 11, windowId: 7, url: page, active: true, incognito: false };
  const client = { id: 'original', url: sender.url, visibilityState: 'visible', focused: true,
    frameType: 'top-level', postMessage: value => challenges.push(value) };
  const windowClients = { matchAll: async () => [client] };
  const api = {
    runtime: { id: sender.id },
    windows: { getLastFocused: async () => host, onFocusChanged: event(), onRemoved: event() },
    tabs: { query: async () => [{ ...tab }], onActivated: event(), onUpdated: event(), onRemoved: event(),
      onDetached: event(), onReplaced: event() },
    permissions: { onRemoved: event(), contains: async query => { permissions.push(query); return true; } },
  };
  const session = {
    busy: false, automatic: false, ends: 0,
    isOpen: () => session.busy,
    end() { session.ends++; session.busy = false; },
    async bind(receipt, proof) {
      if (!proof.valid() || !await proof.recheck() || !proof.commit()) return 'unavailable';
      return receipt ? 'portal_attached' : 'reader_attached';
    },
    attach(receipt, proof) {
      attachments.push({ receipt, proof });
      session.busy = true;
      return session.bind(receipt, proof);
    },
  };
  const owner = attachmentOwner(api, session, () => session.automatic, { windowClients });
  function connect(from = sender, name = 'attach_chosen_tab') {
    const port = { sender: from, name, onMessage: event(), onDisconnect: event(), replies: [], closed: false,
      disconnect() { port.closed = true; }, postMessage: value => port.replies.push(value),
      leave() { port.closed = true; port.onDisconnect.fire(); },
      async send(value) { port.onMessage.fire(value); await settle(); },
      answer(sample = challenges.at(-1)?.sample) {
        return port.send({ type: 'attachment_popup_checked', sample, focused: true });
      } };
    owner.observe(port, sender.url);
    return port;
  }
  async function prompt() {
    const port = connect();
    await port.send(choose(true));
    await port.answer();
    assert.deepEqual(port.replies, [offer]);
    await port.send({ type: 'request_receipt' });
    return port;
  }
  t.after(() => {
    owner.end();
    assert.ok(handlers.every(set => set.size === 0));
  });
  return { api, tab, host, client, windowClients, owner, session, challenges, attachments, permissions, connect, prompt,
    released() { assert.equal(owner.isOpen(), false); assert.ok(handlers.every(set => set.size === 0)); } };
}

test('ordinary attachment keeps the exact chosen address private and never asks for receipt permission', async t => {
  const f = fixture(t);
  f.tab.url = 'https://example.org/details?job=42';
  const port = f.connect();
  assert.equal(f.challenges.length, 0);
  await port.send(choose());
  const [{ sample }] = f.challenges;
  assert.deepEqual(f.challenges, [{ type: 'check_attachment_popup', sample, tabId: 11, windowId: 7 }]);
  assert.equal(f.attachments.length, 0);
  await port.answer();
  assert.deepEqual(port.replies, [{ state: 'reader_attached' }]);
  assert.deepEqual(f.permissions, []);
  assert.equal(f.attachments.length, 1);
  const [{ receipt, proof }] = f.attachments;
  assert.equal(receipt, false);
  assert.deepEqual([proof.tabId, proof.windowId, proof.url], [11, 7, f.tab.url]);
  assert.equal(proof.commit(), false);
  assert.equal(await proof.recheck(), false);
  port.leave();
  f.released();
  assert.equal(f.session.ends, 0);
});

test('native decision may suspend focus, then needs a new sample and effective permission', async t => {
  const f = fixture(t);
  const port = await f.prompt();
  f.client.focused = false;
  f.api.windows.onFocusChanged.fire(-1);
  assert.deepEqual(f.attachments, []);
  assert.deepEqual(f.permissions, []);
  f.client.focused = true;
  f.api.windows.onFocusChanged.fire(7);
  await port.send(grant());
  assert.equal(f.challenges.length, 2);
  assert.notEqual(f.challenges[0].sample, f.challenges[1].sample);
  assert.deepEqual(f.attachments, []);
  await port.answer();
  assert.equal(f.attachments.length, 1);
  assert.equal(f.attachments[0].receipt, true);
  assert.deepEqual(port.replies.at(-1), { state: 'portal_attached' });
  assert.equal(f.permissions.length, 3);
  for (const query of f.permissions) assert.deepEqual(query, { permissions: ['webRequest'] });
  f.released();
});

test('only the exact hosted application is eligible, including the European host', async t => {
  const f = fixture(t);
  for (const url of [page.replace('jobs.', 'other.'), page.replace('/apply', ''), page.replace('/example/', '/'),
    page.replace('/apply', '/apply/extra'), page.replace('.co/', '.co:444/')]) {
    f.tab.url = url;
    const port = f.connect();
    await port.send(choose(true));
    await port.answer();
    assert.deepEqual(port.replies, [{ state: 'ineligible' }]);
    f.released();
  }
  f.tab.url = page.replace('jobs.', 'jobs.eu.');
  const port = f.connect();
  await port.send(choose(true));
  await port.answer();
  assert.deepEqual(port.replies, [{ ...offer, origin: 'https://jobs.eu.lever.co' }]);
  port.leave();
  assert.deepEqual(f.attachments, []);
  f.released();
});

test('only the exact public employer segment and posting code leave the chosen address', async t => {
  const f = fixture(t);
  for (const employer of ['East-' + 'A'.repeat(123), 'West']) {
    for (const suffix of ['a', 'B']) {
      const postingId = 'Fa123456-ABCD-1234-EF12-123456789ab' + suffix;
      f.tab.url = origin + '/' + employer + '/' + postingId + '/apply?private=hidden#form';
      const port = f.connect();
      await port.send(choose(true));
      await port.answer();
      assert.deepEqual(port.replies, [{ ...offer, employer, postingId }]);
      port.leave();
      f.released();
    }
  }
  assert.deepEqual(f.permissions, []);
  assert.deepEqual(f.attachments, []);
});

test('rejects foreign senders, overlapping sessions and malformed or premature input', async t => {
  const f = fixture(t);
  for (const bad of [{ id: 'other' }, { tab: {} }, { url: sender.url + '?extra' }, { frameId: 1 }, { origin: 'https://example.org' }])
    assert.equal(f.connect({ ...sender, ...bad }).closed, true);
  assert.equal(f.connect(sender, 'other').closed, true);
  for (const key of ['busy', 'automatic']) {
    f.session[key] = true;
    assert.equal(f.connect().closed, true);
    f.session[key] = false;
  }
  for (const message of [grant(), { ...choose(), extra: true }, { ...choose(), tabId: -1 },
    { ...choose(), receipt: 1 }, { ...choose(), expiresAt: expiry() - 6000 }]) {
    const port = f.connect();
    await port.send(message);
    f.released();
  }
  assert.deepEqual(f.challenges, []);
  const port = f.connect();
  await port.send(choose(true));
  assert.equal(f.connect().closed, true);
  assert.equal(f.owner.isOpen(), true);
  await port.answer();
  await port.send(grant());
  f.released();
  assert.deepEqual(f.attachments, []);
});

test('rejects missing or competing owners and stale receipt answers', async t => {
  for (const change of [
    f => { f.host.type = 'popup'; }, f => { f.tab.active = false; }, f => { f.tab.incognito = true; },
    f => { f.client.id = 'other'; }, f => { f.client.focused = false; },
    f => { f.windowClients.matchAll = async () => [f.client, { ...f.client }]; },
    f => { f.client.visibilityState = 'hidden'; }, f => { f.client.frameType = 'nested'; },
    f => { f.tab.url = page.replace('11111111', '22222222'); },
    f => { f.api.permissions.contains = async () => false; },
    f => { f.api.permissions.contains = async () => { throw Error(); }; },
    f => { f.session.automatic = true; },
  ]) {
    const f = fixture(t);
    const port = await f.prompt();
    change(f);
    await port.send(grant());
    assert.equal(f.challenges.length, 1);
    assert.deepEqual(f.attachments, []);
    f.released();
  }
  const f = fixture(t);
  const port = await f.prompt();
  await port.send(grant());
  await port.answer(f.challenges[0].sample);
  assert.deepEqual(f.attachments, []);
  f.released();
});

test('events latch loss even when the original tab is active again', async t => {
  for (const invalidate of [
    api => api.tabs.onActivated.fire({ windowId: 7, tabId: 12 }),
    api => api.tabs.onRemoved.fire(11), api => api.tabs.onDetached.fire(11),
    api => api.tabs.onReplaced.fire(12, 11), api => api.tabs.onUpdated.fire(11, { status: 'loading' }),
    api => api.tabs.onUpdated.fire(11, { url: page + 'changed' }),
    api => api.windows.onRemoved.fire(7), api => api.windows.onFocusChanged.fire(8),
    api => api.permissions.onRemoved.fire({ permissions: ['webRequest'] }),
  ]) {
    const f = fixture(t);
    const port = await f.prompt();
    invalidate(f.api);
    f.api.tabs.onActivated.fire({ windowId: 7, tabId: 11 });
    await port.send(grant());
    f.released();
    assert.deepEqual(f.attachments, []);
  }
});

test('End during native binding cancels once and a late success cannot release the next attempt', async t => {
  const f = fixture(t);
  const late = Promise.withResolvers();
  f.session.bind = () => late.promise;
  const port = f.connect();
  await port.send(choose());
  await port.answer();
  assert.equal(f.owner.isOpen(), true);
  assert.equal(f.connect().closed, true);
  f.owner.end();
  port.leave();
  f.released();
  assert.equal(f.session.ends, 1);
  const next = f.connect();
  const [{ proof }] = f.attachments;
  assert.equal(await proof.recheck(), false);
  assert.equal(proof.commit(), false);
  late.resolve('attached');
  await settle();
  assert.equal(f.owner.isOpen(), true);
  assert.equal(next.closed, false);
  assert.deepEqual(port.replies, [{ state: 'unavailable' }]);
  assert.equal(f.session.ends, 1);
});

test('popup loss cancels a pending handoff but never a committed document', async t => {
  for (const committed of [false, true]) {
    const f = fixture(t);
    const port = f.connect();
    f.session.bind = async (_, proof) => {
      if (committed) proof.commit();
      port.leave();
      return 'attached';
    };
    await port.send(choose());
    await port.answer();
    f.released();
    assert.equal(f.session.ends, committed ? 0 : 1);
    assert.deepEqual(port.replies, []);
  }
});

test('deadlines apply to delayed browser answers, decisions and pending document binding', async t => {
  const clock = { timeOrigin: performance.timeOrigin, now: () => now };
  let now = performance.now();
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'performance');
  Object.defineProperty(globalThis, 'performance', { configurable: true, value: clock });
  t.after(() => Object.defineProperty(globalThis, 'performance', descriptor));
  const f = fixture(t);
  const waiting = Promise.withResolvers();
  f.api.tabs.query = () => waiting.promise;
  const first = f.connect();
  await first.send(choose());
  now += 5001;
  waiting.resolve([f.tab]);
  await settle();
  assert.deepEqual(f.challenges, []);
  f.released();
  const port = await f.prompt();
  now += 45001;
  await port.send(grant());
  f.released();
  assert.deepEqual(f.permissions, []);
  const final = await f.prompt();
  await final.send(grant());
  f.session.bind = async (_, proof) => {
    now += 5001;
    return proof.commit() ? 'attached' : 'unavailable';
  };
  await final.answer();
  f.released();
  assert.equal(f.session.ends, 1);
  assert.deepEqual(final.replies.at(-1), { state: 'unavailable' });
});

test('an unanswered challenge expires without a message', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const f = fixture(t);
  const port = f.connect();
  await port.send(choose());
  t.mock.timers.tick(5001);
  await port.answer();
  assert.deepEqual(f.attachments, []);
  f.released();
});

test('a repeated challenge response cancels the in-flight comparison before attachment', async t => {
  const f = fixture(t);
  const port = f.connect();
  await port.send(choose());
  const waiting = Promise.withResolvers();
  f.api.windows.getLastFocused = () => waiting.promise;
  await port.answer();
  await port.answer();
  f.released();
  waiting.resolve(f.host);
  await settle();
  assert.deepEqual(f.attachments, []);
  assert.deepEqual(port.replies, [{ state: 'unavailable' }]);
});

test('loss of webRequest during the final document check invalidates the proof immediately', async t => {
  const f = fixture(t);
  const port = await f.prompt();
  await port.send(grant());
  const waiting = Promise.withResolvers();
  f.session.bind = async (_, proof) => {
    f.api.permissions.contains = () => waiting.promise;
    return await proof.recheck() && proof.commit() ? 'portal_attached' : 'unavailable';
  };
  await port.answer();
  assert.equal(f.attachments.length, 1);
  f.api.permissions.onRemoved.fire({ permissions: ['webRequest'] });
  assert.equal(f.attachments[0].proof.valid(), false);
  assert.equal(f.session.ends, 1);
  waiting.resolve(true);
  await settle();
  assert.deepEqual(port.replies.at(-1), { state: 'unavailable' });
  assert.equal(f.session.ends, 1);
  f.released();
});
