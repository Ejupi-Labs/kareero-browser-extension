import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { browserSession } from '../src/browser-session.mjs';
import { HOST_NAME, publicUrl, readCommand } from '../src/browser-session-wire.mjs';

const [hello, attached, navigate, navResult, observe, observation] =
  JSON.parse(readFileSync(new URL('./browser-session/vectors.json', import.meta.url), 'utf8'));

function listeners() {
  const handlers = [];
  return { addListener: fn => handlers.push(fn), fire: (...data) => handlers.forEach(fn => fn(...data)) };
}

function fixture() {
  const posted = [], targets = [];
  let tab = { id: 8, windowId: 2, url: hello.url, active: true, status: 'complete' };
  let doc = 'original';
  let disconnects = 0;
  let wake;
  const next = () => new Promise(resolve => { wake = resolve; });
  const port = {
    onMessage: listeners(), onDisconnect: listeners(),
    postMessage: value => { posted.push(value); wake?.(value); wake = null; },
    disconnect: () => { disconnects++; port.onDisconnect.fire(); },
  };
  const events = { onRemoved: listeners(), onActivated: listeners(), onUpdated: listeners() };
  const api = {
    tabs: { ...events, query: async () => [tab], update: async (id, changes) => {
      assert.equal(id, tab.id);
      tab = { ...tab, url: changes.url };
      doc = 'destination';
      events.onUpdated.fire(id, changes);
    } },
    windows: { onFocusChanged: listeners(), get: async () => ({ focused: true }) },
    runtime: { connectNative: name => { assert.equal(name, HOST_NAME); return port; } },
    scripting: {
      executeScript: async ({ target, args }) => {
        if (!args) return [{ frameId: 0, documentId: doc, result: tab.url }];
        targets.push(target);
        if (args[1].kind === 'navigate') {
          return [{ frameId: 0, documentId: doc, result: { outcome: 'ready' } }];
        }
        return [{
          frameId: 0, documentId: doc,
          result: { outcome: 'ok', listings: observation.listings },
        }];
      },
    },
  };
  const session = browserSession(api, { delay: async () => {} });
  async function attach() {
    const challenge = next();
    const expected = session.attach(hello.challenge);
    assert.deepEqual(await challenge, hello);
    port.onMessage.fire(attached);
    assert.equal(await expected, 'attached');
  }
  return { session, port, api, next, attach, posted, targets, disconnects: () => disconnects };
}

test('the common wire vectors restrict action, version, sequence and destination', () => {
  assert.deepEqual(readCommand(navigate, 1, hello.origin), navigate.action);
  assert.deepEqual(readCommand(observe, 2, hello.origin), observe.action);
  assert.equal(readCommand(navigate, 2, hello.origin), null);
  assert.equal(readCommand(navigate, 1, 'https://other.example'), null);
  assert.equal(readCommand({ ...observe, version: 2 }, 2, hello.origin), null);
  assert.equal(readCommand({ ...observe, action: { ...observe.action, limit: 9 } }, 2, hello.origin), null);
  assert.equal(publicUrl('https://jobs.example/detail?session=secret'), null);
  assert.equal(publicUrl('https://user@jobs.example/detail'), null);
});

test('one reviewed navigation and observation use distinct witnessed documents', async () => {
  const f = fixture();
  try {
    await f.attach();
    let result = f.next();
    f.port.onMessage.fire(navigate);
    assert.deepEqual(await result, navResult);
    result = f.next();
    f.port.onMessage.fire(observe);
    assert.deepEqual(await result, observation);
    assert.deepEqual(f.targets, [
      { tabId: 8, documentIds: ['original'] }, { tabId: 8, documentIds: ['destination'] },
    ]);
  } finally { f.session.end(); }
});

test('an unacknowledged attach becomes unavailable when the native port ends', async () => {
  const f = fixture();
  const next = f.next();
  const acceptance = f.session.attach(hello.challenge);
  await next;
  f.port.onDisconnect.fire();
  assert.equal(await acceptance, 'unavailable');
  assert.equal(f.targets.length, 0);
});

test('tab switch and changed origin each withhold before injecting a command', async () => {
  for (const change of ['tab', 'origin']) {
    const f = fixture();
    await f.attach();
    if (change === 'tab') f.api.tabs.onActivated.fire({ tabId: 9, windowId: 2 });
    else f.api.tabs.onUpdated.fire(8, { url: 'https://another.example/' });
    f.port.onMessage.fire(navigate);
    assert.equal(f.disconnects(), 1);
    assert.deepEqual(f.targets, []);
  }
});

test('the packaged page rule rejects offscreen, ambiguous and downloading links', async () => {
  const { runInNewContext } = await import('node:vm');
  const { applyBrowserAction } = await import('../src/browser-session-page.mjs');
  const target = new URL(navigate.action.url);
  const scope = {
    location: new URL(hello.url),
    getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1' }),
    innerWidth: 600, innerHeight: 450,
  };
  const makeLink = ({ top = 0, download = false } = {}) => ({
    href: target.href, target: '_self', parentElement: null,
    closest: () => null, hasAttribute: name => name === 'download' && download,
    getBoundingClientRect: () => ({ left: 0, right: 100, top, bottom: top + 20, width: 100, height: 20 }),
    contains: node => node === link,
  });
  const link = makeLink();
  const response = links => {
    scope.document = { visibilityState: 'visible', querySelectorAll: () => links, elementFromPoint: () => link };
    scope.expected = hello.url;
    scope.action = navigate.action;
    return runInNewContext('(' + applyBrowserAction.toString() + ')(expected, action)', scope).outcome;
  };
  assert.equal(response([link]), 'ready');
  assert.equal(response([makeLink({ top: 500 })]), 'unsupported');
  assert.equal(response([makeLink({ download: true })]), 'unsupported');
  assert.equal(response([link, makeLink()]), 'unsupported');
});
