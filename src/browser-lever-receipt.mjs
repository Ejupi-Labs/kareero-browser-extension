export function leverApplicationId(value) {
  return typeof value === 'string' && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/iu.test(value);
}

function redirectReference(event) {
  if (event.fromCache !== false || typeof event.ip !== 'string' || !/^[a-f0-9:.]{3,45}$/iu.test(event.ip) || !/[.:]/u.test(event.ip)
      || ![302, 303].includes(event.statusCode) || typeof event.statusLine !== 'string'
      || !new RegExp('^HTTP/[123](?:\\.\\d)? ' + event.statusCode + '(?: |$)', 'u').test(event.statusLine)
      || /internal|synthetic/iu.test(event.statusLine) || typeof event.redirectUrl !== 'string'
      || event.redirectUrl.length > 2048) return null;
  try {
    const target = new URL(event.redirectUrl);
    const identifiers = target.searchParams.getAll('LeverAppId');
    if (target.protocol !== 'https:' || target.href !== event.redirectUrl || target.username || target.password
        || identifiers.length !== 1 || !leverApplicationId(identifiers[0])) return null;
    return identifiers[0];
  } catch { return null; }
}

export function observeLeverReceipt(api, binding, live) {
  const request = api.webRequest;
  if (!request) return null;
  const filter = { types: ['main_frame'], tabId: binding.tabId,
    urls: [new URL(binding.destination).origin + new URL(binding.destination).pathname + '*'] };
  const stillLive = () => live() && Date.now() < binding.deadline;
  let activationAt = null;
  const watchStartedAt = Date.now();
  let requestId = null;
  let requestAt = null;
  let sent = false;
  let result = null;
  let redirectUrl = null;
  let closed = false;
  let done;
  let timer;
  const settled = new Promise(resolve => { done = resolve; });

  function matches(event) {
    return event.tabId === binding.tabId && event.type === 'main_frame' && event.frameId === 0
      && (event.documentId === undefined || event.documentId === binding.documentId)
      && event.initiator === binding.origin
      && event.url === binding.destination && event.method === 'POST'
      && Number.isFinite(event.timeStamp) && event.timeStamp >= watchStartedAt && event.timeStamp < binding.deadline;
  }
  function before(event) {
    if (!stillLive() || !matches(event)) return;
    if (requestId !== null || typeof event.requestId !== 'string' || !event.requestId) return close();
    requestId = event.requestId;
    requestAt = event.timeStamp;
    if (activationAt !== null && requestAt < activationAt) close();
  }
  function beforeSend(event) {
    if (requestId === null || event.requestId !== requestId) return;
    if (sent || !stillLive() || !matches(event)) return close();
    sent = true;
  }
  function redirected(event) {
    if (requestId === null || event.requestId !== requestId) return;
    if (!sent || !stillLive() || !matches(event) || result) return close();
    const providerReference = redirectReference(event);
    if (!providerReference) return close();
    redirectUrl = event.redirectUrl;
    result = { outcome: 'confirmed', evidenceKind: 'lever_application_redirect', providerReference };
    finishObserved();
  }
  function finishObserved() {
    if (!result || activationAt === null || requestAt < activationAt || !stillLive()) return;
    clearTimeout(timer);
    timer = setTimeout(() => close(stillLive() ? result : null), Math.min(100, binding.deadline - Date.now()));
  }
  function changedTab(change) {
    if (typeof change.url === 'string' && change.url !== binding.pageUrl && change.url !== redirectUrl) return false;
    return !closed;
  }
  function permissionRemoved(change) {
    if (change.permissions?.includes('webRequest') || change.origins?.some(value => binding.origin + '/*' === value)) close();
  }
  const listeners = [[request.onBeforeRequest, before], [request.onBeforeSendHeaders, beforeSend], [request.onBeforeRedirect, redirected]];
  function close(value = null) {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    for (const [event, listener] of listeners) event?.removeListener(listener);
    api.permissions?.onRemoved?.removeListener(permissionRemoved);
    redirectUrl = null;
    result = null;
    done(value);
  }
  try {
    for (const [event, listener] of listeners) event.addListener(listener, filter);
    api.permissions?.onRemoved?.addListener(permissionRemoved);
  } catch { close(); return null; }
  timer = setTimeout(close, Math.max(0, Math.min(5_000, binding.deadline - Date.now())));
  return {
    settled, close, changedTab,
    activate(observedAt) {
      if (closed || !stillLive()) return false;
      if (activationAt !== null || !Number.isSafeInteger(observedAt) || observedAt < watchStartedAt
          || observedAt > Date.now() || (requestAt !== null && requestAt < observedAt)) {
        close();
        return false;
      }
      activationAt = observedAt;
      finishObserved();
      return true;
    },
  };
}
