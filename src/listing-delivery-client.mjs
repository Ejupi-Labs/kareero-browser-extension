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

export function createDeliveryClient(api, promiseReplies = false) {
  function request(action, fields = {}) {
    const message = { channel: 'listing-delivery', action, ...fields };
    if (promiseReplies) {
      return Promise.resolve().then(() => api.runtime.sendMessage(message)).then(state, unavailable);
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
