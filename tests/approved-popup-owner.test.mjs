import assert from 'node:assert/strict';
import test from 'node:test';
import { HOST_NAME } from '../src/browser-session-wire.mjs';

const builds = [
  ['browser session', '../src/browser-session.mjs', 'browser-session.html'],
  ['companion', '../companion/src/approved-reader-worker.mjs', 'approved-reader.html'],
];
const request = () => ({ type: 'start_approved_read', windowId: 7, tabId: 11,
  expiresAt: Math.floor(performance.timeOrigin + performance.now()) + 5000 });
const hello = { type: 'automatic_reader_hello', version: 2 };
const origin = 'https://workshop.example';
const readId = '11111111-1111-4111-8111-111111111111';
const offer = () => ({ type: 'automatic_reader_offer', version: 2, readId,
  goalId: '22222222-2222-4222-8222-222222222222', grantRevision: 3, origin,
  selectionDigest: 'a'.repeat(64), expiresAt: Math.floor(Date.now() / 1000) + 60 });
const settle = () => new Promise(resolve => setImmediate(resolve));

function event() {
  const handlers = new Set();
  return {
    addListener: fn => handlers.add(fn), removeListener: fn => handlers.delete(fn),
    fire: (...args) => [...handlers].map(fn => fn(...args)), count: () => handlers.size,
  };
}

function port(name, sender) {
  const sent = [], onMessage = event(), onDisconnect = event();
  let closed = false;
  return { name, sender, onMessage, onDisconnect, sent, closed: () => closed,
    postMessage: value => { assert.equal(closed, false); sent.push(value); },
    disconnect: () => { closed = true; },
    leave: () => { closed = true; onDisconnect.fire(); } };
}

let revision = 0;
async function toolbar([, worker, page]) {
  const id = 'ecmebohahpppjkdmbelpjhgjajogncjk';
  const getURL = path => 'chrome-extension://' + id + '/' + path;
  const sender = { id, url: getURL(page) };
  const host = { id: 7, type: 'normal', incognito: false, focused: false };
  const tab = { id: 11, windowId: 7, active: true, incognito: false };
  const samples = [], attached = [], permissions = [], actions = [];
  const popup = { id: 'one', url: sender.url, focused: true, visibilityState: 'visible',
    postMessage: sample => samples.push(sample) };
  const clients = { matchAll: async query => {
    assert.deepEqual(query, { type: 'window', includeUncontrolled: true });
    return [popup];
  } };
  const api = {
    runtime: { id, getURL, onMessage: event(), onConnect: event(),
      connectNative: name => { const native = port(name); attached.push(native); return native; } },
    windows: { getLastFocused: async () => ({ ...host }), get: async () => ({ ...host }),
      onFocusChanged: event(), onRemoved: event() },
    tabs: { query: async () => [{ ...tab }], create: input => actions.push(input),
      onUpdated: event(), onRemoved: event(), onActivated: event(), onReplaced: event(), onDetached: event() },
    permissions: { contains: async query => { permissions.push(query); return false; },
      request: query => actions.push(query) },
    scripting: { executeScript: input => actions.push(input) },
  };
  const previous = new Map(['chrome', 'clients'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  try {
    Object.assign(globalThis, { chrome: api, clients });
    await import(worker + '?toolbar=' + (++revision));
  } finally {
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  }
  const watched = [api.tabs.onUpdated, api.tabs.onRemoved, api.tabs.onActivated, api.tabs.onReplaced, api.tabs.onDetached,
    api.windows.onFocusChanged, api.windows.onRemoved];
  const counts = () => watched.map(item => item.count());
  const initial = counts();
  const connect = (from = sender) => {
    const opening = port('approved_read_open', from);
    api.runtime.onConnect.fire(opening);
    return opening;
  };
  const end = () => {
    const replies = [];
    api.runtime.onMessage.fire({ type: 'end' }, sender, reply => replies.push(reply));
    assert.deepEqual(replies, [{ state: 'ended' }]);
  };
  const begin = async () => {
    const opening = connect();
    opening.onMessage.fire(request());
    await settle();
    return opening;
  };
  const answer = (opening, sample = samples.at(-1)?.sample, fields = {}) => {
    opening.onMessage.fire({ type: 'approved_popup_checked', sample, focused: true, ...fields });
  };
  function released(opening) {
    assert.deepEqual(counts(), initial);
    assert.equal(opening.onMessage.count(), 0);
    assert.equal(opening.onDisconnect.count(), 0);
    assert.deepEqual(actions, []);
  }
  return { api, connect, begin, answer, end, released, sender, clients, host, tab, popup, samples, attached, permissions, actions };
}

for (const build of builds) {
  const [name] = build;
  for (const focused of [true, false]) test(name + ' asks only for the original offer with host focus ' + focused, async t => {
    const f = await toolbar(build);
    t.after(f.end);
    f.host.focused = focused;
    const opening = await f.begin();
    assert.equal(f.samples.length, 1);
    const [{ sample }] = f.samples;
    assert.match(sample, /^[a-f0-9-]{36}$/u);
    assert.deepEqual(f.samples[0], { type: 'check_approved_popup', sample, windowId: 7, tabId: 11 });
    assert.equal(f.attached.length, 0);
    const other = f.connect();
    assert.equal(other.closed(), true);
    f.answer(other, sample);
    assert.equal(f.attached.length, 0);
    f.answer(opening);
    await settle();
    assert.equal(f.attached.length, 1);
    const [native] = f.attached;
    assert.equal(native.name, HOST_NAME);
    assert.deepEqual(native.sent, [hello]);
    native.onMessage.fire(offer());
    await settle();
    assert.deepEqual(opening.sent, [{ state: 'permission_required', origin, readId }]);
    assert.deepEqual(f.permissions, [{ origins: [origin + '/*'] }]);
    f.answer(opening);
    opening.leave();
    assert.equal(native.closed(), false);
    assert.deepEqual(native.sent, [hello]);
    assert.equal(f.attached.length, 1);
    f.released(opening);
  });

  test(name + ' rejects wrong senders and requests without opening a native connection', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    for (const sender of [{ ...f.sender, tab: { id: 1 } }, { ...f.sender, id: 'another' },
      { ...f.sender, url: f.sender.url + '?tab' }]) {
      assert.equal(f.connect(sender).closed(), true);
    }
    for (const message of [{ ...request(), url: origin }, { ...request(), windowId: 8 },
      { ...request(), tabId: 12 }, { ...request(), tabId: -1 }, { ...request(), windowId: null }]) {
      const opening = f.connect();
      opening.onMessage.fire(message);
      await settle();
      assert.equal(opening.closed(), true);
      f.released(opening);
    }
    assert.deepEqual(f.samples, []);
    assert.deepEqual(f.attached, []);
    assert.deepEqual(f.permissions, []);
  });

  test(name + ' refuses an absent, hidden, ambiguous or different popup window', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    for (const found of [[], [f.popup, { ...f.popup, id: 'two' }], [{ ...f.popup, focused: false }],
      [{ ...f.popup, visibilityState: 'hidden' }], [{ ...f.popup, url: f.popup.url + '#copy' }]]) {
      f.clients.matchAll = async () => found;
      const opening = await f.begin();
      assert.equal(opening.closed(), true);
      f.released(opening);
    }
    assert.deepEqual(f.samples, []);
    assert.deepEqual(f.attached, []);
    assert.deepEqual(f.permissions, []);
  });

  test(name + ' rejects crossed or stale proof and changes while a challenge is in flight', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    const cases = [
      ['invisible', () => { f.popup.visibilityState = 'hidden'; }],
      ['other client', () => { f.popup.id = 'two'; }],
      ['inactive', () => { f.tab.active = false; }],
      ['tab switched', () => { f.tab.id = 12; }],
      ['private tab', () => { f.tab.incognito = true; }],
      ['private window', () => { f.host.incognito = true; }],
      ['missing browser focus', () => { delete f.host.focused; }],
      ['other window', () => { f.host.id = 8; }],
      ['window lost', () => f.api.windows.onFocusChanged.fire(-1)],
      ['closed', () => f.api.windows.onRemoved.fire(7)],
      ['navigation', () => f.api.tabs.onUpdated.fire(11, { status: 'loading' }, f.tab)],
      ['activation', () => f.api.tabs.onActivated.fire({ tabId: 20, windowId: 7 })],
      ['removal', () => f.api.tabs.onRemoved.fire(11)],
      ['replacement', () => f.api.tabs.onReplaced.fire(21, 11)],
      ['extra message', opening => opening.onMessage.fire(request())],
      ['unfocused reply', opening => f.answer(opening, undefined, { focused: false })],
      ['extra field', opening => f.answer(opening, undefined, { other: true })],
      ['wrong sample', opening => f.answer(opening, '33333333-3333-4333-8333-333333333333')],
      ['duplicate', opening => f.answer(opening)],
      ['dismissal', opening => opening.leave()],
      ['End', () => f.end()],
    ];
    const samples = new Set();
    for (const [label, interrupt] of cases) {
      Object.assign(f.host, { id: 7, focused: false, incognito: false });
      Object.assign(f.tab, { id: 11, active: true, incognito: false });
      Object.assign(f.popup, { id: 'one', visibilityState: 'visible' });
      const opening = await f.begin();
      assert.equal(f.samples.length, samples.size + 1, label);
      const sample = f.samples.at(-1).sample;
      assert(!samples.has(sample));
      samples.add(sample);
      interrupt(opening);
      f.answer(opening);
      await settle();
      assert.equal(f.attached.length, 0, label);
      assert.equal(opening.closed(), true, label);
      f.released(opening);
    }
    assert.deepEqual(f.permissions, []);
  });

  test(name + ' retires a replaced tab even before the initial identity arrives', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    const waiting = f.connect();
    f.api.tabs.onReplaced.fire(21, 11);
    waiting.onMessage.fire(request());
    await settle();
    assert.equal(waiting.closed(), true);
    assert.deepEqual(f.attached, []);
    assert.deepEqual(f.samples, []);
    f.released(waiting);
  });

  test(name + ' refuses an answer at its deadline before delivery of the timer', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    let now = performance.now();
    t.mock.method(performance, 'now', () => now);
    const opening = await f.begin();
    assert.equal(f.samples.length, 1);
    now += 5000;
    f.answer(opening);
    await settle();
    assert.equal(opening.closed(), true);
    assert.deepEqual(f.attached, []);
    f.released(opening);
  });

  test(name + ' a cold worker cannot renew the time remaining on the original click', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    let now = performance.now();
    t.mock.method(performance, 'now', () => now);
    const original = request();
    now += 4500;
    const opening = f.connect();
    opening.onMessage.fire(original);
    await settle();
    assert.equal(f.samples.length, 1);
    now += 500;
    f.answer(opening);
    await settle();
    assert.equal(opening.closed(), true);
    assert.deepEqual(f.attached, []);
    f.released(opening);
    const late = f.connect();
    late.onMessage.fire(original);
    await settle();
    assert.equal(late.closed(), true);
    assert.equal(f.samples.length, 1);
    f.released(late);
  });

  test(name + ' cannot use a retired identity lookup to start or end the next session', async t => {
    const f = await toolbar(build);
    t.after(f.end);
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const read = f.api.windows.getLastFocused;
    f.api.windows.getLastFocused = () => pending;
    const previous = await f.begin();
    f.end();
    assert.equal(previous.closed(), true);
    f.released(previous);
    f.api.windows.getLastFocused = read;
    const original = await f.begin();
    assert.equal(f.samples.length, 1);
    release({ ...f.host });
    await settle();
    assert.equal(f.samples.length, 1);
    assert.equal(f.attached.length, 0);
    f.answer(original);
    await settle();
    assert.equal(f.attached.length, 1);
    assert.deepEqual(f.attached[0].sent, [hello]);
    assert.deepEqual(f.permissions, []);
    assert.deepEqual(f.actions, []);
  });
}
