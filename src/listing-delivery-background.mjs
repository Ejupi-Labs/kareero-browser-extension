import { extractListing } from './listing.mjs';
import { canonicalListing, decodeReply, digestValue, exactObject, HOST_NAME, listingDigest, uuid } from './listing-delivery-protocol.mjs';

const STORAGE_KEY = 'listingDelivery';
const DAY = 24 * 60 * 60 * 1000;

function validRecord(record) {
  if (!exactObject(record, ['version', 'operationId', 'payloadSha256', 'attemptExchangeId', 'approvedAt', 'receipt', 'initialRefused'], ['priorReceipt', 'prepared']) ||
    record.version !== 1 || !uuid(record.operationId) || !digestValue(record.payloadSha256) ||
    !uuid(record.attemptExchangeId) || record.operationId === record.attemptExchangeId ||
    !Number.isSafeInteger(record.approvedAt) || record.approvedAt < 0 ||
    typeof record.initialRefused !== 'boolean' ||
    (Object.hasOwn(record, 'prepared') && typeof record.prepared !== 'boolean') ||
    ((record.initialRefused || record.prepared) && record.receipt !== null) ||
    (record.initialRefused && record.prepared)) return false;
  const prior = record.priorReceipt;
  if (Object.hasOwn(record, 'priorReceipt') && prior !== null &&
    (!exactObject(prior, ['operationId', 'payloadSha256', 'commitReceiptId', 'committedExchangeId']) ||
      !digestValue(prior.payloadSha256) || ![prior.operationId, prior.commitReceiptId, prior.committedExchangeId].every(uuid) ||
      new Set([prior.operationId, prior.commitReceiptId, prior.committedExchangeId, record.operationId, record.attemptExchangeId]).size !== 5)) return false;
  const receipt = record.receipt;
  return receipt === null || (exactObject(receipt, ['commitReceiptId', 'committedExchangeId']) &&
    uuid(receipt.commitReceiptId) && receipt.commitReceiptId !== record.operationId &&
    receipt.commitReceiptId !== record.attemptExchangeId && receipt.committedExchangeId === record.attemptExchangeId);
}

function sameStoredAttempt(record, expected) {
  return !!record && !!expected && record.operationId === expected.operationId &&
    record.payloadSha256 === expected.payloadSha256 && record.attemptExchangeId === expected.attemptExchangeId &&
    record.approvedAt === expected.approvedAt;
}

function validBinding(binding) {
  return exactObject(binding, ['tabId', 'windowId', 'documentId']) &&
    [binding.tabId, binding.windowId].every(value => Number.isSafeInteger(value) && value >= 0) &&
    typeof binding.documentId === 'string' && binding.documentId.length > 0 && binding.documentId.length <= 256;
}

function comparableCapture(capture) {
  if (!exactObject(capture, ['observation', 'binding']) || !validBinding(capture.binding)) return null;
  const binding = capture.binding;
  const listing = canonicalListing(capture.observation);
  return listing ? { ...listing, binding } : null;
}

function captureInvalidationEvents(api, binding, invalidate, firefox) {
  const bindings = [
    [api.tabs?.onActivated, ({ tabId, windowId }) => {
      if (windowId === binding.windowId && tabId !== binding.tabId) invalidate();
    }],
    [api.windows?.onFocusChanged, windowId => {
      if (windowId !== binding.windowId) invalidate();
    }],
  ];
  if (firefox) bindings.push(
    [api.permissions?.onRemoved, invalidate],
    [api.tabs?.onRemoved, tabId => { if (tabId === binding.tabId) invalidate(); }],
    [api.tabs?.onUpdated, (tabId, change) => {
      if (tabId === binding.tabId && (change?.status === 'loading' || 'url' in (change ?? {}))) invalidate();
    }],
  );
  return bindings;
}

function firefoxApprovalLifetime(api, binding) {
  const lifetime = new AbortController();
  const listening = [];
  function dispose() {
    for (const [event, listener] of listening.splice(0)) {
      try { event.removeListener(listener); } catch { /* Continue retiring the other witnesses. */ }
    }
  }
  function invalidate() {
    lifetime.abort();
    dispose();
  }
  const bindings = captureInvalidationEvents(api, binding, invalidate, true);
  try {
    if (bindings.some(([event]) => typeof event?.addListener !== 'function' || typeof event.removeListener !== 'function')) {
      invalidate();
    } else {
      for (const [event, listener] of bindings) {
        if (lifetime.signal.aborted) break;
        listening.push([event, listener]);
        event.addListener(listener);
      }
    }
  } catch { invalidate(); }
  return { signal: lifetime.signal, dispose };
}

export async function captureIsCurrent(api, { binding, payload, bytes }, signal, firefoxPermission = null, popupFocus = null) {
  let invalidated = !!signal?.aborted;
  const bindings = captureInvalidationEvents(api, binding, () => { invalidated = true; }, firefoxPermission);
  if (invalidated || typeof api.windows?.get !== 'function' ||
      bindings.some(([event]) => typeof event?.addListener !== 'function' ||
      typeof event.removeListener !== 'function')) return false;
  const listening = [];
  function stopListening() {
    for (const [event, listener] of listening.splice(0)) event.removeListener(listener);
  }
  function abort() {
    invalidated = true;
    stopListening();
  }
  const activeMatches = async () => {
    if (invalidated) return false;
    const tabs = await api.tabs.query({ active: true, lastFocusedWindow: true });
    const t = Array.isArray(tabs) && tabs.length === 1 ? tabs[0] : null;
    if (invalidated || t?.active !== true || t.id !== binding.tabId || t.windowId !== binding.windowId || t.url !== payload.source.originalUrl) return false;
    const window = await api.windows.get(binding.windowId);
    if (invalidated || window?.id !== binding.windowId || typeof window.focused !== 'boolean') return false;
    if (!popupFocus) return window.focused;
    return await popupFocus.sample(binding.windowId, signal) === true && !invalidated;
  };
  const exactFrame = entries => Array.isArray(entries) && entries.length === 1 &&
    entries[0]?.frameId === 0 && entries[0].documentId === binding.documentId;
  const stillReviewed = async target => {
    if (invalidated) return false;
    const extracted = await api.scripting.executeScript({
      target: { tabId: binding.tabId, ...target }, func: extractListing, args: [payload.source.originalUrl, payload.observedAt, true],
    });
    if (invalidated || !exactFrame(extracted) || !exactObject(extracted[0].result, ['kind', 'observation']) ||
      extracted[0].result.kind !== 'preview') return false;
    const current = canonicalListing(extracted[0].result.observation);
    return !!current && current.bytes.length === bytes.length && current.bytes.every((byte, i) => byte === bytes[i]);
  };
  try {
    for (const [event, listener] of bindings) {
      event.addListener(listener);
      listening.push([event, listener]);
    }
    signal?.addEventListener('abort', abort, { once: true });
    if (firefoxPermission && !await firefoxPermission(api)) return false;
    if (!await activeMatches() || !await stillReviewed({ documentIds: [binding.documentId] }) || !await activeMatches()) return false;
    return await stillReviewed({ frameIds: [0] }) && !invalidated;
  } finally {
    signal?.removeEventListener('abort', abort);
    stopListening();
  }
}

const unavailable = () => ({
  outcome: 'UNAVAILABLE', operationToken: null, currentSlot: null, received: false, canSend: false, canCheck: false,
  canRetry: false, retryToken: null, priorReceived: false,
});
const unknownSlot = { state: 'UNKNOWN', checkedAt: null };

async function bounded(operation, timeoutMs, fallback) {
  let timer;
  try {
    const deadline = new Promise(resolve => { timer = setTimeout(() => resolve(fallback), timeoutMs); });
    const result = Promise.resolve().then(operation).catch(() => fallback);
    return await Promise.race([result, deadline]);
  } finally { clearTimeout(timer); }
}

export function createDeliveryBroker({
  readRecord, writeRecord, sendNative, checkCapture, checkStatusPermission = null,
  mintId = () => crypto.randomUUID(), now = Date.now, timeoutMs = 8000,
}) {
  let queue = Promise.resolve();
  // Current occupancy and a one-use grant are intentionally never restored from storage.
  let status = null;
  let observedReceipt = null;
  let pendingReadback = null;
  const currentStatus = record => sameStoredAttempt(record, status) ? status : null;
  const confirmedReceipt = record => record?.receipt ?? (sameStoredAttempt(record, observedReceipt) ? observedReceipt.receipt : null);
  const canReplace = record => !!(record?.initialRefused || record?.prepared || currentStatus(record)?.replaceable);
  function retainedOutcome(record) {
    if (confirmedReceipt(record)) return 'RECORDED_FOR_THIS_SEND';
    if (record?.initialRefused) return 'BUSY_REFUSED';
    return record?.prepared ? 'NOT_DISPATCHED' : 'UNCONFIRMED';
  }
  const freshGrant = record => {
    if (record?.initialRefused || record?.prepared) return null;
    const current = currentStatus(record);
    const age = record ? now() - record.approvedAt : -1;
    return age >= 0 && age < DAY && current?.grant ? current.grant : null;
  };
  const projection = (outcome, record = null, currentSlot = null) => {
    const receipt = confirmedReceipt(record);
    const retryToken = receipt ? null : freshGrant(record);
    return {
      outcome, operationToken: record?.operationId ?? null, currentSlot, received: !!receipt,
      priorReceived: !!record?.priorReceipt,
      canSend: !record || canReplace(record),
      canCheck: !!record, canRetry: retryToken !== null, retryToken,
    };
  };

  function previousCheck(record) {
    return { ...projection('PREVIOUS_CHECK_REQUIRED', record), canSend: false, canRetry: false, retryToken: null };
  }

  async function settleNoDispatch(record, checking) {
    const withheld = { ...record, prepared: true };
    try { await writeRecord(withheld); } catch { return null; }
    return projection(checking ? 'NOT_DISPATCHED' : 'STALE_PREVIEW', withheld);
  }

  async function reconcileWrite(stored, { previous, attempted, stale }, checking = false) {
    if (stored === null && previous === null) {
      return checking ? settleNoDispatch(attempted, true) : projection('STALE_PREVIEW');
    }
    if (!validRecord(stored)) return null;
    if (sameStoredAttempt(stored, previous)) {
      if (stale) return projection('STALE_PREVIEW', stored);
      return stored.operationId === attempted.operationId ? projection(retainedOutcome(stored), stored) : previousCheck(stored);
    }
    if (!sameStoredAttempt(stored, attempted)) return null;
    if (stale && previous?.operationId !== attempted.operationId && !stored.prepared &&
        !stored.initialRefused && !confirmedReceipt(stored)) {
      // The final source witness withheld this new operation before native
      // dispatch. Publish that proof only after its exact local record settles.
      return settleNoDispatch(stored, checking);
    }
    return projection(stale && !checking ? 'STALE_PREVIEW' : retainedOutcome(stored), stored);
  }

  async function recoverWrite(previous, attempted, stale = false) {
    status = null;
    const recovery = { previous, attempted, stale };
    const stored = await bounded(() => readRecord(), timeoutMs, undefined);
    const resolved = await reconcileWrite(stored, recovery);
    // Keep an unreadable operation pinned for an explicit local Check. Only a
    // write path that never reached the native host can install this readback.
    pendingReadback = resolved ? null : recovery;
    return resolved ?? unavailable();
  }

  async function restoreAfterStale(previous, attempted) {
    try { await writeRecord(previous); } catch { return recoverWrite(previous, attempted, true); }
    return projection('STALE_PREVIEW', previous);
  }

  function id(excluded = []) {
    const value = mintId();
    if (!uuid(value) || excluded.includes(value)) throw new Error('Invalid delivery identity');
    return value;
  }

  async function exchange(request, beforeDispatch = null) {
    if (request.kind === 'STATUS' && checkStatusPermission &&
        !await bounded(checkStatusPermission, timeoutMs, false)) return null;
    const startedAt = now();
    const reply = await bounded(() => beforeDispatch?.() === false ? null : sendNative(request), timeoutMs, null);
    return decodeReply(reply, request, startedAt, now());
  }

  async function rememberReceipt(record, receipt) {
    record.receipt = receipt;
    observedReceipt = {
      operationId: record.operationId, payloadSha256: record.payloadSha256, attemptExchangeId: record.attemptExchangeId,
      approvedAt: record.approvedAt, receipt,
    };
    // A verified native receipt is authoritative even if the browser cannot
    // update its recovery cache. The pre-dispatch record still permits Check.
    await Promise.resolve().then(() => writeRecord(record)).catch(() => {});
  }

  async function submit(action, capture, previous, operationToken, retryToken, lifetime) {
    const approval = comparableCapture(capture);
    const held = retainedOutcome(previous);
    const retry = action === 'retry';
    const grant = freshGrant(previous);
    if (retry && (!previous || !grant || confirmedReceipt(previous) || retryToken !== grant)) {
      return { ...projection(held, previous), canRetry: false, retryToken: null };
    }
    if (!approval) return projection('STALE_PREVIEW', previous);
    if (!retry && previous && !canReplace(previous)) {
      if (previous.operationId === operationToken) return projection(held, previous);
      // The new operation did not reach storage or native dispatch. The popup may
      // return to the exact previous operation it already knew it was replacing.
      return previousCheck(previous);
    }
    const payloadSha256 = await listingDigest(approval.bytes);
    if (retry ? previous.payloadSha256 !== payloadSha256 : previous?.payloadSha256 === payloadSha256) {
      return projection('STALE_PREVIEW', previous);
    }

    const previousReceipt = confirmedReceipt(previous);
    const priorReceipt = !retry && previousReceipt ? {
      operationId: previous.operationId, payloadSha256: previous.payloadSha256, ...previousReceipt,
    } : previous?.priorReceipt ?? null;
    const usedIds = [previous?.operationId, previous?.attemptExchangeId, previousReceipt?.commitReceiptId,
      priorReceipt?.operationId, priorReceipt?.commitReceiptId, priorReceipt?.committedExchangeId];
    if (!retry && usedIds.includes(operationToken)) return projection('STALE_PREVIEW', previous);
    const operationId = retry ? previous.operationId : operationToken;
    const exchangeId = retry ? grant : id([operationId, ...usedIds]);
    const record = {
      version: 1, operationId, payloadSha256, attemptExchangeId: exchangeId,
      approvedAt: retry ? previous.approvedAt : now(), receipt: null, initialRefused: false, priorReceipt, prepared: false,
    };
    const publicPosting = approval.payload.schemaVersion === 2;
    const deadline = now() + timeoutMs;
    const attemptSignal = lifetime?.signal;
    const popupFocus = lifetime?.sample ? lifetime : null;
    const current = async () => {
      if (attemptSignal?.aborted || (publicPosting && now() >= deadline)) return false;
      const witness = new AbortController();
      const signal = attemptSignal ? AbortSignal.any([witness.signal, attemptSignal]) : witness.signal;
      try {
        const limit = publicPosting ? Math.min(deadline - now(), timeoutMs / (retry ? 4 : 5)) : timeoutMs / (retry ? 2 : 3);
        return await bounded(() => checkCapture(approval, signal, popupFocus), limit, false) === true && !attemptSignal?.aborted;
      } finally {
        witness.abort();
      }
    };
    if (publicPosting) {
      // An older host rejects this source before it can record an operation.
      // Establish support without disclosing the page or changing recovery.
      if (await current() !== true || attemptSignal?.aborted) return projection('STALE_PREVIEW', previous);
      const probe = { version: 1, kind: 'LISTING_SUPPORT', exchangeId: id([operationId, exchangeId, ...usedIds]) };
      const reply = await bounded(() => attemptSignal?.aborted || now() >= deadline ? null : sendNative(probe),
        Math.min(timeoutMs / 4, deadline - now()), null);
      if (attemptSignal?.aborted) return projection('STALE_PREVIEW', previous);
      if (!exactObject(reply, ['version', 'kind', 'exchangeId', 'schemaVersion', 'sourceKind']) ||
          reply.version !== 1 || reply.kind !== 'LISTING_SUPPORT_RESULT' || reply.exchangeId !== probe.exchangeId ||
          reply.schemaVersion !== 2 || reply.sourceKind !== 'lever-posting') {
        return { ...projection('SUPPORT_UNAVAILABLE', previous), canRetry: false, retryToken: null };
      }
    }
    const prepared = retry ? null : { ...record, prepared: true };
    if (prepared) {
      if (await current() !== true || attemptSignal?.aborted) return projection('STALE_PREVIEW', previous);
      try { await writeRecord(prepared); } catch { return recoverWrite(previous, record); }
      pendingReadback = null;
    }
    status = null;
    if (await current() !== true || attemptSignal?.aborted) {
      return prepared ? restoreAfterStale(previous, record) : projection('STALE_PREVIEW', previous);
    }
    // A successful write is required for dispatch. Rejoin the reviewed fields
    // afterward because they may have changed while that write was pending.
    try { await writeRecord(record); } catch { return recoverWrite(previous, record); }
    pendingReadback = null;
    if (await current() !== true || attemptSignal?.aborted || (publicPosting && now() >= deadline)) {
      return restoreAfterStale(previous, record);
    }
    const request = { version: 1, kind: 'SUBMIT', exchangeId, operationId, payloadSha256, payload: approval.payload };
    let dispatched = false;
    const result = await exchange(request, () => {
      if (attemptSignal?.aborted || (publicPosting && now() >= deadline)) return false;
      dispatched = true;
      return true;
    }).catch(() => null);
    if (!dispatched) return restoreAfterStale(previous, record);
    if (!result || result.outcome === 'UNAVAILABLE' ||
      (result.receipt && result.receipt.committedExchangeId !== exchangeId)) return projection('UNCONFIRMED', record);
    if (result.receipt) await rememberReceipt(record, result.receipt);
    if (!retry && result.outcome === 'BUSY_REFUSED') {
      // A correlated refusal of the first exchange proves that this new operation was never admitted.
      const refused = { ...record, initialRefused: true };
      try { await writeRecord(refused); } catch { return projection('UNCONFIRMED', record); }
      return projection(result.outcome, refused);
    }
    return projection(result.outcome, record);
  }

  async function check(record, operationToken) {
    if (pendingReadback?.attempted.operationId === operationToken) {
      status = null;
      const resolved = await reconcileWrite(record, pendingReadback, true);
      if (resolved) pendingReadback = null;
      return resolved ?? unavailable();
    }
    if (!record || record.operationId !== operationToken) return { ...unavailable(), outcome: 'UNCONFIRMED' };
    if (record.prepared) return projection('NOT_DISPATCHED', record);
    // Beginning a later STATUS supersedes the older grant even if its reply is lost.
    status = null;
    const { operationId, payloadSha256, attemptExchangeId, approvedAt } = record;
    const knownReceipt = confirmedReceipt(record);
    const request = {
      version: 1, kind: 'STATUS', exchangeId: id([operationId, attemptExchangeId, knownReceipt?.commitReceiptId]),
      operationId, payloadSha256,
    };
    const result = await exchange(request).catch(() => null);
    if (!result || result.outcome === 'UNAVAILABLE') {
      return projection(retainedOutcome(record), record, result?.currentSlot ?? unknownSlot);
    }
    // A reply without a receipt does not contradict a retained one: Kareero's
    // data can be removed or restored after it confirmed the send.
    if (record.initialRefused || (result.receipt && (result.receipt.committedExchangeId !== attemptExchangeId ||
      (knownReceipt && knownReceipt.commitReceiptId !== result.receipt.commitReceiptId)))) {
      return projection(retainedOutcome(record), record, unknownSlot);
    }
    if (!record.receipt && result.receipt) await rememberReceipt(record, result.receipt);
    const older = record.priorReceipt;
    const excludedGrantIds = [record.attemptExchangeId, older?.operationId, older?.commitReceiptId, older?.committedExchangeId];
    const grant = excludedGrantIds.includes(result.retryExchangeId) ? null : result.retryExchangeId;
    status = {
      operationId, payloadSha256, attemptExchangeId, approvedAt, grant,
      // A verified reply sees an empty inbox only with this send's receipt or
      // with proof that it was not recorded. Both allow a newly reviewed send.
      replaceable: result.currentSlot.state === 'EMPTY',
    };
    return projection(confirmedReceipt(record) ? 'RECORDED_FOR_THIS_SEND' : result.outcome, record, result.currentSlot);
  }

  async function perform(message, lifetime) {
    const required = ['channel', 'action'];
    const action = message?.action;
    if (message?.channel !== 'listing-delivery' || !['load', 'send', 'check', 'retry'].includes(action)) return unavailable();
    if (action === 'send' || action === 'retry') required.push('capture');
    if (action === 'send' || action === 'check') required.push('operationToken');
    if (action === 'retry') required.push('retryToken');
    if (!exactObject(message, required) ||
      (action === 'retry' && !uuid(message.retryToken)) ||
      ((action === 'send' || action === 'check') && !uuid(message.operationToken))) return unavailable();
    const record = await readRecord();
    if (record !== null && !validRecord(record)) return unavailable();
    switch (message.action) {
      case 'load': return {
        ...projection(record ? retainedOutcome(record) : 'EMPTY', record),
        canSend: !record || !!(record.initialRefused || record.prepared), canRetry: false, retryToken: null,
      };
      case 'send':
      case 'retry': return submit(action, message.capture, record, message.operationToken, message.retryToken, lifetime);
      case 'check': return check(record, message.operationToken);
    }
  }

  return (message, lifetime) => {
    const next = queue.then(() => perform(message, lifetime)).catch(unavailable);
    queue = next;
    return next;
  };
}

function samplePopupFocus(client, port, windowId, signal) {
  if (signal.aborted) return false;
  const sample = crypto.randomUUID();
  return new Promise(resolve => {
    const refuse = () => finish(false);
    function onReply(reply) {
      if (reply?.sample === sample) finish(reply.focused === true);
    }
    function finish(focused) {
      port.onMessage.removeListener(onReply);
      port.onDisconnect.removeListener(refuse);
      signal.removeEventListener('abort', refuse);
      resolve(focused);
    }
    port.onMessage.addListener(onReply);
    port.onDisconnect.addListener(refuse);
    signal.addEventListener('abort', refuse, {once: true});
    try { client.postMessage({action: 'sample-popup-focus', windowId, sample}); }
    catch { refuse(); }
  });
}

export function installDelivery(api, firefoxPermission = null, windowClients = globalThis.clients) {
  const { runtime, storage } = api;
  const broker = createDeliveryBroker({
    readRecord: async () => (await storage.local.get(STORAGE_KEY))[STORAGE_KEY] ?? null,
    writeRecord: record => record ? storage.local.set({ [STORAGE_KEY]: record }) : storage.local.remove(STORAGE_KEY),
    checkCapture: (capture, signal, popupFocus) => captureIsCurrent(api, capture, signal, firefoxPermission, popupFocus),
    checkStatusPermission: firefoxPermission && (() => firefoxPermission(api)),
    sendNative: firefoxPermission ? request => runtime.sendNativeMessage(HOST_NAME, request) : request => new Promise((resolve, reject) => {
      runtime.sendNativeMessage(HOST_NAME, request, reply => {
        if (runtime.lastError) reject(new Error('Native delivery unavailable'));
        else resolve(reply);
      });
    }),
  });
  const fromPopup = sender => sender?.id === runtime.id && sender.url === runtime.getURL('popup.html') && !sender.tab;
  if (!firefoxPermission) runtime.onConnect?.addListener(port => {
    if (port.name !== 'listing-delivery' || !fromPopup(port.sender)) {
      port.disconnect();
      return;
    }
    function submitOnce(message) {
      port.onMessage.removeListener(submitOnce);
      const binding = message?.capture?.binding;
      if ((message?.action !== 'send' && message?.action !== 'retry') || !binding) {
        port.disconnect();
        return;
      }
      const lifetime = new AbortController();
      const invalidate = () => lifetime.abort();
      const events = [
        [port.onDisconnect, invalidate],
        [port.onMessage, value => { if (value?.action === 'popup-focus-lost') invalidate(); }],
        [api.windows.onFocusChanged, id => { if (id !== binding.windowId) invalidate(); }],
        [api.tabs.onActivated, tab => { if (tab.windowId === binding.windowId && tab.tabId !== binding.tabId) invalidate(); }],
        [api.tabs.onRemoved, id => { if (id === binding.tabId) invalidate(); }],
        [api.tabs.onReplaced, (_added, removed) => { if (removed === binding.tabId) invalidate(); }],
        [api.tabs.onUpdated, (id, change) => {
          if (id === binding.tabId && (change.status === 'loading' || 'url' in change)) invalidate();
        }],
      ];
      for (const [event, listener] of events) event.addListener(listener);
      // The service worker sees the focused document. Only that popup can
      // join its own Window object to the browser window hosting the listing.
      let clientId;
      async function popupFocus(windowId, signal) {
        const clients = await windowClients.matchAll({type: 'window', includeUncontrolled: true});
        const popups = clients.filter(client => client.url === port.sender.url);
        const popup = popups[0];
        if (signal.aborted || popups.length !== 1 || !popup.id ||
            popup.focused !== true || popup.visibilityState !== 'visible' ||
            (clientId !== undefined && clientId !== popup.id)) return false;
        clientId = popup.id;
        return samplePopupFocus(popup, port, windowId, signal);
      }
      void broker(message, {sample: popupFocus, signal: lifetime.signal}).then(reply => {
        try { port.postMessage(reply); } catch { /* The originating popup closed. */ }
      }).finally(() => { for (const [event, listener] of events) event.removeListener(listener); });
    }
    port.onMessage.addListener(submitOnce);
  });
  runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message?.channel !== 'listing-delivery' || !fromPopup(sender)) return false;
    if (firefoxPermission) {
      if (!['send', 'retry'].includes(message.action) || !validBinding(message.capture?.binding)) return broker(message);
      // Firefox uses a one-shot popup message. Keep its foreground and permission
      // witnesses across the broker queue, compatibility probe and storage waits.
      const lifetime = firefoxApprovalLifetime(api, message.capture.binding);
      return broker(message, lifetime).finally(lifetime.dispose);
    }
    if (message.action !== 'load' && message.action !== 'check') return false;
    void broker(message).then(sendResponse);
    return true;
  });
}

if (globalThis.chrome?.runtime?.onMessage &&
    globalThis.chrome.runtime.getManifest()?.background?.service_worker === 'listing-delivery-background.mjs') {
  installDelivery(globalThis.chrome);
}
