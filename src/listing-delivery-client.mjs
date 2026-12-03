const unavailable = () => ({
  outcome: 'UNAVAILABLE', operationToken: null, currentSlot: null, received: false, canSend: false, canCheck: false,
  canRetry: false, retryToken: null, priorReceived: false,
});

const outcomes = new Set([
  'EMPTY', 'UNCONFIRMED', 'COMMITTED', 'RECORDED_FOR_THIS_SEND', 'IDENTICAL_ALREADY_WAITING', 'OCCUPIED_DIFFERENT',
  'VERIFIED_EMPTY_NOT_COMMITTED', 'UNAVAILABLE', 'INVALID_INPUT', 'BUSY_REFUSED', 'STALE_PREVIEW', 'PREVIOUS_CHECK_REQUIRED', 'NOT_DISPATCHED',
]);

function state(reply) {
  if (!reply || !outcomes.has(reply.outcome) ||
      ![reply.received, reply.canSend, reply.canCheck, reply.canRetry, reply.priorReceived].every(value => typeof value === 'boolean')) return unavailable();
  const { operationToken, currentSlot: slot, retryToken } = reply;
  const token = value => typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);
  const states = ['MATCHING_CURRENT', 'EMPTY', 'OTHER', 'UNKNOWN'];
  if (slot !== null && (!slot || !states.includes(slot.state) ||
    (slot.state === 'UNKNOWN' ? slot.checkedAt !== null : typeof slot.checkedAt !== 'string'))) return unavailable();
  if ((reply.canCheck || reply.received ? !token(operationToken) : operationToken !== null) ||
      (reply.canRetry ? !token(retryToken) : retryToken !== null)) return unavailable();
  return {
    outcome: reply.outcome, received: reply.received, canSend: reply.canSend,
    canCheck: reply.canCheck, canRetry: reply.canRetry, operationToken, retryToken, priorReceived: reply.priorReceived,
    currentSlot: slot === null ? null : { state: slot.state, checkedAt: slot.checkedAt },
  };
}

// A port ties each focus query and the final reply to the document that sent
// this one approval, even when Chrome omits documentId on the popup sender.
function sendFromActionPopup(api, popup, message) {
  const {tabId, windowId} = message.capture.binding;
  return new Promise(resolve => {
    const port = api.runtime.connect({name: 'listing-delivery'});
    const doc = popup.document;
    let lostFocus = false;
    const invalidate = () => { lostFocus = true; };
    const visibilityChanged = () => { if (doc.visibilityState !== 'visible') invalidate(); };
    const focusChanged = id => { if (id !== windowId) invalidate(); };
    const tabChanged = info => { if (info.windowId === windowId && info.tabId !== tabId) invalidate(); };
    popup.addEventListener('blur', invalidate);
    popup.addEventListener('pagehide', invalidate);
    doc.addEventListener('visibilitychange', visibilityChanged);
    api.windows.onFocusChanged.addListener(focusChanged);
    api.tabs.onActivated.addListener(tabChanged);

    function finish(reply) {
      popup.removeEventListener('blur', invalidate);
      popup.removeEventListener('pagehide', invalidate);
      doc.removeEventListener('visibilitychange', visibilityChanged);
      api.windows.onFocusChanged.removeListener(focusChanged);
      api.tabs.onActivated.removeListener(tabChanged);
      resolve(state(reply));
    }
    port.onDisconnect.addListener(() => {
      void api.runtime.lastError;
      finish(null);
    });
    port.onMessage.addListener(reply => {
      if (reply?.action === 'sample-popup-focus') {
        let focused = false;
        try {
          focused = !lostFocus && reply.windowId === windowId &&
            api.extension.getViews({type: 'popup', windowId}).includes(popup) &&
            doc.visibilityState === 'visible' && doc.hasFocus();
        } catch { /* Missing browser evidence withholds delivery. */ }
        port.postMessage({sample: reply.sample, focused});
        return;
      }
      finish(reply);
      port.disconnect();
    });
    port.postMessage(message);
  }).catch(unavailable);
}

export function createDeliveryClient(api, promiseReplies = false, popup = globalThis.window) {
  function request(action, fields = {}) {
    const message = { channel: 'listing-delivery', action, ...fields };
    if (promiseReplies) {
      return Promise.resolve().then(() => api.runtime.sendMessage(message)).then(state, unavailable);
    }
    if ((action === 'send' || action === 'retry') && typeof api.runtime.connect === 'function') {
      return sendFromActionPopup(api, popup, message);
    }
    return new Promise(resolve => {
      try {
        api.runtime.sendMessage(message, reply => {
          resolve(api.runtime.lastError ? unavailable() : state(reply));
        });
      } catch { resolve(unavailable()); }
    });
  }
  return {
    load: () => request('load'),
    send: (capture, operationToken) => request('send', { capture, operationToken }),
    check: operationToken => request('check', { operationToken }),
    retry: (capture, retryToken) => request('retry', { capture, retryToken }),
  };
}
