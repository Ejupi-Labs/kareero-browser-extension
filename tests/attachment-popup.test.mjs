import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import { receiptOffer } from '../src/browser-session-attachment.mjs';

const html = readFileSync(new URL('../src/browser-session.html', import.meta.url), 'utf8');
const script = new vm.Script(readFileSync(new URL('../src/browser-session-popup.mjs', import.meta.url), 'utf8')
  .replace("import { receiptOffer } from './browser-session-attachment.mjs';", ''));
const start = 'attachment-with-receipt';
const allow = 'allow-receipt';
const cancel = 'cancel-receipt';
const origin = 'https://jobs.eu.lever.co';
const posting = { state: 'receipt_offer', origin, employer: 'East-Store', postingId: 'FA123456-3bCF-4421-9Ba0-abcd1234567A' };
const peer = { ...posting, postingId: posting.postingId.slice(0, -1) + 'b' };
const address = row => row.origin + '/' + row.employer + '/' + row.postingId + '/apply?private=hidden#form';
const fields = ['receipt-origin', 'receipt-employer', 'receipt-posting'];
const displayed = ui => fields.map(id => ui.at(id).textContent);
const sample = '12345678-1234-4234-8234-123456789abc';
const second = '22222222-2222-4222-8222-222222222222';
const flush = () => new Promise(resolve => setImmediate(resolve));
const plain = value => JSON.parse(JSON.stringify(value));

async function mount(worker) {
  const events = [], ports = [], prompts = [], messages = [], timers = new Map();
  let time = 20, closed = 0, selected, focused = true;
  function channel() {
    const set = new Set();
    events.push(set);
    return { addListener: fn => set.add(fn), removeListener: fn => set.delete(fn),
      fire(...args) { for (const fn of [...set]) fn(...args); } };
  }
  function target() {
    const handlers = new Map();
    return {
      addEventListener(type, fn) {
        if (!handlers.has(type)) handlers.set(type, channel());
        handlers.get(type).addListener(fn);
      },
      removeEventListener(type, fn) { handlers.get(type)?.removeListener(fn); },
      fire(type, data) { handlers.get(type)?.fire(data); },
    };
  }
  const elements = new Map();
  const document = { ...target(), visibilityState: 'visible', hasFocus: () => focused,
    getSelection: () => ({ isCollapsed: !selected, containsNode: node => node === selected }),
    querySelector: selector => elements.get(selector.slice(1)) };
  const at = id => elements.get(id);
  for (const [, tag, id] of html.matchAll(/<([^>]+\bid="([^"]+)"[^>]*)>/gu)) {
    const attrs = new Map([...tag.matchAll(/([\w-]+)="([^"]+)"/gu)].map(([, key, value]) => [key, value]));
    elements.set(id, { ...target(), hidden: /\bhidden\b/u.test(tag), textContent: '',
      setAttribute: (key, value) => attrs.set(key, value), getAttribute: key => attrs.get(key),
      append(...text) { this.textContent += text.join(''); },
      focus() {
        if (document.activeElement !== this) document.activeElement?.fire('blur');
        document.activeElement = this;
        document.fire('focusin');
      } });
  }
  const window = { ...target(), close() { closed++; } };
  window.top = window;
  const serviceWorker = target();
  const workerScript = 'browser-session.mjs';
  const host = { id: 4, type: 'normal', incognito: false, focused: false };
  const tab = { id: 5, windowId: 4, active: true, incognito: false, url: address(posting) };
  const chrome = {
    extension: { getViews: () => [window] },
    windows: { getCurrent: async () => host, onFocusChanged: channel(), onRemoved: channel() },
    tabs: { query: async () => [tab], onActivated: channel(), onRemoved: channel(),
      onDetached: channel(), onReplaced: channel(), onUpdated: channel() },
    runtime: {
      getURL: name => name,
      async sendMessage(message) {
        messages.push(plain(message));
        if (worker) return worker.reply(plain(message));
        return { state: message.type === 'end' ? 'ended' : 'none' };
      },
      connect(options) {
        const port = { options: plain(options), onMessage: channel(), onDisconnect: channel(), sent: [],
          postMessage(value) {
            assert.ok(!port.closed);
            port.sent.push(plain(value));
            worker?.receive(port, plain(value));
          },
          disconnect() { if (!port.closed) { port.closed = true; port.onDisconnect.fire(); } } };
        ports.push(port);
        return port;
      },
    },
    permissions: { request: options => new Promise((resolve, reject) => prompts.push({ options: plain(options), resolve, reject })) },
  };
  script.runInNewContext({ receiptOffer, chrome, document, window, navigator: { serviceWorker }, performance: { now: () => time, timeOrigin: 1000 },
    setTimeout(fn, ms) { timers.set(fn, time + ms); return fn; }, clearTimeout: fn => timers.delete(fn) });
  await flush();
  const baseline = events.reduce((n, set) => n + set.size, 0);
  const click = (id, options = {}) => {
    at(id).focus();
    at(id).fire('click', { isTrusted: true, button: 0, detail: 0, ...options });
  };
  async function challenge(change = {}, scriptURL = workerScript) {
    serviceWorker.fire('message', { source: { scriptURL }, data: { type: 'check_attachment_popup',
      sample, windowId: 4, tabId: 5, ...change } });
    await flush();
  }
  return { at, click, document, window, chrome, ports, prompts, messages, challenge, host, tab,
    get port() { return ports.at(-1); }, get closed() { return closed; },
    async offer(value = posting) {
      click(start);
      await flush();
      await challenge();
      ports.at(-1).onMessage.fire(value);
    },
    focus(value) { focused = value; window.fire(value ? 'focus' : 'blur'); },
    select(id) { selected = at(id); document.fire('selectionchange'); },
    advance(ms, run = true) {
      time += ms;
      if (run) for (const [fn, end] of timers) if (end <= time) { timers.delete(fn); fn(); }
    },
    retired() {
      assert.ok(ports.every(port => port.closed));
      assert.equal(timers.size, 0);
      assert.equal(events.reduce((n, set) => n + set.size, 0), baseline);
    },
  };
}

test('a second popup sees the same occupied session without replaying the posting or permission', async () => {
  let state = 'none', connections = 0;
  const worker = {
    reply(message) {
      if (message.type === 'end') {
        state = 'none';
        return { state: 'ended' };
      }
      assert.deepEqual(message, { type: 'approved_read_recovery' });
      return { state };
    },
    receive(port, message) {
      if (message.type === 'choose_tab') {
        assert.equal(state, 'none');
        state = 'in_use';
      } else if (message.type === 'attachment_popup_checked') {
        if (message.sample === sample) port.onMessage.fire(posting);
        else if (message.sample === second) {
          connections++;
          port.onMessage.fire({ state: 'attached' });
        }
      }
    },
  };
  const first = await mount(worker);
  first.click(start);
  await flush();
  await first.challenge();
  first.click(allow);
  first.prompts[0].resolve(true);
  await flush();
  await first.challenge({ sample: second });
  assert.equal(first.closed, 1);
  first.window.fire('pagehide');
  first.retired();
  const reopened = await mount(worker);
  assert.equal(reopened.at('status').textContent, 'A browser session is in use. Choose End session to start another.');
  assert.equal(reopened.at('stop').tabIndex, 0);
  assert.equal(reopened.at('stop').getAttribute('aria-disabled'), 'false');
  assert.deepEqual(displayed(reopened), ['', '', '']);
  for (const id of ['receipt-details', allow, cancel, 'requested-site', 'allow-origin']) {
    assert.equal(reopened.at(id).hidden, true);
  }
  const starters = ['approved-read', 'attachment', start];
  for (const id of starters) {
    assert.equal(reopened.at(id).tabIndex, -1);
    assert.equal(reopened.at(id).getAttribute('aria-disabled'), 'true');
    reopened.click(id);
  }
  reopened.click(allow);
  assert.equal(first.prompts.length, 1);
  assert.equal(reopened.prompts.length, 0);
  assert.equal(connections, 1);
  assert.deepEqual(reopened.messages, [{ type: 'approved_read_recovery' }]);
  reopened.click('stop');
  await flush();
  assert.deepEqual(reopened.messages, [{ type: 'approved_read_recovery' }, { type: 'end' }]);
  assert.equal(reopened.document.activeElement, reopened.at('stop'));
  assert.equal(reopened.at('status').textContent, 'Browser session ended.');
  for (const id of starters) assert.equal(reopened.at(id).tabIndex, 0);
  assert.equal(reopened.ports.length, 0);
  reopened.click('attachment');
  await flush();
  assert.equal(reopened.ports.length, 1);
  assert.equal(reopened.port.sent[0].receipt, false);
  reopened.window.fire('pagehide');
  reopened.retired();
});

test('ordinary keyboard and pointer choices use one bound port and never prompt', async () => {
  for (const state of ['attached', 'reader_attached', 'portal_attached']) {
    const ui = await mount();
    for (const options of [{ isTrusted: false }, { detail: 2 }, { button: 2 }, { ctrlKey: true }]) ui.click('attachment', options);
    assert.equal(ui.ports.length, 0);
    ui.click('attachment', { detail: state === 'attached' ? 0 : 1 });
    assert.deepEqual(ui.port.options, { name: 'attach_chosen_tab' });
    ui.click(start);
    ui.click('approved-read');
    await flush();
    assert.equal(ui.ports.length, 1);
    assert.deepEqual(ui.port.sent, [{ type: 'choose_tab', windowId: 4, tabId: 5, receipt: false, expiresAt: 6020 }]);
    await ui.challenge();
    assert.deepEqual(ui.port.sent[1], { type: 'attachment_popup_checked', sample, focused: true });
    ui.port.onMessage.fire({ state });
    assert.equal(ui.closed, 1);
    assert.deepEqual(ui.prompts, []);
    assert.deepEqual(ui.messages, [{ type: 'approved_read_recovery' }]);
    ui.retired();
  }
});

test('one deliberate permission request, then fresh proof only on focused return', async () => {
  const ui = await mount();
  await ui.offer();
  assert.equal(ui.at('receipt-origin').textContent, origin);
  assert.equal(ui.at('receipt-details').hidden, false);
  assert.equal(ui.at(allow).getAttribute('aria-describedby'), 'receipt-identity receipt-scope');
  assert.deepEqual(displayed(ui), [origin, posting.employer, posting.postingId]);
  assert.equal(ui.document.activeElement, ui.at(allow));
  let blocked = false;
  ui.at(allow).fire('keydown', { key: 'Enter', repeat: true, preventDefault() { blocked = true; } });
  assert.equal(blocked, true);
  ui.click(allow, { isTrusted: false });
  assert.equal(ui.prompts.length, 0);
  ui.click(allow);
  assert.deepEqual(ui.port.sent.at(-1), { type: 'request_receipt' });
  assert.deepEqual(ui.prompts[0].options, { permissions: ['webRequest'] });
  ui.click(allow);
  assert.equal(ui.prompts.length, 1);
  ui.focus(false);
  ui.chrome.windows.onFocusChanged.fire(-1);
  ui.advance(9000);
  ui.prompts[0].resolve(true);
  await flush();
  assert.equal(ui.port.sent.length, 3);
  ui.focus(true);
  await flush();
  assert.deepEqual(ui.port.sent.at(-1), { type: 'receipt_granted', expiresAt: 15020 });
  await ui.challenge({ sample: second });
  assert.deepEqual(ui.port.sent.at(-1), { type: 'attachment_popup_checked', sample: second, focused: true });
  ui.port.onMessage.fire({ state: 'portal_attached' });
  assert.equal(ui.closed, 1);
  ui.retired();
});

test('cancellation and negative decisions keep ordinary attachment a fresh choice', async () => {
  for (const result of ['cancel', 'denied', 'dismissed', 'error']) {
    const ui = await mount();
    const us = { ...posting, origin: 'https://jobs.lever.co' };
    ui.tab.url = address(us);
    await ui.offer(us);
    assert.deepEqual(displayed(ui), [us.origin, us.employer, us.postingId]);
    if (result === 'cancel') ui.click(cancel);
    else {
      ui.click(allow);
      if (result === 'error') ui.prompts[0].reject(Error('private'));
      else ui.prompts[0].resolve(result === 'denied' ? false : undefined);
    }
    await flush();
    assert.equal(ui.document.activeElement, ui.at('attachment'));
    assert.equal(ui.at('receipt-details').hidden, true);
    assert.deepEqual(displayed(ui), ['', '', '']);
    assert.equal(ui.at(allow).hidden, true);
    assert.match(ui.at('status').textContent, /verification is off.*unattached/i);
    assert.equal(ui.ports.length, 1);
    assert.equal(ui.prompts.length, result === 'cancel' ? 0 : 1);
    ui.retired();
    ui.click('attachment');
    await flush();
    assert.equal(ui.port.sent[0].receipt, false);
    await ui.challenge();
    ui.port.onMessage.fire({ state: 'attached' });
    assert.equal(ui.closed, 1);
    ui.retired();
  }
});

test('a late response respects moved focus and selected text', async () => {
  for (const id of ['status', 'receipt-details', 'stop']) {
    const ui = await mount();
    await ui.offer();
    ui.click(allow);
    const previous = ui.at('status').textContent;
    if (id === 'stop') ui.at('stop').focus();
    else ui.select(id);
    ui.prompts[0].resolve(false);
    await flush();
    assert.equal(ui.document.activeElement, ui.at(id === 'stop' ? 'stop' : allow));
    if (id === 'status') assert.ok(ui.at('status').textContent.startsWith(previous));
    if (id === 'receipt-details') assert.equal(ui.at('receipt-origin').textContent, origin);
    assert.equal(ui.at(allow).getAttribute('aria-disabled'), 'true');
    ui.retired();
  }
});

test('the exact employer and full code precede the choice without private address details', async () => {
  const long = { ...peer, employer: 'A-' + 'b'.repeat(126) };
  for (const row of [posting, peer, long]) {
    const ui = await mount();
    ui.tab.url = address(row);
    await ui.offer(row);
    assert.deepEqual(displayed(ui), [origin, row.employer, row.postingId]);
    assert.equal(ui.document.activeElement, ui.at(allow));
    assert.doesNotMatch(JSON.stringify([ui.port.sent, ui.messages, ui.at('status').textContent]), /private|hidden|East-Store|FA123456/);
    ui.click(cancel);
    assert.deepEqual(displayed(ui), ['', '', '']);
    ui.retired();
  }
});

test('a retired selection stays readable but can never become a new choice', async () => {
  const ui = await mount();
  await ui.offer();
  const previous = ui.port;
  ui.select('receipt-details');
  ui.click(cancel);
  assert.deepEqual(displayed(ui), [origin, posting.employer, posting.postingId]);
  assert.equal(ui.at(start).getAttribute('aria-disabled'), 'true');
  ui.click(start);
  ui.click(allow);
  previous.onMessage.fire(peer);
  assert.equal(ui.ports.length, 1);
  assert.deepEqual(ui.prompts, []);
  ui.select();
  assert.deepEqual(displayed(ui), ['', '', '']);
  assert.equal(ui.at('receipt-details').hidden, true);
  ui.tab.url = address(peer);
  await ui.offer(peer);
  previous.onMessage.fire(posting);
  assert.deepEqual(displayed(ui), [origin, peer.employer, peer.postingId]);
  ui.click(cancel);
  ui.retired();
});

test('expiry preserves a focused choice until Tab leaves it without hiding a later decision', async () => {
  for (const id of [allow, cancel]) {
    const ui = await mount();
    await ui.offer();
    const control = ui.at(id);
    control.focus();
    ui.select('receipt-details');
    ui.advance(45_000);
    assert.deepEqual(displayed(ui), [origin, posting.employer, posting.postingId]);
    assert.equal(control.getAttribute('aria-disabled'), 'true');
    assert.equal(control.tabIndex, -1);
    ui.select();
    assert.deepEqual(displayed(ui), ['', '', '']);
    assert.equal(ui.document.activeElement, control);
    assert.equal(control.hidden, false);
    control.fire('keydown', { key: 'Tab' });
    ui.at('approved-read').focus();
    assert.equal(control.hidden, true);
    ui.retired();

    ui.tab.url = address(peer);
    await ui.offer(peer);
    ui.at(cancel).focus();
    assert.equal(ui.at(allow).hidden, false);
    ui.click(allow);
    ui.at(cancel).focus();
    assert.equal(ui.at(allow).hidden, false);
    assert.equal(ui.at(cancel).hidden, false);
    assert.deepEqual(displayed(ui), [origin, peer.employer, peer.postingId]);
    ui.click(cancel);
    ui.prompts[0].resolve(true);
    await flush();
    ui.retired();
  }
});

test('a changed sampled address or a substituted display retires the receipt attempt', async () => {
  for (const next of [address(peer), address(posting) + 'x', undefined]) {
    const ui = await mount();
    ui.click(start);
    await flush();
    ui.tab.url = next;
    await ui.challenge();
    ui.port.onMessage.fire(posting);
    assert.deepEqual(displayed(ui), ['', '', '']);
    assert.equal(ui.port.sent.length, 1);
    ui.retired();
  }
  for (const id of fields) {
    const ui = await mount();
    await ui.offer();
    ui.at(id).textContent += 'x';
    ui.click(allow);
    assert.deepEqual(ui.prompts, []);
    ui.retired();
  }
  const ui = await mount();
  await ui.offer();
  ui.click(allow);
  ui.tab.url = address(peer);
  ui.prompts[0].resolve(true);
  await flush();
  assert.equal(ui.port.sent.at(-1).type, 'request_receipt');
  assert.deepEqual(displayed(ui), ['', '', '']);
  ui.retired();
});

test('matching unqualified tab and offer strings cannot make an application eligible', async () => {
  for (const mismatch of [{ employer: 'a'.repeat(129) }, { employer: '-east' }, { employer: 'A_B' },
    { postingId: posting.postingId.slice(1) }, { postingId: posting.postingId.replace('-', '.') },
    { origin: 'https://jobs.lever.co.example' }]) {
    const ui = await mount();
    const row = { ...posting, ...mismatch };
    ui.tab.url = address(row);
    await ui.offer(row);
    ui.click(allow);
    assert.deepEqual(ui.prompts, []);
    assert.deepEqual(displayed(ui), ['', '', '']);
    ui.retired();
  }
});

test('unproven, malformed and crossed answers cannot open a decision or close the popup', async () => {
  for (const value of [peer, { ...posting, employer: 'West' }, { ...posting, employer: 'east-store' },
    { ...posting, postingId: posting.postingId.toLowerCase() }, { ...posting, postingId: '<img>' },
    { ...posting, origin: 'https://jobs.lever.co' }, { ...posting, employer: null }, { state: 'receipt_offer', origin },
    { ...posting, origin: origin + '/private' }, { ...posting, extra: true },
    { state: 'receipt_offer', origin: 'https://jobs.lever.co.example' }, { state: 'ineligible' },
    { state: 'unavailable' }, { state: 'attached' }, null]) {
    const ui = await mount();
    await ui.offer(value);
    ui.click(allow);
    assert.equal(ui.prompts.length, 0);
    assert.equal(ui.closed, 0);
    assert.equal(ui.at('receipt-details').hidden, true);
    assert.doesNotMatch(ui.at('status').textContent, /private/);
    if (value?.state === 'ineligible') assert.match(ui.at('status').textContent, /Lever application/);
    ui.retired();
  }
  for (const invalid of ['worker', 'id', 'duplicate', 'extra', 'expired', 'replay']) {
    const ui = await mount();
    ui.click(start);
    await flush();
    if (invalid === 'expired') ui.advance(5000, false);
    await ui.challenge(invalid === 'id' ? { tabId: 6 } : invalid === 'extra' ? { private: true } : {},
      invalid === 'worker' ? 'crossed.mjs' : undefined);
    if (invalid === 'replay') {
      ui.port.onMessage.fire(posting);
      ui.click(allow);
      ui.prompts[0].resolve(true);
      await flush();
    }
    if (['duplicate', 'replay'].includes(invalid)) await ui.challenge();
    assert.equal(ui.closed, 0);
    ui.retired();
  }
});

test('ownership changes retire the attempt even before the initial identity read or during the native prompt', async () => {
  const losses = [
    ui => { ui.chrome.tabs.onActivated.fire({ windowId: 4, tabId: 6 }); ui.chrome.tabs.onActivated.fire({ windowId: 4, tabId: 5 }); },
    ui => ui.chrome.tabs.onDetached.fire(5), ui => ui.chrome.tabs.onReplaced.fire(6, 5),
    ui => ui.chrome.tabs.onRemoved.fire(5), ui => ui.chrome.windows.onFocusChanged.fire(6),
    ui => ui.chrome.windows.onRemoved.fire(4), ui => ui.chrome.tabs.onUpdated.fire(5, { status: 'loading' }),
    ui => ui.chrome.tabs.onUpdated.fire(5, { url: origin + '/another-job' }),
    ui => ui.window.fire('pagehide'), ui => ui.port.disconnect(), ui => ui.click('stop'),
    ui => { ui.document.visibilityState = 'hidden'; ui.document.fire('visibilitychange'); },
    ui => ui.advance(45_000),
  ];
  for (const stage of ['start', 'offer', 'prompt']) for (const loss of losses) {
    const ui = await mount();
    if (stage === 'start') ui.click(start);
    else await ui.offer();
    if (stage === 'prompt') ui.click(allow);
    const count = ui.port.sent.length;
    loss(ui);
    ui.prompts[0]?.resolve(true);
    await flush();
    assert.equal(ui.port.sent.length, count);
    assert.equal(ui.closed, 0);
    ui.retired();
  }
});

test('late granted answers do not affect a replacement attempt', async () => {
  const ui = await mount();
  await ui.offer();
  ui.click(allow);
  ui.click('stop');
  await flush();
  ui.click('attachment');
  ui.prompts[0].resolve(true);
  await flush();
  assert.equal(ui.port.sent.length, 1);
  await ui.challenge();
  ui.port.onMessage.fire({ state: 'attached' });
  assert.equal(ui.closed, 1);
  ui.retired();
});

test('a missing answer, stale offer or changed identity cannot continue', async () => {
  for (const loss of ['timeout', 'blur', 'delayed', 'changed-tab', 'private', 'wrong-window', 'popup', 'final-timeout']) {
    const ui = await mount();
    await ui.offer();
    if (loss === 'timeout') ui.advance(45000);
    if (loss === 'blur') ui.focus(false);
    if (loss === 'delayed') ui.advance(45000, false);
    ui.click(allow);
    if (['timeout', 'blur', 'delayed'].includes(loss)) assert.equal(ui.prompts.length, 0);
    if (loss === 'changed-tab') ui.tab.id++;
    if (loss === 'private') ui.host.incognito = true;
    if (loss === 'wrong-window') ui.host.id++;
    if (loss === 'popup') ui.chrome.extension.getViews = () => [];
    ui.prompts[0]?.resolve(true);
    await flush();
    if (loss === 'final-timeout') ui.advance(5000);
    else assert.equal(ui.port.sent.some(item => item.type === 'receipt_granted'), false);
    assert.equal(ui.closed, 0);
    ui.retired();
  }
});
