import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import test from 'node:test';
import { receiptOffer } from '../src/browser-session-attachment.mjs';

const entries = [
  { name: 'full', file: '../src/browser-session-popup.mjs', worker: 'browser-session.mjs', attachment: true },
  { name: 'read-only', file: '../companion/src/approved-reader-popup.mjs', worker: 'approved-reader-worker.mjs', attachment: false },
];
const origin = 'https://workshop.example';
const offer = { state: 'permission_required', origin, readId: '11111111-1111-4111-8111-111111111111' };
const flush = async () => { for (let index = 0; index < 64; index++) await Promise.resolve(); };
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const plain = value => JSON.parse(JSON.stringify(value));

function mount(entry, { recovery = 'none', handler, permission, confirm = true, autoChallenge = true } = {}) {
  const messages = [], prompts = [], windowListeners = new Map(), elements = new Map();
  let closed = 0, selection = { isCollapsed: true, rangeCount: 0 };
  const document = { activeElement: null, visibilityState: 'visible', hasFocus: () => true, getSelection: () => selection,
    addEventListener() {}, removeEventListener() {},
    querySelector(selector) { return elements.get(selector) ?? null; },
    getElementById(id) { return elements.get('#' + id) ?? null; } };
  class Element {
    constructor(id) { this.id = id; this.hidden = ['allow-origin', 'requested-site', 'receipt-details', 'allow-receipt', 'cancel-receipt'].includes(id); this.disabled = false;
      this.tabIndex = 0; this.textContent = ''; this.isConnected = true; this.listeners = new Map(); this.attributes = new Map(); }
    addEventListener(type, fn) { const list = this.listeners.get(type) ?? []; list.push(fn); this.listeners.set(type, list); }
    removeEventListener(type, fn) { this.listeners.set(type, (this.listeners.get(type) ?? []).filter(item => item !== fn)); }
    setAttribute(name, value) { this.attributes.set(name, String(value)); }
    getAttribute(name) { return this.attributes.get(name) ?? null; }
    removeAttribute(name) { this.attributes.delete(name); }
    hasAttribute(name) { return this.attributes.has(name); }
    focus() { document.activeElement = this; }
    dispatch(type, options = {}) {
      const event = { type, target: this, currentTarget: this, isTrusted: true, defaultPrevented: false, button: 0, detail: 0,
        preventDefault() { this.defaultPrevented = true; }, ...options };
      for (const fn of this.listeners.get(type) ?? []) fn.call(this, event);
      if (type === 'click' && this.onclick) this.onclick(event);
      return event;
    }
    click(options) { return this.dispatch('click', options); }
    contains(node) { return node === this; }
    closest() { return null; }
  }
  for (const id of ['approved-read', 'allow-origin', 'requested-site', 'status', 'stop',
    ...(entry.attachment ? ['attachment', 'attachment-with-receipt', 'receipt-details', 'receipt-origin',
      'receipt-employer', 'receipt-posting', 'allow-receipt', 'cancel-receipt'] : [])]) elements.set('#' + id, new Element(id));
  const window = { close() { closed++; }, addEventListener(type, fn) {
    if (!windowListeners.has(type)) windowListeners.set(type, new Set()); windowListeners.get(type).add(fn); },
    removeEventListener(type, fn) { windowListeners.get(type)?.delete(fn); }, getSelection: document.getSelection };
  window.top = window;
  const fireWindow = type => { for (const fn of [...(windowListeners.get(type) ?? [])]) fn({ type }); };
  let now = 100000;
  const watchers = [], timers = new Map(), handshakes = [];
  const schedule = (callback, delay) => {
    const id = {};
    timers.set(id, { callback, at: now + delay });
    return id;
  };
  function advance(ms, run = true) {
    now += ms;
    if (run) {
      for (const [id, timer] of timers) {
        if (timer.at > now) continue;
        timers.delete(id);
        timer.callback();
      }
    }
  }
  const listeners = () => {
      const tasks = new Set();
      return { addListener: fn => tasks.add(fn), removeListener: fn => tasks.delete(fn),
        fire(...values) { for (const fn of tasks) fn(...values); } };
    };
  const serviceWorker = { ...listeners(), script: null, addEventListener(_type, fn) { this.addListener(fn); },
    removeEventListener(_type, fn) { this.removeListener(fn); } };
  const events = { onDetached: listeners(), onActivated: listeners(), onRemoved: listeners(), onReplaced: listeners(), onUpdated: listeners(), onFocusChanged: listeners() };
  let openPort;
  function connect(options) {
    if (options.name === 'attach_chosen_tab') {
      const port = { onMessage: listeners(), onDisconnect: listeners(), closed: false,
        postMessage(message) {
          handshakes.push(plain(message));
          if (message.type === 'choose_tab' || message.type === 'receipt_granted') {
            queueMicrotask(() => serviceWorker.fire({ source: { scriptURL: entry.worker },
              data: { type: 'check_attachment_popup', sample: message.type === 'choose_tab'
                ? offer.readId : '22222222-2222-4222-8222-222222222222', windowId: 7, tabId: 8 } }));
          } else if (message.type === 'attachment_popup_checked') {
            port.onMessage.fire(message.sample === offer.readId
              ? { state: 'receipt_offer', origin: 'https://jobs.lever.co', employer: 'east', postingId: offer.readId }
              : { state: 'attached' });
          }
        },
        disconnect() { if (!port.closed) { port.closed = true; port.onDisconnect.fire(); } },
      };
      openPort = port; return port;
    }
    if (options.name === 'approved_read_open') {
      const port = { onMessage: listeners(), onDisconnect: listeners(), closed: false,
        postMessage(message) {
          if (port.closed) throw Error('closed');
          if (message.type === 'start_approved_read') {
            assert.equal(message.expiresAt, 1000 + now + 5000);
            messages.push({ type: message.type });
            if (autoChallenge) queueMicrotask(() => serviceWorker.fire({ source: { scriptURL: entry.worker }, data: { type: 'check_approved_popup',
              sample: '11111111-1111-4111-8111-111111111111', windowId: 7, tabId: 8 } }));
          } else if (message.type === 'approved_popup_checked') {
            Promise.resolve(handler ? handler({ type: 'start_approved_read' }) : offer).then(reply => port.onMessage.fire(reply));
          }
        },
        disconnect() { if (!port.closed) { port.closed = true; port.onDisconnect.fire(); } },
      };
      openPort = port; return port;
    }
    assert.deepEqual(plain(options), { name: 'approved_read_decision' });
    const port = {
      onMessage: listeners(), onDisconnect: listeners(), closed: false,
      postMessage(message) {
        handshakes.push(plain(message));
        if (confirm) port.onMessage.fire({ state: 'current', deadline: now + 8000 });
      },
      disconnect() {
        if (!port.closed) {
          port.closed = true;
          port.onDisconnect.fire();
        }
      },
    };
    watchers.push(port);
    return port;
  }
  const chrome = { extension: { getViews: () => [window] },
    windows: { onRemoved: listeners(), getCurrent: async () => ({ id: 7, type: 'normal', incognito: false }), onFocusChanged: events.onFocusChanged },
    tabs: { ...events, query: async () => [{ id: 8, windowId: 7, active: true, incognito: false,
      url: 'https://jobs.lever.co/east/' + offer.readId + '/apply' }] },
    runtime: { connect, getURL: name => name, async sendMessage(message) {
    messages.push(plain(message));
    if (handler) return handler(plain(message));
    if (message.type === 'approved_read_recovery') return { state: recovery };
    if (message.type === 'start_approved_read') return offer;
    if (message.type === 'approve_read_origin') return { state: message.granted ? 'waiting_for_read' : 'unavailable' };
    if (message.type === 'end') return { state: 'ended' };
    throw new Error('Unexpected message');
  } }, permissions: { async request(request) { prompts.push(plain(request)); return permission ? permission(plain(request)) : false; } } };
  const source = readFileSync(fileURLToPath(new URL(entry.file, import.meta.url)), 'utf8');
  const popup = source.replace("import { receiptOffer } from './browser-session-attachment.mjs';", '');
  vm.runInNewContext(popup, { receiptOffer, document, window, chrome, navigator: { serviceWorker }, URL, TextEncoder, Date: { now: () => now },
    performance: { timeOrigin: 1000, now: () => now },
    setTimeout: schedule, clearTimeout: id => timers.delete(id),
    queueMicrotask, AbortController, HTMLElement: Element, HTMLButtonElement: Element, Node: Element, console });
  return { document, elements, messages, prompts, watchers, handshakes, advance, timers, events, serviceWorker, get openPort() { return openPort; }, get closed() { return closed; },
    at: id => elements.get('#' + id), pagehide: () => fireWindow('pagehide'), blur: () => fireWindow('blur'),
    select: value => { selection = value; } };
}

for (const entry of entries) {
  test(`${entry.name}: recovery is passive and untrusted input cannot start or grant`, async () => {
    const ui = mount(entry, { recovery: 'permission_pending' }); await flush();
    assert.deepEqual(ui.messages, [{ type: 'approved_read_recovery' }]);
    assert.equal(ui.prompts.length, 0);
    assert.match(ui.at('status').textContent, /end.*session/i);
    assert.equal(ui.at('allow-origin').hidden, true);
    ui.at('approved-read').click({ isTrusted: false }); ui.at('stop').click({ isTrusted: false });
    ui.at('allow-origin').click({ isTrusted: false }); await flush();
    assert.equal(ui.messages.length, 1); assert.equal(ui.prompts.length, 0);
  });

  test(`${entry.name}: denial retains a reachable recovery and never reads the page`, async () => {
    const decision = deferred();
    const ui = mount(entry, { permission: () => decision.promise }); await flush();
    ui.at('approved-read').focus(); ui.at('approved-read').click(); await flush();
    assert.ok(ui.at('requested-site').textContent.includes(origin));
    assert.equal(ui.at('allow-origin').hidden, false);
    const described = (ui.at('allow-origin').getAttribute('aria-describedby') ?? '').split(/\s+/);
    assert.ok(described.includes('requested-site'));
    const allow = ui.at('allow-origin'); allow.focus(); allow.click(); allow.click(); await flush();
    assert.deepEqual(ui.prompts, [{ origins: [origin + '/*'] }]);
    assert.equal(allow.isConnected, true); assert.equal(allow.hidden, false);
    assert.equal(ui.document.activeElement, allow);
    decision.resolve(false); await flush();
    assert.match(ui.at('status').textContent, /access was not confirmed/i);
    assert.notEqual(ui.at('status').textContent, 'No active Kareero browser session.');
    assert.equal(ui.closed, 0);
    assert.equal(ui.at('stop').hidden, false);
    assert.equal(ui.at('stop').disabled, false);
    assert.deepEqual(ui.messages.map(message => message.type), ['approved_read_recovery', 'start_approved_read', 'approve_read_origin']);
    assert.deepEqual(ui.messages.at(-1), { type: 'approve_read_origin', readId: offer.readId, granted: false });
    ui.at('stop').focus(); ui.at('stop').click(); await flush();
    assert.equal(ui.at('status').textContent, 'Browser session ended.');
    assert.notEqual(ui.at('approved-read').getAttribute('aria-disabled'), 'true');
  });

  test(`${entry.name}: a rejected prompt or absent grant keeps later focus and explicit recovery`, async () => {
    for (const failure of ['reject', 'missing']) {
      const permission = failure === 'reject' ? () => Promise.reject(new Error('private browser detail')) : () => true;
      const ui = mount(entry, { permission, handler(message) {
        if (message.type === 'approved_read_recovery') return { state: 'none' };
        if (message.type === 'start_approved_read') return offer;
        if (message.type === 'approve_read_origin') return { state: 'unavailable' };
        if (message.type === 'end') return { state: 'ended' };
        throw new Error('Unexpected request');
      } });
      await flush();
      ui.at('approved-read').click(); ui.at('approved-read').click(); await flush();
      assert.equal(ui.messages.filter(message => message.type === 'start_approved_read').length, 1);
      ui.at('allow-origin').focus(); ui.at('allow-origin').click();
      ui.at('stop').focus(); await flush();
      assert.match(ui.at('status').textContent, /access was not confirmed/i);
      assert.equal(ui.document.activeElement, ui.at('stop'));
      assert.equal(ui.prompts.length, 1);
      assert.equal(ui.closed, 0);
      assert.equal(ui.messages.filter(message => message.type === 'approve_read_origin').length, 1);
      assert.doesNotMatch(ui.at('status').textContent, /private browser detail/);
    }
  });

  test(`${entry.name}: End retires a pending permission decision and late approval cannot navigate`, async () => {
    const decision = deferred();
    const ui = mount(entry, { permission: () => decision.promise }); await flush();
    ui.at('approved-read').click(); await flush();
    ui.at('allow-origin').focus(); ui.at('allow-origin').click(); await flush();
    ui.at('stop').focus(); ui.at('stop').click(); await flush();
    assert.equal(ui.at('status').textContent, 'Browser session ended.');
    decision.resolve(true); await flush();
    assert.deepEqual(ui.messages.map(message => message.type), ['approved_read_recovery', 'start_approved_read', 'end']);
    assert.equal(ui.closed, 0);
    assert.equal(ui.at('status').textContent, 'Browser session ended.');
  });

  test(`${entry.name}: failed End stays actionable and a fresh start requires a confirmed End`, async () => {
    let ends = 0;
    const ui = mount(entry, { handler(message) {
      if (message.type === 'approved_read_recovery') return { state: 'access_unconfirmed' };
      if (message.type === 'end') return ++ends === 1 ? { state: 'unavailable' } : { state: 'ended' };
      if (message.type === 'start_approved_read') return offer;
      throw new Error('Unexpected action');
    } });
    await flush();
    assert.match(ui.at('status').textContent, /access was not confirmed/i);
    ui.at('approved-read').click(); await flush();
    assert.equal(ui.messages.filter(message => message.type === 'start_approved_read').length, 0);
    ui.at('stop').click(); await flush();
    assert.match(ui.at('status').textContent, /end|session/i);
    assert.equal(ui.at('stop').disabled, false);
    ui.at('stop').click(); await flush();
    assert.equal(ui.at('status').textContent, 'Browser session ended.');
    ui.at('approved-read').click(); await flush();
    assert.equal(ui.messages.filter(message => message.type === 'start_approved_read').length, 1);
  });

  test(`${entry.name}: a granted current decision continues once and dismissal retires an old popup`, async () => {
    const delayed = deferred();
    const ui = mount(entry, { permission: () => delayed.promise }); await flush();
    ui.at('approved-read').click(); await flush(); ui.at('allow-origin').click();
    delayed.resolve(true); await flush();
    assert.deepEqual(ui.messages.at(-1), { type: 'approve_read_origin', readId: offer.readId, granted: true });
    assert.equal(ui.closed, 1);
    const late = deferred();
    const old = mount(entry, { permission: () => late.promise }); await flush();
    old.at('approved-read').click(); await flush(); old.at('allow-origin').click(); old.pagehide();
    late.resolve(true); await flush();
    assert.equal(old.closed, 0);
    assert.equal(old.messages.some(message => message.type === 'approve_read_origin'), false);
  });
}

function assertBlocked(ui) {
  for (const id of ['approved-read', 'attachment', 'attachment-with-receipt']) {
    assert.equal(ui.at(id).getAttribute('aria-disabled'), 'true');
    assert.equal(ui.at(id).tabIndex, -1);
  }
  assert.equal(ui.at('stop').getAttribute('aria-disabled'), 'false');
  assert.equal(ui.at('stop').tabIndex, 0);
  assert.equal(ui.prompts.length, 0);
  assert.equal(ui.closed, 0);
}

test('full Companion enables no starter from a partial, contradictory or wrong-turn answer', async () => {
  for (const reply of [undefined, null, {}, ['none'], { state: 'unknown' }, { state: 'ended' },
    { state: 'none', origin }, { state: 'none', busy: true }, { state: 'in_use', readId: offer.readId }]) {
    const ui = mount(entries[0], { handler: message => message.type === 'end'
      ? { state: 'ended', origin } : reply });
    await flush();
    assertBlocked(ui);
    assert.match(ui.at('status').textContent, /could not confirm/);
    ui.at('stop').click();
    await flush();
    assertBlocked(ui);
    assert.match(ui.at('status').textContent, /end was not confirmed/);
    assert.equal(ui.timers.size, 0);
  }
});

test('full Companion keeps the later End result or dismissal when recovery resolves last', async () => {
  for (const outcome of ['ended', 'unavailable', 'dismissed']) {
    const prior = deferred();
    const ui = mount(entries[0], { handler: message => message.type === 'end'
      ? { state: outcome } : prior.promise });
    assertBlocked(ui);
    if (outcome === 'dismissed') ui.pagehide();
    else ui.at('stop').click();
    await flush();
    const status = ui.at('status').textContent;
    prior.resolve({ state: outcome === 'ended' ? 'in_use' : 'none' });
    await flush();
    assert.equal(ui.at('status').textContent, status);
    assert.equal(ui.timers.size, 0);
    if (outcome === 'ended') {
      assert.equal(status, 'Browser session ended.');
      assert.equal(ui.at('approved-read').tabIndex, 0);
    } else assertBlocked(ui);
  }
});

test('full Companion refuses late idle and End even if the deadline callback has not run', async () => {
  for (const runTimer of [true, false]) {
    const recovery = deferred(), end = deferred();
    const ui = mount(entries[0], { handler: message => message.type === 'end' ? end.promise : recovery.promise });
    ui.advance(5000, runTimer);
    if (runTimer) assertBlocked(ui);
    recovery.resolve({ state: 'none' });
    await flush();
    assertBlocked(ui);
    ui.at('stop').click();
    ui.advance(5000, runTimer);
    if (runTimer) assertBlocked(ui);
    end.resolve({ state: 'ended' });
    await flush();
    assertBlocked(ui);
    assert.equal(ui.timers.size, 0);
    assert.deepEqual(ui.messages, [{ type: 'approved_read_recovery' }, { type: 'end' }]);
  }
});

test('only the full Companion offers and requests the optional receipt permission', async () => {
  const full = mount(entries[0], { permission: () => true }); await flush();
  full.at('attachment-with-receipt').click(); await flush();
  assert.deepEqual(full.prompts, []);
  full.at('allow-receipt').click(); await flush();
  assert.deepEqual(full.prompts, [{ permissions: ['webRequest'] }]);
  assert.deepEqual(full.handshakes.map(message => message.type), ['choose_tab', 'attachment_popup_checked',
    'request_receipt', 'receipt_granted', 'attachment_popup_checked']);
  assert.equal(full.closed, 1);
  const readOnly = mount(entries[1]); await flush();
  assert.equal(readOnly.at('attachment'), undefined);
  assert.equal(readOnly.at('attachment-with-receipt'), undefined);
  assert.equal(readOnly.prompts.length, 0);
});

test('End retires the optional receipt prompt before it can attach another tab', async () => {
  const grant = deferred();
  const ui = mount(entries[0], { permission: () => grant.promise });
  await flush();
  ui.at('attachment-with-receipt').click();
  await flush();
  ui.at('allow-receipt').click();
  ui.at('attachment').click();
  ui.at('approved-read').click();
  ui.at('stop').click();
  await flush();
  grant.resolve(true);
  await flush();
  assert.deepEqual(ui.prompts, [{ permissions: ['webRequest'] }]);
  assert.deepEqual(ui.messages, [{ type: 'approved_read_recovery' }, { type: 'end' }]);
  assert.equal(ui.openPort.closed, true);
  assert.equal(ui.handshakes.some(message => message.type === 'receipt_granted'), false);
  assert.equal(ui.closed, 0);
});

for (const entry of entries) {
  test(`${entry.name} never prompts for a malformed or replaced permission offer`, async () => {
    for (const changed of [{ origin: 'https://workshop.example/path' }, { origin: 'https://*.example' },
      { readId: '' }, { proof: 'extra' }]) {
      const ui = mount(entry, { handler: message => message.type === 'approved_read_recovery'
        ? { state: 'none' } : { ...offer, ...changed } });
      await flush();
      ui.at('approved-read').click();
      await flush();
      ui.at('allow-origin').click();
      await flush();
      assert.equal(ui.at('allow-origin').hidden, true);
      assert.equal(ui.prompts.length, 0);
      assert.deepEqual(ui.messages.map(message => message.type), ['approved_read_recovery', 'start_approved_read']);
    }
  });

  test(`${entry.name} ignores the previous start when End wins the race`, async () => {
    const reply = deferred();
    const ui = mount(entry, { handler: message => {
      if (message.type === 'approved_read_recovery') return { state: 'none' };
      if (message.type === 'start_approved_read') return reply.promise;
      if (message.type === 'end') return { state: 'ended' };
      throw new Error('Unrequested action');
    } });
    await flush();
    ui.at('approved-read').click();
    ui.at('stop').click();
    await flush();
    reply.resolve({ state: 'waiting_for_form' });
    await flush();
    assert.equal(ui.closed, 0);
    assert.equal(ui.at('status').textContent, 'Browser session ended.');
    assert.equal(ui.prompts.length, 0);
  });
}

for (const entry of entries) {
  test(`${entry.name} allows one prompt only for the same live offer`, async () => {
    const ui = mount(entry, { confirm: false });
    await flush();
    ui.at('approved-read').click();
    await flush();
    assert.deepEqual(ui.handshakes, [{ readId: offer.readId, origin }]);
    const allow = ui.at('allow-origin');
    allow.click();
    assert.equal(ui.prompts.length, 0);
    const port = ui.watchers[0];
    port.onMessage.fire({ state: 'current', deadline: 100000 });
    allow.click();
    assert.equal(ui.prompts.length, 0);
    assert.equal(port.closed, true);
    port.onMessage.fire({ state: 'current', deadline: 108000 });
    allow.click();
    assert.equal(ui.prompts.length, 0);
  });

  for (const edge of ['timer', 'late timer', 'native disconnect']) {
    test(`${entry.name} cannot request permission after ${edge}`, async () => {
      const ui = mount(entry);
      await flush();
      ui.at('approved-read').click();
      await flush();
      const allow = ui.at('allow-origin');
      assert.equal(allow.hidden, false);
      allow.focus();
      if (edge === 'native disconnect') ui.watchers[0].disconnect();
      else ui.advance(8001, edge !== 'late timer');
      allow.click();
      await flush();
      assert.equal(ui.prompts.length, 0);
      assert.equal(ui.watchers[0].closed, true);
      assert.equal(ui.timers.size, 0);
      assert.equal(allow.hidden, false);
      assert.equal(allow.getAttribute('aria-disabled'), 'true');
      assert.equal(ui.document.activeElement, allow);
      assert.deepEqual(ui.messages.map(message => message.type), ['approved_read_recovery', 'start_approved_read']);
      ui.at('stop').click();
      await flush();
      assert.equal(ui.at('status').textContent, 'Browser session ended.');
    });
  }

  test(`${entry.name} cannot answer a retired decision even with a late positive browser reply`, async () => {
    const result = deferred();
    const ui = mount(entry, { permission: () => result.promise });
    await flush();
    ui.at('approved-read').click();
    await flush();
    ui.at('allow-origin').click();
    assert.equal(ui.prompts.length, 1);
    ui.watchers[0].disconnect();
    result.resolve(true);
    await flush();
    assert.deepEqual(ui.messages.map(message => message.type), ['approved_read_recovery', 'start_approved_read']);
    assert.equal(ui.timers.size, 0);
    assert.equal(ui.closed, 0);
  });
}

for (const entry of entries) {
  test(`${entry.name}: the trusted start binds one popup and retires on ownership loss`, async () => {
    for (const loss of ['blur', 'pagehide', 'tab', 'timeout', 'end']) {
      const ui = mount(entry, { autoChallenge: false });
      await flush();
      ui.at('approved-read').click();
      assert.ok(ui.openPort); // The port exists before asynchronous sampling.
      ui.at('approved-read').click();
      await flush();
      assert.equal(ui.messages.filter(message => message.type === 'start_approved_read').length, 1);
      if (loss === 'blur') ui.blur();
      if (loss === 'pagehide') ui.pagehide();
      if (loss === 'tab') ui.events.onActivated.fire({ tabId: 9, windowId: 7 });
      if (loss === 'timeout') ui.advance(5001);
      if (loss === 'end') ui.at('stop').click();
      await flush();
      assert.equal(ui.openPort.closed, true);
      assert.equal(ui.prompts.length, 0);
      assert.equal(ui.at('allow-origin').hidden, true);
    }
  });
  test(`${entry.name}: navigation or a delayed timer while resolving the first tab retires Open`, async () => {
    for (const reason of ['navigation', 'deadline']) {
      const ui = mount(entry);
      await flush();
      ui.at('approved-read').click();
      if (reason === 'navigation') ui.events.onUpdated.fire(8, { status: 'loading' });
      else ui.advance(5000, false);
      await flush();
      assert.equal(ui.openPort.closed, true);
      assert.equal(ui.at('allow-origin').hidden, true);
      assert.equal(ui.messages.some(message => message.type === 'start_approved_read'), false);
      assert.equal(ui.prompts.length, 0);
    }
  });
  test(`${entry.name}: a crossed worker challenge cannot produce a site offer`, async () => {
    const ui = mount(entry, { autoChallenge: false });
    await flush(); ui.at('approved-read').click(); await flush();
    ui.serviceWorker.fire({ source: { scriptURL: 'other-worker.mjs' }, data: { type: 'check_approved_popup',
      sample: '11111111-1111-4111-8111-111111111111', windowId: 7, tabId: 8 } });
    await flush();
    assert.equal(ui.openPort.closed, true);
    assert.equal(ui.at('allow-origin').hidden, true);
    assert.equal(ui.prompts.length, 0);
  });
}
