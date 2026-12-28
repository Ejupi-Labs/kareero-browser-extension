const unavailable = () => ({
  outcome: 'UNAVAILABLE', operationToken: null, currentSlot: null, received: false, canSend: false, canCheck: false,
  canRetry: false, retryToken: null, priorReceived: false,
});

const outcomes = new Set([
  'EMPTY', 'UNCONFIRMED', 'COMMITTED', 'RECORDED_FOR_THIS_SEND', 'IDENTICAL_ALREADY_WAITING', 'OCCUPIED_DIFFERENT',
  'VERIFIED_EMPTY_NOT_COMMITTED', 'UNAVAILABLE', 'INVALID_INPUT', 'BUSY_REFUSED', 'STALE_PREVIEW', 'PREVIOUS_CHECK_REQUIRED', 'NOT_DISPATCHED', 'SUPPORT_UNAVAILABLE',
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
  return new Promise(resolve => {
    const {windowId} = message.capture.binding;
    const doc = popup.document;
    const serviceWorker = popup.navigator.serviceWorker;
    const port = api.runtime.connect({name: 'listing-delivery'});
    let lostFocus = false;
    let finished = false;
    const invalidate = () => {
      if (lostFocus) return;
      lostFocus = true;
      try { port.postMessage({action: 'popup-focus-lost'}); } catch { finish(null); }
    };
    const visibilityChanged = () => { if (doc.visibilityState !== 'visible') invalidate(); };
    // The challenge arrives at the WindowClient selected by the worker.
    // Reply only on the initiating port, while this is still the host's popup.
    async function onSample({data, source}) {
      if (data?.action !== 'sample-popup-focus' || data.windowId !== windowId ||
          source?.scriptURL !== api.runtime.getURL('listing-delivery-background.mjs')) return;
      let focused = false;
      try {
        const owner = await api.windows.getCurrent();
        focused = !lostFocus && owner.id === windowId &&
          api.extension.getViews({type: 'popup'}).includes(popup) &&
          doc.visibilityState === 'visible' && doc.hasFocus();
      } catch { /* Missing browser evidence withholds delivery. */ }
      if (!finished) {
        try { port.postMessage({sample: data.sample, focused}); } catch { finish(null); }
      }
    }

    function finish(reply) {
      if (finished) return;
      finished = true;
      popup.removeEventListener('blur', invalidate);
      popup.removeEventListener('pagehide', invalidate);
      doc.removeEventListener('visibilitychange', visibilityChanged);
      serviceWorker.removeEventListener('message', onSample);
      port.disconnect();
      resolve(state(reply));
    }
    port.onDisconnect.addListener(() => {
      void api.runtime.lastError;
      finish(null);
    });
    port.onMessage.addListener(finish);
    popup.addEventListener('blur', invalidate);
    popup.addEventListener('pagehide', invalidate);
    doc.addEventListener('visibilitychange', visibilityChanged);
    serviceWorker.addEventListener('message', onSample);
    try { port.postMessage(message); } catch { finish(null); }
  }).catch(unavailable);
}

export function createDeliveryClient(api, promiseReplies = false, popup = globalThis.window) {
  function request(action, fields = {}) {
    const message = { channel: 'listing-delivery', action, ...fields };
    if (promiseReplies) {
      return Promise.resolve().then(() => api.runtime.sendMessage(message)).then(state, unavailable);
    }
    if (action === 'send' || action === 'retry') {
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
