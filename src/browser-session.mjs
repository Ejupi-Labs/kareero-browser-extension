import { observeLeverReceipt } from './browser-lever-receipt.mjs';
import { applyBrowserAction } from './browser-session-page.mjs';
import { exactKeys, FRAME_LIMIT, HOST_NAME, publicUrl, readCommand } from './browser-session-wire.mjs';
import { portalAttachment, portalCommand, checkedPortalReply, hostedSelectionMatches } from './browser-session-portal.mjs';
import { helloAddress, readerAttachment, readerCommand, readerResult, retainedAttachment, retainedCommand,
  retainedResult, retainedSelectionMatches } from './browser-configured-reader.mjs';
import { readConfiguredPage } from './browser-reader-page.mjs';
import { attachmentOwner } from './browser-session-attachment.mjs';
import { automaticReader } from './browser-automatic-reader.mjs';

export function browserSession(api, { delay = ms => new Promise(resolve => setTimeout(resolve, ms)), lifetime = 90_000 } = {}) {
  let current = null;
  let attaching = false;
  let generation = 0;
  function discardPortalDocument(session) {
    if (!session?.portalMounted) return;
    const scope = { sessionId: session.portal.id, grantRevision: session.portal.revision };
    void api.scripting.executeScript({
      target: { tabId: session.tabId, documentIds: [session.portalMounted] },
      world: 'ISOLATED',
      args: [scope],
      func: function discardPortalState(scope) {
        return globalThis.__kareeroPortalDocument?.(scope, { kind: 'file_discard' });
      },
    }).catch(() => { /* The document's isolated world has already gone away. */ });
  }

  function end(origin = current) {
    if (origin !== current) return;
    generation++;
    attaching = false;
    const active = current;
    current = null;
    if (active) {
      clearTimeout(active.timer);
      clearTimeout(active.focusTimer);
      active.receipt?.watch.close();
      discardPortalDocument(active);
      active.resolve?.("unavailable");
      try { active.port.disconnect(); } catch { /* The native port already closed. */ }
    }
  }

  async function activeTab() {
    const [tab, extra] = await api.tabs.query({ active: true, lastFocusedWindow: true });
    if (extra || !tab?.active || tab.incognito || !Number.isInteger(tab.id) || !Number.isInteger(tab.windowId)
        || !helloAddress(tab.url) || !(await api.windows.get(tab.windowId))?.focused) return null;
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
    && (session.reader || session.retained || session.portal?.hosted ? helloAddress(next.url) : publicUrl(next.url))?.origin === session.origin;
  const live = session => current === session && !session.invalidated;

  async function currentDocument(session) {
    const tab = await activeTab();
    return live(session) && sameTab(tab, session) && tab.url === session.url
      && await witness(tab) === session.documentId && live(session);
  }

  async function awaitHostedDocument(session, deadline) {
    while (live(session) && Date.now() < deadline) {
      if (await currentDocument(session)) return Date.now() < deadline;
      if (live(session)) await delay(100);
    }
    return false;
  }

  async function witnessedFocus(session, target) {
    const [frame, extra] = await api.scripting.executeScript({ target, func: function applicationPageFocused() {
      return document.visibilityState === 'visible' && document.hasFocus();
    } });
    if (extra || frame?.frameId !== 0 || frame.documentId !== session.documentId
        || !live(session) || typeof frame.result !== 'boolean') return null;
    return frame.result;
  }

  async function awaitPortalFocus(session, target, deadline) {
    for (let attempt = 0; attempt < 20 && Date.now() < deadline; attempt++) {
      if (!await currentDocument(session)) return false;
      const focused = await witnessedFocus(session, target);
      if (focused === null) return false;
      if (focused) return Date.now() < deadline;
      await delay(50);
    }
    return false;
  }

  async function runPortal(session, frame) {
    if (!live(session) || session.busy) return end(session);
    const parsed = portalCommand(frame, session.portal, session.url, session.origin);
    if (!parsed) return end(session);
    const { action, deadline } = parsed;
    let receiptWatch;
    session.portal.next++;
    session.busy = true;
    try {
      if (!await awaitHostedDocument(session, deadline)) return end(session);
      const target = { tabId: session.tabId, documentIds: [session.documentId] };
      const isBound = results => results.length === 1 && results[0].frameId === 0
        && results[0].documentId === session.documentId;
      let result;
      if (session.portalMounted !== session.documentId) {
        if (!await awaitPortalFocus(session, target, deadline)) return end(session);
        const mounted = await api.scripting.executeScript({ target, world: 'ISOLATED', files: ['browser-portal-isolated.js'] });
        if (!isBound(mounted) || !await currentDocument(session) || Date.now() >= deadline) return end(session);
        session.portalMounted = session.documentId;
      }
      if (session.verifyReceipt && action.kind === 'form' && action.command.kind === 'submit'
          && await api.permissions?.contains({ permissions: ['webRequest'] }).catch(() => false)) {
        receiptWatch = observeLeverReceipt(api, { tabId: session.tabId, documentId: session.documentId,
          origin: session.origin, destination: action.route.destination, pageUrl: session.url, deadline }, () => live(session));
        if (receiptWatch) session.receipt = { watch: receiptWatch, actionId: frame.actionId };
      }
      if (!live(session) || Date.now() >= deadline) return end(session);
      const scope = { sessionId: session.portal.id, grantRevision: session.portal.revision, actionId: frame.actionId,
        url: session.url, deadline, observeReceipt: !!receiptWatch };
      try {
        const processed = await api.scripting.executeScript({ target, world: 'ISOLATED',
          func: (scope, action) => globalThis.__kareeroPortalDocument?.(scope, action), args: [scope, action] });
        if (!isBound(processed)) return end(session);
        result = processed[0].result;
      } catch {
        // A form can replace its document before Chrome returns the injected function result.
        // Only the exact confirmation followed by passive receipt evidence can settle it.
        if (!receiptWatch) return end(session);
        result = { outcome: 'uncertain' };
      }
      if (!live(session) || Date.now() >= deadline) return end(session);
      if (receiptWatch && result?.outcome === 'uncertain') {
        result = await receiptWatch.settled ?? result;
        // The watch can settle the old document's action but never grants another command.
        session.portal.finished = true;
      } else if (!await currentDocument(session)) return end(session);
      const reply = checkedPortalReply(frame, session.portal, result);
      if (!reply || !live(session) || Date.now() >= deadline
          || new TextEncoder().encode(JSON.stringify(reply)).length > FRAME_LIMIT) return end(session);
      session.port.postMessage(reply);
    } catch { end(session); }
    finally {
      session.busy = false;
      receiptWatch?.close();
      session.receipt = null;
    }
  }

  function reply(session, outcome, url = null, listings = []) {
    if (!live(session)) return;
    const result = { version: 1, type: 'result', sequence: session.sequence, outcome, url, listings };
    if (new TextEncoder().encode(JSON.stringify(result)).length > FRAME_LIMIT) {
      end();
      return;
    }
    session.port.postMessage(result);
  }

  async function runReader(session, frame) {
    if (!live(session)) return;
    if (session.sequence !== 0 || !readerCommand(frame, session.reader)) return end();
    const stop = () => { if (live(session)) end(); };
    session.sequence = 1;
    const deadline = Date.now() + 10_000;
    const target = { tabId: session.tabId, documentIds: [session.documentId] };
    try {
      if (!await awaitPortalFocus(session, target, deadline)) return stop();
      const { mode, rule } = session.reader.source;
      const args = session.reader.offerRules ? [session.url, mode, rule, true] : [session.url, mode, rule];
      const [observed, extra] = await api.scripting.executeScript({ target, world: 'ISOLATED',
        func: readConfiguredPage, args });
      if (extra || observed?.frameId !== 0 || observed.documentId !== session.documentId
          || !await currentDocument(session) || Date.now() >= deadline) return stop();
      const reply = readerResult(observed.result, session.reader, session.url);
      if (!reply) return stop();
      const frameBytes = () => new TextEncoder().encode(JSON.stringify(reply)).length;
      if (reply.ruleOptions?.length && frameBytes() > FRAME_LIMIT) reply.ruleOptions = [];
      if (frameBytes() > FRAME_LIMIT) return stop();
      session.port.postMessage(reply);
    } catch { stop(); }
  }

  async function runRetainedReader(session, frame) {
    if (!live(session)) return;
    if (session.sequence !== 0 || !retainedCommand(frame, session.retained)) return end();
    session.sequence = 1;
    const stop = () => { if (live(session)) end(); };
    const deadline = Date.now() + 10_000;
    const target = { tabId: session.tabId, documentIds: [session.documentId] };
    try {
      if (!await awaitPortalFocus(session, target, deadline) || !live(session)) return stop();
      const [observed, extra] = await api.scripting.executeScript({ target, world: 'ISOLATED',
        func: readConfiguredPage, args: [session.url, 'detail', null, false, true] });
      if (extra || observed?.frameId !== 0 || observed.documentId !== session.documentId
          || !await retainedSelectionMatches(session.retained, session.url)
          || !await currentDocument(session) || Date.now() >= deadline) return stop();
      const reply = retainedResult(observed.result, session.retained, session.url);
      if (!reply || new TextEncoder().encode(JSON.stringify(reply)).length > FRAME_LIMIT) return stop();
      session.port.postMessage(reply);
    } catch { stop(); }
  }

  async function run(session, frame) {
    if (!live(session) || session.busy) return end(session);
    const action = readCommand(frame, ++session.sequence, session.origin);
    if (session.sequence === 2 && !session.navigated) return end(session);
    if (!action) return end(session);
    session.busy = true;
    try {
      const tab = await activeTab();
      if (!live(session) || !sameTab(tab, session) || tab.url !== session.url
          || await witness(tab) !== session.documentId || !live(session)) return end(session);
      const results = await api.scripting.executeScript({
        target: { tabId: session.tabId, documentIds: [session.documentId] },
        func: applyBrowserAction, args: [session.url, action],
      });
      const [frame, extra] = results;
      if (!live(session)) return;
      if (extra || frame?.frameId !== 0 || frame.documentId !== session.documentId) return end(session);
      const observed = frame.result;
      if (action.kind === 'observe') {
        const after = await activeTab();
        if (!sameTab(after, session) || after.url !== session.url
            || await witness(after) !== session.documentId || !live(session)) return end(session);
        if (!['ok', 'partial', 'unsupported'].includes(observed?.outcome)) return end(session);
        return reply(session, observed.outcome, session.url, observed.listings);
      }
      if (observed?.outcome === 'unsupported') return reply(session, 'unsupported', session.url);
      if (observed?.outcome !== 'ready') return end(session);
      session.navigating = true;
      // Follow the exact visible link without running site-owned click handlers.
      await api.tabs.update(session.tabId, { url: action.url });
      for (let attempt = 0; attempt < 30 && live(session); attempt++) {
        const next = await activeTab();
        if (!sameTab(next, session)) return end(session);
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
      end(session);
    } catch {
      end(session);
    } finally {
      session.navigating = false;
      session.busy = false;
    }
  }

  function runBound(session, frame) {
    if (session.retained) void runRetainedReader(session, frame);
    else if (session.reader) void runReader(session, frame);
    else if (session.portal) void runPortal(session, frame);
    else void run(session, frame);
  }

  // Only the attested popup may account for a temporarily unfocused host
  // window. Its proof is consumed when the actual document is bound.
  async function attachmentTab(proof) {
    if (!proof) return activeTab();
    if (!proof.valid() || !await proof.recheck() || !proof.valid()) return null;
    return { id: proof.tabId, windowId: proof.windowId, url: proof.url };
  }

  async function waitForTabFocus(session) {
    const until = performance.now() + 5000;
    session.focusTimer = setTimeout(() => { if (live(session)) end(); }, 5000);
    try {
      while (live(session) && performance.now() < until) {
        const owner = await api.windows.get(session.windowId);
        if (!live(session) || !owner || performance.now() >= until) return false;
        if (owner.focused) {
          if (!await currentDocument(session) || performance.now() >= until) return false;
          const focused = await witnessedFocus(session, { tabId: session.tabId, documentIds: [session.documentId] });
          if (focused === null) return false;
          if (focused) return performance.now() < until;
        }
        await delay(50);
      }
      return false;
    } finally { clearTimeout(session.focusTimer); }
  }

  async function bindAuthorizedDocument(session) {
    try {
      if ((session.retained && !await retainedSelectionMatches(session.retained, session.url))
          || (session.portal?.hosted && !await hostedSelectionMatches(session.portal, session.url))) {
        if (live(session)) end();
        return;
      }
      const tab = await attachmentTab(session.proof);
      if (!live(session)) return;
      if (!sameTab(tab, session) || tab.url !== session.url) return end();
      const documentId = await witness(tab);
      if (!live(session)) return;
      const after = await attachmentTab(session.proof);
      if (!live(session)) return;
      if (!documentId || !sameTab(after, session) || after.url !== session.url) return end();
      session.documentId = documentId;
      const state = session.reader || session.retained ? 'reader_attached' : session.portal ? 'portal_attached' : 'attached';
      if (session.proof) {
        if (!session.proof.valid() || !session.proof.commit()) return end();
        session.proof = null;
        // Let the popup return focus to the tab. Stay in binding so the
        // existing one-frame queue cannot execute under toolbar authority.
        session.resolve(state);
        const ready = await waitForTabFocus(session);
        if (!live(session)) return;
        if (!ready) return end();
      } else session.resolve(state);
      session.attached = true;
      if (session.pending.length) runBound(session, session.pending.pop());
    } catch { if (live(session)) end(); }
  }

  async function attach(verifyReceipt = false, proof) {
    if (current || attaching) return 'unavailable';
    attaching = true;
    const token = ++generation;
    try {
      const tab = await attachmentTab(proof);
      if (!tab || token !== generation || (proof && !proof.valid())) return 'unavailable';
      const address = helloAddress(tab.url);
      const origin = address.origin;
      const port = api.runtime.connectNative(HOST_NAME);
      const session = { port, proof, tabId: tab.id, windowId: tab.windowId, url: tab.url, origin, sequence: 0, pending: [], verifyReceipt };
      current = session;
      session.timer = setTimeout(() => { if (live(session)) end(); }, lifetime);
      port.onDisconnect.addListener(() => {
        if (current === session) {
          current = null;
          discardPortalDocument(session);
          session.receipt?.watch.close();
          session.resolve?.("unavailable");
          clearTimeout(session.timer);
          clearTimeout(session.focusTimer);
        }
      });
      const accepted = new Promise(resolve => { session.resolve = resolve; });
      port.onMessage.addListener(frame => {
        if (!live(session)) return;
        if (session.attached) return runBound(session, frame);
        if (session.binding) {
          if (session.pending.length) return end();
          session.pending.push(frame);
        } else {
          session.reader = readerAttachment(frame, session.url);
          session.retained = retainedAttachment(frame, address.href);
          session.portal = portalAttachment(frame);
          if (!session.reader && !session.retained && (session.url !== address.href && !session.portal?.hosted
              || (!session.portal && (!exactKeys(frame, ['version', 'type'])
                || frame.version !== 1 || frame.type !== 'attached')))) return end();
          session.binding = true;
          void bindAuthorizedDocument(session);
        }
      });
      port.postMessage({ version: 1, type: 'hello', origin, url: address.href });
      return await accepted;
    } catch {
      if (token === generation) end();
      return 'unavailable';
    } finally { if (token === generation) attaching = false; }
  }

  const retireTab = tabId => { if (current?.tabId === tabId) end(); };
  api.tabs.onRemoved.addListener(retireTab);
  api.tabs.onDetached.addListener(retireTab);
  api.tabs.onReplaced.addListener((_added, removed) => retireTab(removed));
  api.tabs.onActivated.addListener(({ tabId, windowId }) => {
    if (current?.windowId === windowId && current.tabId !== tabId) end();
  });
  api.windows.onFocusChanged.addListener(windowId => {
    // Chrome reports WINDOW_ID_NONE when the user returns to the desktop.
    if (current && current.windowId !== windowId
        && !(current.portal?.hosted && windowId === (api.windows.WINDOW_ID_NONE ?? -1))) end();
  });
  api.tabs.onUpdated.addListener((tabId, change) => {
    if (current?.tabId !== tabId) return;
    if (current.receipt?.watch.changedTab(change)) return;
    if ((change.status === 'loading' || 'url' in change) && !current.navigating) end();
    if ('url' in change && publicUrl(change.url)?.origin !== current?.origin) end();
  });
  function markNavigation(message, sender) {
    if (!current?.receipt || !exactKeys(message, ['type', 'sessionId', 'grantRevision', 'actionId', 'observedAt'])
        || message.sessionId !== current.portal.id || message.grantRevision !== current.portal.revision
        || message.actionId !== current.receipt.actionId || sender.tab?.id !== current.tabId
        || sender.frameId !== 0 || sender.documentId !== current.documentId || sender.url !== current.url) return false;
    return current.receipt.watch.activate(message.observedAt);
  }
  return { attach, end, markNavigation, isOpen: () => current !== null || attaching };
}

if (globalThis.chrome?.runtime?.onMessage && globalThis.chrome?.tabs) {
  const api = globalThis.chrome;
  const session = browserSession(api);
  const automatic = automaticReader(api);
  const attachment = attachmentOwner(api, session, () => automatic.isOpen());
  const popup = api.runtime.getURL('browser-session.html');
  api.runtime.onConnect.addListener(port => {
    if (port.name === 'attach_chosen_tab') {
      attachment.observe(port, popup);
      return;
    }
    if (port.name === 'approved_read_open') {
      automatic.observeOpen(port, popup, () => session.isOpen() || attachment.isOpen());
      return;
    }
    if (port.name !== 'approved_read_decision') return;
    const { sender } = port;
    if (sender?.id !== api.runtime.id || sender.url !== popup || sender.tab) {
      port.disconnect();
      return;
    }
    automatic.observeDecision(port);
  });
  api.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id === api.runtime.id && message?.type === 'hosted_application_navigation') {
      respond(session.markNavigation(message, sender));
      return false;
    }
    if (sender.id !== api.runtime.id || sender.url !== popup || sender.tab) return false;
    if (exactKeys(message, ['type']) && message.type === 'approved_read_recovery') {
      if (sender.tab !== undefined || (sender.frameId !== undefined && sender.frameId !== 0)
          || (sender.origin !== undefined && sender.origin !== 'chrome-extension://' + api.runtime.id)) return false;
      const { state } = automatic.recovery();
      const occupied = attachment.isOpen() || session.isOpen() || automatic.isOpen();
      respond({ state: state === 'none' && occupied ? 'in_use' : state });
      return false;
    }
    if (exactKeys(message, ['type']) && message.type === 'end') {
      attachment.end();
      session.end();
      automatic.end();
      respond({ state: 'ended' });
      return false;
    }
    if (exactKeys(message, ['type', 'readId', 'granted']) && message.type === 'approve_read_origin'
        && typeof message.granted === 'boolean') {
      automatic.approve(message.readId, message.granted).then(respond);
      return true;
    }
    return false;
  });
}
