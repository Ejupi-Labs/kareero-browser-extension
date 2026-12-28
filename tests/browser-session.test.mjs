import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash, randomUUID } from 'node:crypto';
import { attachmentOwner } from '../src/browser-session-attachment.mjs';
import { browserSession } from '../src/browser-session.mjs';
import { helloAddress } from '../src/browser-configured-reader.mjs';
import { checkedPortalReply, portalCommand } from '../src/browser-session-portal.mjs';
import { HOST_NAME, publicUrl, readCommand } from '../src/browser-session-wire.mjs';

const [hello, attached, navigate, navResult, observe, observation] =
  JSON.parse(readFileSync(new URL('./browser-session/vectors.json', import.meta.url), 'utf8'));

function listeners() {
  const handlers = [];
  return {
    addListener: fn => handlers.push(fn),
    removeListener: fn => { const index = handlers.indexOf(fn); if (index >= 0) handlers.splice(index, 1); },
    fire: (...data) => [...handlers].forEach(fn => fn(...data)),
  };
}

function fixture(portalResult, { initialUrl = hello.url, readerPage } = {}) {
  const posted = [], targets = [], discarded = [], identityReads = [];
  let tab = { id: 8, windowId: 2, url: initialUrl, active: true, status: 'complete' };
  let doc = 'original';
  let disconnects = 0;
  let pageFocused = true;
  let windowFocused = true;
  let delayHook = async () => {};
  let wake;
  const next = () => new Promise(resolve => { wake = resolve; });
  const port = {
    onMessage: listeners(), onDisconnect: listeners(),
    postMessage: value => { posted.push(value); wake?.(value); wake = null; },
    disconnect: () => { disconnects++; port.onDisconnect.fire(); },
  };
  const events = { onRemoved: listeners(), onActivated: listeners(), onUpdated: listeners(),
    onDetached: listeners(), onReplaced: listeners() };
  const land = url => {
    tab = { ...tab, url };
    doc = 'destination';
    events.onUpdated.fire(tab.id, { url });
  };
  const api = {
    tabs: { ...events, query: async () => [tab], update: async (id, changes) => {
      assert.equal(id, tab.id);
      land(changes.url);
    } },
    windows: { onFocusChanged: listeners(), get: async () => ({ focused: windowFocused }) },
    runtime: { connectNative: name => { assert.equal(name, HOST_NAME); return port; } },
    scripting: {
      executeScript: async ({ target, args, files, world, func }) => {
        if (files) {
          assert.deepEqual(files, ['browser-portal-isolated.js']);
          assert.equal(world, 'ISOLATED');
          targets.push(target);
          return [{ frameId: 0, documentId: doc }];
        }
        if (!args) {
          if (func?.name !== 'applicationPageFocused') identityReads.push(target);
          return [{ frameId: 0, documentId: doc, result: func?.name === 'applicationPageFocused' ? pageFocused : tab.url }];
        }
        if (func?.name === 'discardPortalState') {
          assert.equal(world, 'ISOLATED');
          discarded.push({ target, scope: args[0] });
          return [{ frameId: 0, documentId: doc, result: null }];
        }
        targets.push(target);
        if (func?.name === 'readConfiguredPage') {
          assert.equal(world, 'ISOLATED');
          return [{ frameId: 0, documentId: doc,
            result: readerPage(args, () => { doc = 'replaced'; }) }];
        }
        if (world === 'ISOLATED') return [{ frameId: 0, documentId: doc, result: portalResult(args[1], land) }];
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
  const session = browserSession(api, { delay: () => delayHook() });
  async function attach(approval = attached, state = approval.type === 'attached' ? 'attached' : approval.type) {
    const request = next();
    const expected = session.attach();
    const url = helloAddress(initialUrl);
    assert.deepEqual(await request, { ...hello, url: url.href, origin: url.origin });
    port.onMessage.fire(approval);
    assert.equal(await expected, state);
  }
  return { session, port, api, next, attach, posted, targets, discarded, identityReads, disconnects: () => disconnects,
    land, setPageFocus: focused => { pageFocused = focused; },
    setWindowFocus: id => { windowFocused = id === 2; api.windows.onFocusChanged.fire(id); },
    setDelay: hook => { delayHook = hook; } };
}

// Drive the same popup owner and native handoff used by the full Companion.
// No script can run between choosing a tab and a native authorization.
function chooseTab(f, receipt = false) {
  const { api } = f;
  const popupUrl = 'chrome-extension://example/browser-session.html';
  const client = {
    id: 'popup', url: popupUrl, focused: true, visibilityState: 'visible', frameType: 'top-level',
    postMessage: value => samples.push(value),
  };
  api.runtime.id = 'example';
  if (receipt) api.permissions = { onRemoved: listeners(), contains: async query => {
    assert.deepEqual(query, { permissions: ['webRequest'] });
    return true;
  } };
  api.windows.getLastFocused = async () => ({ id: 2, type: 'normal', incognito: false, focused: false });
  api.windows.onRemoved = listeners();
  const original = api.tabs.query;
  api.tabs.query = async query => (await original(query)).map(tab => ({ ...tab, incognito: false }));
  const clients = { matchAll: async () => [client] };
  const owner = attachmentOwner(api, f.session, () => false, { windowClients: clients });
  const samples = [], messages = [];
  const port = {
    name: 'attach_chosen_tab', sender: { id: 'example', url: popupUrl, frameId: 0 },
    onMessage: listeners(), onDisconnect: listeners(),
    postMessage: value => messages.push(value), disconnect: () => port.onDisconnect.fire(),
  };
  owner.observe(port, popupUrl);
  port.onMessage.fire({ type: 'choose_tab', receipt, windowId: 2, tabId: 8,
    expiresAt: Math.floor(performance.timeOrigin + performance.now()) + 5000 });
  return { owner, messages, port, samples, confirm: async () => {
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(samples.length, 1);
    assert.deepEqual(f.posted, []);
    port.onMessage.fire({ type: 'attachment_popup_checked', sample: samples[0].sample, focused: true });
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(f.posted, [hello]);
    assert.deepEqual(f.identityReads, []);
  } };
}

test('the posting decision adds no fields or private suffix to the native hello', async () => {
  const origin = 'https://jobs.lever.co', employer = 'North-Shop', postingId = 'Fa123456-ABCD-1234-EF12-123456789abB';
  const url = origin + '/' + employer + '/' + postingId + '/apply';
  const f = fixture(null, { initialUrl: url + '?private=hidden#form' });
  const popup = chooseTab(f, true);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  async function answer() {
    await settle();
    popup.port.onMessage.fire({ type: 'attachment_popup_checked', sample: popup.samples.at(-1).sample, focused: true });
    await settle();
  }
  try {
    await answer();
    assert.deepEqual(popup.messages, [{ state: 'receipt_offer', origin, employer, postingId }]);
    popup.port.onMessage.fire({ type: 'request_receipt' });
    assert.deepEqual(f.posted, []);
    popup.port.onMessage.fire({ type: 'receipt_granted', expiresAt: Math.floor(performance.timeOrigin + performance.now()) + 5000 });
    await answer();
    assert.equal(popup.samples.length, 2);
    assert.deepEqual(f.posted, [{ ...hello, origin, url }]);
    assert.deepEqual(f.identityReads, []);
    assert.deepEqual(f.targets, []);
  } finally { popup.owner.end(); f.session.end(); }
});

test('a toolbar handoff queues one frame until the original document has normal focus', async () => {
  const f = fixture();
  f.setWindowFocus(-1);
  let returnToBrowser;
  f.setDelay(() => new Promise(resolve => { returnToBrowser = resolve; }));
  const popup = chooseTab(f);
  try {
    await popup.confirm();
    f.port.onMessage.fire(attached);
    f.port.onMessage.fire(navigate);
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(popup.messages, [{ state: 'attached' }]);
    assert.equal(popup.owner.isOpen(), false);
    assert.equal(f.identityReads.length, 1);
    assert.equal(f.targets.length, 0);
    popup.port.disconnect();
    assert.equal(f.session.isOpen(), true);
    const result = f.next();
    f.setWindowFocus(2);
    returnToBrowser();
    assert.deepEqual(await result, navResult);
    assert.deepEqual(f.targets, [{ tabId: 8, documentIds: ['original'] }]);
  } finally { popup.owner.end(); f.session.end(); }
});

for (const stage of ['native hello', 'document witness', 'focus return']) {
  test('End cannot release an early command during ' + stage, async () => {
    const f = fixture();
    f.setWindowFocus(-1);
    let resolve;
    const pending = new Promise(done => { resolve = done; });
    const read = f.api.scripting.executeScript;
    if (stage === 'document witness') f.api.scripting.executeScript = async input => {
      const result = await read(input);
      await pending;
      return result;
    };
    f.setDelay(() => pending);
    const popup = chooseTab(f);
    try {
      await popup.confirm();
      if (stage !== 'native hello') {
        f.port.onMessage.fire(attached);
        f.port.onMessage.fire(navigate);
        await new Promise(done => setImmediate(done));
        assert.equal(f.identityReads.length, 1);
      }
      popup.owner.end(); f.session.end();
      f.setWindowFocus(2);
      resolve();
      await new Promise(done => setImmediate(done));
      assert.equal(f.session.isOpen(), false);
      assert.equal(f.disconnects(), 1);
      assert.deepEqual(f.targets, []);
      assert.deepEqual(f.posted, [hello]);
      assert.equal(popup.messages.some(reply => reply.state === 'attached'), stage === 'focus return');
    } finally { resolve(); popup.owner.end(); f.session.end(); }
  });
}

test('a stale owner calculation cannot end or release a fresh native connection', async () => {
  const f = fixture();
  let resolve;
  const pending = new Promise(done => { resolve = done; });
  try {
    const first = f.session.attach(false, { valid: () => true, recheck: () => pending });
    f.session.end();
    assert.equal(f.session.isOpen(), false);
    const second = f.session.attach();
    resolve(false);
    assert.equal(await first, 'unavailable');
    await new Promise(done => setImmediate(done));
    assert.deepEqual(f.posted, [hello]);
    assert.equal(f.session.isOpen(), true);
    f.port.onMessage.fire(attached);
    assert.equal(await second, 'attached');
    assert.equal(f.disconnects(), 0);
  } finally { f.session.end(); }
});

test('one retained read binds the full address but publishes only the safe path and visible evidence', async () => {
  const url = hello.origin + '/jobs/details?utm_source=public#responsibilities';
  const sessionId = randomUUID();
  const goalId = randomUUID();
  const selectionDigest = createHash('sha256').update(['kareero-retained-tab-v1', sessionId, url].join('\0')).digest('hex');
  const safe = helloAddress(url).href;
  const approval = { type: 'retained_reader_attached', version: 2, sessionId, goalId, url: safe, selectionDigest };
  const command = { type: 'retained_reader_command', version: 2, sessionId, goalId, sequence: 1 };
  for (const [outcome, read, title, excerpt] of [
    ['selected_page', { outcome: 'selected_page', items: [{ url, title: 'Bread production', text: 'Mix and prepare dough' }], links: [] }, 'Bread production', 'Mix and prepare dough'],
    ['needs_navigation', { outcome: 'needs_navigation', items: [], links: [] }, null, null],
    ['insufficient_evidence', { outcome: 'insufficient_evidence', items: [], links: [] }, null, null],
    ['insufficient_evidence', { outcome: 'selected_page', items: [{ url, title: 'Bread production', text: url }], links: [] }, null, null],
  ]) {
    const f = fixture(undefined, { initialUrl: url, readerPage: args => {
      assert.deepEqual(args, [url, 'detail', null, false, true]);
      return read;
    } });
    try {
      await f.attach(approval, 'reader_attached');
      const observed = f.next();
      f.port.onMessage.fire(command);
      assert.deepEqual(await observed, { type: 'retained_reader_result', version: 2, sequence: 1,
        sessionId, goalId, url: safe, selectionDigest, outcome, title, excerpt });
      f.port.onMessage.fire(command);
      assert.equal(f.disconnects(), 1);
      assert.equal(f.targets.length, 1);
    } finally { f.session.end(); }
  }
});

test('retained attachment rejects query and fragment changes and discards a moving document', async () => {
  const url = hello.origin + '/jobs/details?utm_source=public#responsibilities';
  const sessionId = randomUUID();
  const goalId = randomUUID();
  const selectionDigest = createHash('sha256').update(['kareero-retained-tab-v1', sessionId, url].join('\0')).digest('hex');
  const approval = { type: 'retained_reader_attached', version: 2, sessionId, goalId,
    url: helloAddress(url).href, selectionDigest };
  const command = { type: 'retained_reader_command', version: 2, sessionId, goalId, sequence: 1 };
  for (const initialUrl of [url.replace('public', 'other'), url.replace('responsibilities', 'overview'),
    url.replace('/jobs/details', '/jobs/different'), url.replace(hello.origin, 'https://other.example')]) {
    const f = fixture(undefined, { initialUrl, readerPage: () => assert.fail('Unexpected capture') });
    await f.attach(approval, 'unavailable');
    assert.equal(f.targets.length, 0);
    assert.equal(f.posted.length, 1);
  }
  for (const navigation of [false, true]) {
    const f = fixture(undefined, { initialUrl: url, readerPage: (_, replace) => {
      if (navigation) f.land(url.replace('public', 'other'));
      else replace();
      return { outcome: 'selected_page', items: [{ url, title: 'Bread production', text: 'Mix and prepare dough' }], links: [] };
    } });
    try {
      await f.attach(approval, 'reader_attached');
      f.port.onMessage.fire(command);
      for (let attempt = 0; attempt < 100 && f.disconnects() === 0; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 1));
      }
      assert.equal(f.disconnects(), 1);
      assert.equal(f.posted.length, 1);
    } finally { f.session.end(); }
  }
});

test('configured reads publish only the approved query and bind the chosen tab, document and goal before and after the DOM action', async () => {
  const url = hello.origin + '/jobs/details?job=42';
  const approval = { type: 'reader_attached', version: 2, sessionId: randomUUID(), goalId: randomUUID(),
    source: { sourceId: randomUUID(), revision: 1, origin: hello.origin, pathPrefix: '/jobs/',
      queryRule: { path: '/jobs/details', key: 'job' }, mode: 'detail', rule: null } };
  const command = { type: 'reader_command', version: 2, sessionId: approval.sessionId, goalId: approval.goalId, sequence: 1 };
  const read = { outcome: 'selected_page', items: [{ url, title: 'Reviewed posting', text: 'Visible excerpt' }], links: [] };
  const good = fixture(undefined, { initialUrl: url, readerPage: args => {
    assert.deepEqual(args, [url, 'detail', null]);
    return read;
  } });
  try {
    await good.attach(approval);
    const reply = good.next();
    good.port.onMessage.fire(command);
    const observed = await reply;
    assert.equal(good.posted[0].url, hello.origin + '/jobs/details');
    assert.equal(observed.url, url);
    assert.equal(observed.goalId, approval.goalId);
    assert.equal(observed.sessionId, approval.sessionId);
    assert.deepEqual(good.targets, [{ tabId: 8, documentIds: ['original'] }]);
    good.port.onMessage.fire(command);
    assert.equal(good.disconnects(), 1);
    assert.equal(good.posted.length, 2);
  } finally { good.session.end(); }

  for (const changed of ['goal', 'document']) {
    const f = fixture(undefined, { initialUrl: url, readerPage: (_args, replace) => {
      assert.equal(changed, 'document');
      replace();
      return read;
    } });
    await f.attach(approval);
    const disconnected = new Promise(resolve => f.port.onDisconnect.addListener(resolve));
    f.port.onMessage.fire(changed === 'goal' ? { ...command, goalId: randomUUID() } : command);
    await disconnected;
    assert.equal(f.targets.length, changed === 'goal' ? 0 : 1);
    assert.equal(f.posted.length, 1);
  }
  const sensitive = fixture(undefined, { initialUrl: url + '&session=unique' });
  await sensitive.attach(approval, 'unavailable');
  assert.equal(sensitive.posted[0].url, hello.origin + '/jobs/details');
  assert.deepEqual(sensitive.targets, []);
  assert.deepEqual(sensitive.identityReads, []);
});

test('a configured probe binds the permitted source before any injection and accepts one immediately queued command', async () => {
  const url = hello.origin + '/jobs/details?job=42';
  const approval = { type: 'reader_attached', version: 2, sessionId: randomUUID(), goalId: randomUUID(), offerRules: true,
    source: { sourceId: randomUUID(), revision: 1, origin: hello.origin, pathPrefix: '/jobs/',
      queryRule: { path: '/jobs/details', key: 'job' }, mode: 'detail', rule: null } };
  const command = { type: 'reader_command', version: 2, sessionId: approval.sessionId, goalId: approval.goalId, sequence: 1 };
  const foreign = fixture(undefined, { initialUrl: 'https://outside.example/jobs/details?job=42' });
  await foreign.attach(approval, 'unavailable');
  assert.deepEqual(foreign.targets, []);
  assert.deepEqual(foreign.identityReads, []);
  assert.equal(foreign.posted.length, 1);
  const f = fixture(undefined, { initialUrl: url, readerPage: args => {
    assert.deepEqual(args, [url, 'detail', null, true]);
    return { outcome: 'selected_page', links: [], items: [{ url, title: 'Visible title', text: 'Public excerpt' }],
      ruleOptions: [{ rule: { root: 'main.opening', title: 'h1', text: 'p.summary', link: null },
        items: [{ url, title: 'Visible title' }] }] };
  } });
  try {
    const hello = f.next();
    const attach = f.session.attach();
    assert.equal((await hello).url, approval.source.origin + '/jobs/details');
    assert.deepEqual(f.identityReads, []);
    const reply = f.next();
    f.port.onMessage.fire(approval);
    f.port.onMessage.fire(command);
    assert.equal(await attach, 'reader_attached');
    const result = await reply;
    assert.equal(result.ruleOptions.length, 1);
    assert.equal(result.goalId, approval.goalId);
    assert.deepEqual(f.targets, [{ tabId: 8, documentIds: ['original'] }]);
  } finally { f.session.end(); }
});

test('a same-URL reload while binding a configured probe discards the queued command', async () => {
  const url = hello.origin + '/jobs/details';
  const approval = { type: 'reader_attached', version: 2, sessionId: randomUUID(), goalId: randomUUID(), offerRules: true,
    source: { sourceId: randomUUID(), revision: 1, origin: hello.origin, pathPrefix: '/jobs/',
      queryRule: null, mode: 'detail', rule: null } };
  const command = { type: 'reader_command', version: 2, sessionId: approval.sessionId, goalId: approval.goalId, sequence: 1 };
  const f = fixture(undefined, { initialUrl: url, readerPage: () => assert.fail('Reloaded document was read') });
  const execute = f.api.scripting.executeScript;
  f.api.scripting.executeScript = request => {
    f.api.tabs.onUpdated.fire(8, { status: 'loading' });
    return execute(request);
  };
  const initial = f.next();
  const attach = f.session.attach();
  await initial;
  f.port.onMessage.fire(approval);
  f.port.onMessage.fire(command);
  assert.equal(await attach, 'unavailable');
  assert.deepEqual(f.targets, []);
  assert.equal(f.posted.length, 1);
});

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
  const acceptance = f.session.attach();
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

for (const step of ['focus page', 'detach', 'replace']) {
  test('window focus alone cannot release queued work before ' + step, async () => {
    const f = fixture();
    f.setPageFocus(false);
    let resume;
    f.setDelay(() => new Promise(resolve => { resume = resolve; }));
    const popup = chooseTab(f);
    try {
      await popup.confirm();
      f.port.onMessage.fire(attached);
      f.port.onMessage.fire(navigate);
      await new Promise(resolve => setImmediate(resolve));
      assert.deepEqual(popup.messages, [{ state: 'attached' }]);
      assert.equal(typeof resume, 'function');
      assert.deepEqual(f.targets, []);
      if (step === 'detach') f.api.tabs.onDetached.fire(8, { oldWindowId: 2 });
      if (step === 'replace') f.api.tabs.onReplaced.fire(12, 8);
      f.setPageFocus(true);
      const next = f.next();
      resume();
      if (step === 'focus page') {
        assert.deepEqual(await next, navResult);
        assert.equal(f.targets.length, 1);
      } else {
        await new Promise(resolve => setImmediate(resolve));
        assert.deepEqual(f.posted, [hello]);
        assert.deepEqual(f.targets, []);
        assert.equal(f.session.isOpen(), false);
      }
    } finally { popup.owner.end(); f.session.end(); }
  });
}

function hostedInspection() {
  const base = 'https://jobs.lever.co/example/11111111-1111-4111-8111-111111111111/apply';
  const pageUrl = base + '?source=public#form';
  const sessionId = randomUUID();
  const selectionDigest = createHash('sha256').update(['kareero-reviewed-application-tab-v1', sessionId, pageUrl].join('\0')).digest('hex');
  const approval = { type: 'portal_attached', version: 1, sessionId, grantRevision: 1, expiresAt: Date.now() + 20000,
    purpose: 'hosted_application', selectionDigest };
  const route = { adapter: 'lever_hosted', pageUrl, destination: base, title: 'Synthetic opportunity' };
  const command = { version: 1, type: 'portal_command', sessionId, grantRevision: 1,
    seq: 1, actionId: randomUUID(), deadline: Date.now() + 10000,
    action: { kind: 'form', route, command: { kind: 'inspect_application' } } };
  return { pageUrl, approval, command, sessionId, selectionDigest, route, base };
}

for (const kind of ['ordinary', 'portal']) {
  test('a late ' + kind + ' command cannot retire the next session', async () => {
    const hosted = kind === 'portal' ? hostedInspection() : null;
    const f = fixture(undefined, { initialUrl: hosted?.pageUrl });
    let failOldRead;
    try {
      await f.attach(hosted?.approval);
      const query = f.api.tabs.query;
      f.api.tabs.query = () => new Promise((_, reject) => { failOldRead = reject; });
      f.port.onMessage.fire(hosted?.command ?? navigate);
      await new Promise(resolve => setImmediate(resolve));
      assert.equal(typeof failOldRead, 'function');
      f.session.end();
      f.api.tabs.query = query;
      const successor = kind === 'portal' ? hostedInspection().approval : attached;
      await f.attach(successor);
      failOldRead(new Error('Previous tab closed'));
      await new Promise(resolve => setImmediate(resolve));
      assert.equal(f.disconnects(), 1);
      assert.equal(f.session.isOpen(), true);
      assert.equal(f.posted.length, 2);
    } finally { f.session.end(); }
  });
}

test('hosted portal can return from desktop focus only on the same Chrome tab and full address', async () => {
  const { pageUrl, approval, command, sessionId, selectionDigest, route, base } = hostedInspection();
  const f = fixture(() => ({ outcome: 'unsupported' }), { initialUrl: pageUrl });
  try {
    await f.attach(approval);
    f.setWindowFocus(-1);
    f.setDelay(() => { f.setWindowFocus(2); });
    const checked = f.next();
    f.port.onMessage.fire(command);
    assert.deepEqual((await checked).result, { outcome: 'unsupported' });
    assert.equal(f.disconnects(), 0);
    f.setWindowFocus(3);
    assert.equal(f.disconnects(), 1);
  } finally { f.session.end(); }

  const other = fixture(() => assert.fail('Wrong address must not reach the evaluator'), { initialUrl: pageUrl + 'changed' });
  await other.attach(approval, 'unavailable');
  assert.equal(other.disconnects(), 1);

  const state = { id: sessionId, revision: 1, next: 1, until: approval.expiresAt, hosted: selectionDigest };
  const submit = { ...command, action: { ...command.action,
    command: { kind: 'submit', controlId: 'field-3', witness: randomUUID(), approved: [] } } };
  assert.ok(portalCommand(submit, state, pageUrl, new URL(base).origin));
  assert.equal(portalCommand({ ...submit, action: { ...submit.action, confirmationUrl: base + '/made-up' } },
    state, pageUrl, new URL(base).origin), null);
  assert.equal(checkedPortalReply(submit, state, { outcome: 'confirmed', providerRef: randomUUID() }), null);
});

test('the distributable application wire rejects credential and registration frames', () => {
  const pageUrl = 'https://jobs.lever.co/synthetic/11111111-1111-4111-8111-111111111111/apply';
  const origin = new URL(pageUrl).origin;
  const id = randomUUID();
  const context = { id, revision: 1, next: 1, until: Date.now() + 20000, hosted: 'a'.repeat(64) };
  const frame = { version: 1, type: 'portal_command', sessionId: id, grantRevision: 1, seq: 1,
    actionId: randomUUID(), deadline: Date.now() + 10000 };
  for (const kind of ['credential_fill', 'registration_activate', 'receipt', 'navigate']) {
    assert.equal(portalCommand({ ...frame, action: { kind, url: pageUrl } }, context, pageUrl, origin), null);
  }
  for (const kind of ['register', 'inspect', 'upload']) {
    const route = { pageUrl, destination: pageUrl, adapter: 'lever_hosted', title: 'Synthetic opportunity' };
    assert.equal(portalCommand({ ...frame, action: { kind: 'form', route, command: { kind } } }, context, pageUrl, origin), null);
  }
});

test('only the Browser Session popup may ask for passive site decision recovery', async () => {
  let dispatch, connect;
  const unusedEvent = { addListener() {} };
  const id = 'full-extension';
  const getURL = path => `chrome-extension://${id}/${path}`;
  const popup = { id, url: getURL('browser-session.html') };
  const before = globalThis.chrome;
  globalThis.chrome = {
    runtime: { id, getURL, onMessage: { addListener: fn => { dispatch = fn; } },
      onConnect: { addListener: fn => { connect = fn; } },
      connectNative: () => assert.fail('Passive recovery connected to the native host.') },
    tabs: { onUpdated: unusedEvent, onRemoved: unusedEvent, onActivated: unusedEvent,
      onDetached: unusedEvent, onReplaced: unusedEvent,
      query: () => assert.fail('Passive recovery queried browser tabs.') },
    windows: { onFocusChanged: unusedEvent,
      getLastFocused: () => assert.fail('Passive recovery queried browser windows.') },
    permissions: { contains: () => assert.fail('Passive recovery queried permissions.') },
  };
  try { await import('../src/browser-session.mjs?popup-recovery'); }
  finally { globalThis.chrome = before; }
  const message = { type: 'approved_read_recovery' };
  for (const sender of [
    { ...popup, id: 'foreign-extension' },
    { ...popup, url: getURL('approved-reader.html') },
    { ...popup, tab: { id: 8 } },
    { ...popup, frameId: 1 },
    { ...popup, origin: 'https://workshop.example' },
  ]) assert.equal(dispatch(message, sender, assert.fail), false);
  assert.equal(dispatch({ ...message, readId: 'untrusted' }, popup, assert.fail), false);
  assert.equal(dispatch({ type: 'start_approved_read' }, popup, assert.fail), false);
  assert.equal(dispatch({ type: 'attach' }, popup, assert.fail), false);
  assert.equal(dispatch({ type: 'attach', verifyReceipt: true }, popup, assert.fail), false);
  const responses = [];
  assert.equal(dispatch(message, popup, value => responses.push(value)), false);
  assert.deepEqual(responses, [{ state: 'none' }]);

  for (const sender of [popup, { ...popup, id: 'foreign-extension' },
    { ...popup, url: getURL('approved-reader.html') }, { ...popup, tab: { id: 8 } }]) {
    let closed = 0;
    connect({ name: 'approved_read_decision', sender, disconnect: () => { closed++; },
      onMessage: { addListener: assert.fail } });
    assert.equal(closed, 1);
  }
});

// Use the full worker's own message and port listeners. Only browser endpoints
// and the native side of the connection are supplied by the fixture.
async function recoveryWorker() {
  const f = fixture();
  const { api } = f;
  const id = 'example';
  const getURL = path => 'chrome-extension://' + id + '/' + path;
  const sender = { id, url: getURL('browser-session.html'), frameId: 0, origin: 'chrome-extension://' + id };
  const samples = [], messages = [];
  const client = { id: 'popup', url: sender.url, focused: true, frameType: 'top-level',
    visibilityState: 'visible', postMessage: value => samples.push(value) };
  const query = api.tabs.query;
  api.tabs.query = async options => (await query(options)).map(tab => ({ ...tab, incognito: false }));
  api.windows.getLastFocused = async () => ({ id: 2, type: 'normal', incognito: false, focused: false });
  api.windows.onRemoved = listeners();
  api.permissions = { contains: async () => false, onRemoved: listeners() };
  Object.assign(api.runtime, { id, getURL, onMessage: listeners(), onConnect: listeners() });
  const before = { chrome: globalThis.chrome, clients: globalThis.clients };
  try {
    globalThis.chrome = api;
    globalThis.clients = { matchAll: async () => [client] };
    await import('../src/browser-session.mjs?recovery=' + randomUUID());
  } finally {
    Object.assign(globalThis, before);
  }
  function send(type, fields = {}) {
    const replies = [];
    api.runtime.onMessage.fire({ type, ...fields }, sender, reply => replies.push(reply));
    return replies;
  }
  const check = state => assert.deepEqual(send('approved_read_recovery'), [{ state }]);
  const end = () => assert.deepEqual(send('end'), [{ state: 'ended' }]);
  function connect(name) {
    const port = { name, sender, onMessage: listeners(), onDisconnect: listeners(),
      postMessage: value => messages.push(value), disconnect: () => port.onDisconnect.fire() };
    api.runtime.onConnect.fire(port);
    return port;
  }
  async function begin(reader) {
    const port = connect(reader ? 'approved_read_open' : 'attach_chosen_tab');
    check('in_use');
    const scope = { windowId: 2, tabId: 8, expiresAt: Math.floor(performance.timeOrigin + performance.now()) + 5000 };
    port.onMessage.fire(reader ? { type: 'start_approved_read', ...scope } : { type: 'choose_tab', receipt: false, ...scope });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(samples.length, 1);
    check('in_use');
    assert.deepEqual(f.posted, []);
    port.onMessage.fire({ type: reader ? 'approved_popup_checked' : 'attachment_popup_checked',
      sample: samples[0].sample, focused: true });
    await new Promise(resolve => setImmediate(resolve));
    check('in_use');
  }
  return { ...f, messages, check, send, end, connect, begin };
}

test('passive recovery follows acquisition, live attachment, loss and End without another hello', async () => {
  for (const loss of ['disconnect', 'End']) {
    const worker = await recoveryWorker();
    try {
      worker.check('none');
      const abandoned = worker.connect('attach_chosen_tab');
      worker.check('in_use');
      abandoned.disconnect();
      worker.check('none');
      await worker.begin(false);
      worker.port.onMessage.fire(attached);
      await new Promise(resolve => setImmediate(resolve));
      assert.deepEqual(worker.messages, [{ state: 'attached' }]);
      worker.check('in_use');
      assert.equal(worker.disconnects(), 0);
      assert.deepEqual(worker.posted, [hello]);
      if (loss === 'End') worker.end();
      else worker.port.disconnect();
      worker.check('none');
      assert.equal(worker.disconnects(), 1);
    } finally { worker.end(); }
  }
});

for (const granted of [false, true]) test('approved read recovery after ' + (granted ? 'allowing' : 'declining') + ' site access', async () => {
  const worker = await recoveryWorker();
  try {
    await worker.begin(true);
    assert.deepEqual(worker.posted, [{ type: 'automatic_reader_hello', version: 2 }]);
    const readId = randomUUID();
    worker.port.onMessage.fire({ type: 'automatic_reader_offer', version: 2, readId,
      goalId: randomUUID(), grantRevision: 1, origin: 'https://workshop.example', selectionDigest: 'a'.repeat(64),
      expiresAt: Math.floor(Date.now() / 1000) + 60 });
    await new Promise(resolve => setImmediate(resolve));
    worker.check('permission_pending');
    worker.api.permissions.contains = async () => granted;
    const replies = worker.send('approve_read_origin', { readId, granted });
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(replies, [{ state: granted ? 'waiting_for_read' : 'unavailable' }]);
    worker.check(granted ? 'in_use' : 'access_unconfirmed');
    assert.equal(worker.posted.length, 2);
    worker.end();
    worker.check('none');
  } finally { worker.end(); }
});
