import { applyBrowserAction } from './browser-session-page.mjs';
import { exactKeys, FRAME_LIMIT, HOST_NAME, isChallenge, publicUrl, readCommand } from './browser-session-wire.mjs';

export function browserSession(api, { delay = ms => new Promise(resolve => setTimeout(resolve, ms)), lifetime = 90_000 } = {}) {
  let current = null;
  let generation = 0;
  function end() {
    generation++;
    const active = current;
    current = null;
    if (active) {
      clearTimeout(active.timer);
      active.resolve?.("unavailable");
      try { active.port.disconnect(); } catch { /* The native port already closed. */ }
    }
  }

  async function activeTab() {
    const [tab, extra] = await api.tabs.query({ active: true, lastFocusedWindow: true });
    if (extra || !tab?.active || tab.incognito || !Number.isInteger(tab.id) || !Number.isInteger(tab.windowId)
        || !publicUrl(tab.url) || !(await api.windows.get(tab.windowId))?.focused) return null;
    return tab;
  }

  async function witness(tab) {
    const results = await api.scripting.executeScript({
      target: { tabId: tab.id, frameIds: [0] }, func: () => location.href,
    });
    const [frame, extra] = results;
    return !extra && frame?.frameId === 0 && frame.result === tab.url && typeof frame.documentId === 'string'
      ? frame.documentId : null;
  }

  const sameTab = (next, session) => next && next.id === session.tabId && next.windowId === session.windowId
    && publicUrl(next.url)?.origin === session.origin;
  const live = session => current === session && !session.invalidated;

  function reply(session, outcome, url = null, listings = []) {
    if (!live(session)) return;
    const result = { version: 1, type: 'result', sequence: session.sequence, outcome, url, listings };
    if (new TextEncoder().encode(JSON.stringify(result)).length > FRAME_LIMIT) {
      end();
      return;
    }
    session.port.postMessage(result);
  }

  async function run(session, frame) {
    if (!live(session) || session.busy) return end();
    const action = readCommand(frame, ++session.sequence, session.origin);
    if (session.sequence === 2 && !session.navigated) return end();
    if (!action) return end();
    session.busy = true;
    try {
      const tab = await activeTab();
      if (!live(session) || !sameTab(tab, session) || tab.url !== session.url
          || await witness(tab) !== session.documentId || !live(session)) return end();
      const results = await api.scripting.executeScript({
        target: { tabId: session.tabId, documentIds: [session.documentId] },
        func: applyBrowserAction, args: [session.url, action],
      });
      const [frame, extra] = results;
      if (!live(session)) return;
      if (extra || frame?.frameId !== 0 || frame.documentId !== session.documentId) return end();
      const observed = frame.result;
      if (action.kind === 'observe') {
        const after = await activeTab();
        if (!sameTab(after, session) || after.url !== session.url
            || await witness(after) !== session.documentId || !live(session)) return end();
        if (!['ok', 'partial', 'unsupported'].includes(observed?.outcome)) return end();
        return reply(session, observed.outcome, session.url, observed.listings);
      }
      if (observed?.outcome === 'unsupported') return reply(session, 'unsupported', session.url);
      if (observed?.outcome !== 'ready') return end();
      session.navigating = true;
      // Follow the exact visible link without running site-owned click handlers.
      await api.tabs.update(session.tabId, { url: action.url });
      for (let attempt = 0; attempt < 30 && live(session); attempt++) {
        const next = await activeTab();
        if (!sameTab(next, session)) return end();
        if (next.url === action.url && next.status === 'complete') {
          const documentId = await witness(next);
          if (documentId && documentId !== session.documentId && live(session)) {
            session.navigated = true;
            session.documentId = documentId;
            session.url = next.url;
            return reply(session, 'ok', next.url);
          }
        }
        await delay(150);
      }
      reply(session, 'unknown');
      end();
    } catch {
      end();
    } finally {
      session.navigating = false;
      session.busy = false;
    }
  }

  async function attach(challenge) {
    if (!isChallenge(challenge) || current) return 'unavailable';
    const token = ++generation;
    try {
      const tab = await activeTab();
      if (!tab) return 'unavailable';
      const documentId = await witness(tab);
      const after = await activeTab();
      if (!documentId || token !== generation || !after || after.id !== tab.id
          || after.windowId !== tab.windowId || after.url !== tab.url) return 'unavailable';
      const origin = publicUrl(tab.url).origin;
      const port = api.runtime.connectNative(HOST_NAME);
      const session = { port, tabId: tab.id, windowId: tab.windowId, documentId, url: tab.url, origin, sequence: 0 };
      current = session;
      session.timer = setTimeout(() => { if (live(session)) end(); }, lifetime);
      port.onDisconnect.addListener(() => {
        if (current === session) {
          current = null;
          session.resolve?.("unavailable");
          clearTimeout(session.timer);
        }
      });
      const accepted = new Promise(resolve => { session.resolve = resolve; });
      port.onMessage.addListener(frame => {
        if (!live(session)) return;
        if (!session.attached) {
          if (!exactKeys(frame, ['version', 'type']) || frame.version !== 1 || frame.type !== 'attached') return end();
          session.attached = true;
          session.resolve('attached');
          return;
        }
        void run(session, frame);
      });
      port.postMessage({ version: 1, type: 'hello', challenge, origin, url: tab.url });
      return await accepted;
    } catch {
      if (token === generation) end();
      return 'unavailable';
    }
  }

  api.tabs.onRemoved.addListener(tabId => { if (current?.tabId === tabId) end(); });
  api.tabs.onActivated.addListener(({ tabId, windowId }) => {
    if (current?.windowId === windowId && current.tabId !== tabId) end();
  });
  api.windows.onFocusChanged.addListener(windowId => {
    if (current && current.windowId !== windowId) end();
  });
  api.tabs.onUpdated.addListener((tabId, change) => {
    if (current?.tabId !== tabId) return;
    if ((change.status === 'loading' || 'url' in change) && !current.navigating) end();
    if ('url' in change && publicUrl(change.url)?.origin !== current?.origin) end();
  });
  return { attach, end };
}

if (globalThis.chrome?.runtime?.onMessage && globalThis.chrome?.tabs) {
  const api = globalThis.chrome;
  const session = browserSession(api);
  api.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id !== api.runtime.id || sender.url !== api.runtime.getURL('browser-session.html') || sender.tab) return false;
    if (exactKeys(message, ['type']) && message.type === 'end') {
      session.end();
      respond({ state: 'ended' });
      return false;
    }
    if (!exactKeys(message, ['type', 'challenge']) || message.type !== 'attach') return false;
    session.attach(message.challenge).then(state => respond({ state }));
    return true;
  });
}
