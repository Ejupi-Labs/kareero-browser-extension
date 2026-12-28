import { helloAddress } from './browser-configured-reader.mjs';
import { hostedApplicationRoute } from './browser-hosted-application.mjs';
import { exactKeys } from './browser-session-wire.mjs';

const browserId = value => Number.isSafeInteger(value) && value >= 0;
const successes = ['attached', 'reader_attached', 'portal_attached'];

// Both sides derive this public description from their own chosen-tab samples.
export function receiptOffer(url) {
  const page = helloAddress(url);
  const route = page && hostedApplicationRoute({
    adapter: 'lever_hosted', title: 'Lever', pageUrl: url, destination: page.href,
  });
  if (!route) return null;
  const [, employer, postingId] = route.path.split('/');
  return { state: 'receipt_offer', origin: route.origin, employer, postingId };
}

export function attachmentOwner(api, session, blocked, { windowClients = globalThis.clients } = {}) {
  let pending = null;

  function observe(port, popupUrl) {
    const { sender } = port;
    const disconnect = () => { try { port.disconnect(); } catch { /* Already closed. */ } };
    if (pending || blocked() || session.isOpen() || port.name !== 'attach_chosen_tab' ||
        sender?.id !== api.runtime.id || sender.url !== popupUrl || sender.tab !== undefined ||
        (sender.frameId !== undefined && sender.frameId !== 0) ||
        (sender.origin !== undefined && sender.origin !== 'chrome-extension://' + api.runtime.id)) return disconnect();

    const listeners = [];
    let stage = 'choose', scope, url, clientId, sample, timer;
    let deadline = performance.now() + 5000;
    pending = cancel;

    function watch(event, listener) {
      event.addListener(listener);
      listeners.push(() => event.removeListener(listener));
    }

    function live() {
      return pending === cancel && performance.now() < deadline && !blocked()
        && (stage === 'binding' || !session.isOpen());
    }

    function finish(state) {
      if (pending !== cancel) return;
      pending = null;
      clearTimeout(timer);
      for (const remove of listeners) {
        try { remove(); } catch { /* Endpoint retired. */ }
      }
      if (stage === 'binding') session.end();
      if (state) {
        try { port.postMessage({ state }); } catch { /* The popup left. */ }
      }
      disconnect();
    }

    function cancel() {
      finish(stage === 'committed' ? null : 'unavailable');
    }

    function arm() {
      clearTimeout(timer);
      timer = setTimeout(cancel, Math.max(0, deadline - performance.now()));
    }

    function shortDeadline(expiresAt) {
      if (!Number.isSafeInteger(expiresAt)) return false;
      deadline = Math.min(deadline, performance.now() + 5000, expiresAt - performance.timeOrigin);
      if (!live()) return false;
      arm();
      return true;
    }

    // The full address never crosses the popup port. A focused toolbar can
    // leave its normal hosting window reporting focused=false during this proof.
    async function inspect(checkPermission) {
      if (!live()) return null;
      if (checkPermission) {
        const granted = await api.permissions.contains({ permissions: ['webRequest'] });
        if (!live() || granted !== true) return null;
      }
      const { windowId, tabId } = scope;
      const host = await api.windows.getLastFocused();
      if (!live() || host?.id !== windowId || host.type !== 'normal' || host.incognito !== false
          || typeof host.focused !== 'boolean') return null;
      const tabs = await api.tabs.query({ active: true, windowId });
      if (!live() || !Array.isArray(tabs) || tabs.length !== 1) return null;
      const [tab] = tabs;
      if (tab?.id !== tabId || tab.windowId !== windowId || tab.active !== true || tab.incognito !== false
          || tab.status === 'loading' || tab.pendingUrl || tab.discarded || !helloAddress(tab.url)
          || (url !== undefined && url !== tab.url)) return null;
      url = tab.url;
      const clients = await windowClients.matchAll({ type: 'window', includeUncontrolled: true });
      if (!live() || !Array.isArray(clients)) return null;
      const popups = clients.filter(client => client?.url === popupUrl);
      const [popup] = popups;
      if (popups.length !== 1 || typeof popup.id !== 'string' || !popup.id || popup.id.length > 128 ||
          (clientId !== undefined && clientId !== popup.id) || popup.focused !== true ||
          popup.visibilityState !== 'visible' || typeof popup.postMessage !== 'function' ||
          (popup.frameType !== undefined && popup.frameType !== 'top-level')) return null;
      clientId = popup.id;
      return popup;
    }

    async function challenge(granted) {
      stage = 'sampling';
      const popup = await inspect(granted);
      if (!popup || !live()) return cancel();
      sample = crypto.randomUUID();
      stage = granted ? 'confirm-grant' : 'confirm-choice';
      popup.postMessage({ type: 'check_attachment_popup', sample, windowId: scope.windowId, tabId: scope.tabId });
    }

    async function confirm(granted) {
      stage = 'confirming';
      if (!await inspect(granted) || !live()) return cancel();
      if (scope.receipt && !granted) {
        const offer = receiptOffer(url);
        if (!offer) return finish('ineligible');
        stage = 'offer';
        deadline = performance.now() + 45_000;
        arm();
        port.postMessage(offer);
        return;
      }

      stage = 'binding';
      const valid = () => stage === 'binding' && live();
      const proof = {
        tabId: scope.tabId, windowId: scope.windowId, url, valid,
        async recheck() {
          try { return valid() && !!await inspect(granted) && valid(); }
          catch { return false; }
        },
        commit() {
          if (!valid()) return false;
          // The document-bound session now owns its lifetime. Keep the slot
          // reserved through the final reply but never cancel that session.
          stage = 'committed';
          return true;
        },
      };
      const state = await session.attach(granted, proof);
      finish(stage === 'committed' && successes.includes(state) ? state : 'unavailable');
    }

    function message(value) {
      if (!live()) return cancel();
      if (stage === 'choose' && exactKeys(value, ['type', 'windowId', 'tabId', 'receipt', 'expiresAt'])
          && value.type === 'choose_tab' && browserId(value.windowId) && browserId(value.tabId)
          && typeof value.receipt === 'boolean' && shortDeadline(value.expiresAt)) {
        scope = { windowId: value.windowId, tabId: value.tabId, receipt: value.receipt };
        if (scope.receipt) {
          watch(api.permissions.onRemoved, change => {
            if (change.permissions?.includes('webRequest')) cancel();
          });
        }
        void challenge(false).catch(cancel);
      } else if ((stage === 'confirm-choice' || stage === 'confirm-grant')
          && exactKeys(value, ['type', 'sample', 'focused']) && value.type === 'attachment_popup_checked'
          && value.sample === sample && value.focused === true) {
        void confirm(stage === 'confirm-grant').catch(cancel);
      } else if (stage === 'offer' && exactKeys(value, ['type']) && value.type === 'request_receipt') {
        stage = 'prompt';
      } else if (stage === 'prompt' && exactKeys(value, ['type', 'expiresAt'])
          && value.type === 'receipt_granted' && shortDeadline(value.expiresAt)) {
        void challenge(true).catch(cancel);
      } else cancel();
    }

    const changed = id => { if (!scope || scope.tabId === id) cancel(); };
    try {
      watch(port.onDisconnect, () => finish(null));
      watch(port.onMessage, value => { try { message(value); } catch { cancel(); } });
      watch(api.tabs.onActivated, info => { if (!scope || info.windowId === scope.windowId) cancel(); });
      watch(api.tabs.onRemoved, changed);
      watch(api.tabs.onDetached, changed);
      watch(api.tabs.onReplaced, (added, removed) => { changed(removed); changed(added); });
      watch(api.tabs.onUpdated, (id, change) => {
        if (change.status === 'loading' || 'url' in change || change.discarded) changed(id);
      });
      watch(api.windows.onRemoved, id => { if (!scope || id === scope.windowId) cancel(); });
      watch(api.windows.onFocusChanged, id => {
        if (stage === 'prompt' && id === (api.windows.WINDOW_ID_NONE ?? -1)) return;
        if (!scope || id !== scope.windowId) cancel();
      });
      arm();
    } catch { cancel(); }
  }

  return { observe, isOpen: () => pending !== null, end: () => pending?.() };
}
