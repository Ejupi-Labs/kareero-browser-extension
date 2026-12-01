import { extractListing, FIXTURE_URL } from './listing.mjs';
import { canonicalListing, decodeReply, digestValue, exactObject, HOST_NAME, listingDigest, uuid } from './listing-delivery-protocol.mjs';

const STORAGE_KEY = 'listingDelivery';
const DAY = 24 * 60 * 60 * 1000;

function validRecord(record) {
  if (!exactObject(record, ['version', 'operationId', 'payloadSha256', 'attemptExchangeId', 'approvedAt', 'receipt', 'initialRefused']) ||
    record.version !== 1 || !uuid(record.operationId) || !digestValue(record.payloadSha256) ||
    !uuid(record.attemptExchangeId) || record.operationId === record.attemptExchangeId ||
    !Number.isSafeInteger(record.approvedAt) || record.approvedAt < 0 ||
    typeof record.initialRefused !== 'boolean' || (record.initialRefused && record.receipt !== null)) return false;
  const receipt = record.receipt;
  return receipt === null || (exactObject(receipt, ['commitReceiptId', 'committedExchangeId']) &&
    uuid(receipt.commitReceiptId) && receipt.commitReceiptId !== record.operationId &&
    receipt.commitReceiptId !== record.attemptExchangeId && receipt.committedExchangeId === record.attemptExchangeId);
}

function comparableCapture(capture) {
  if (!exactObject(capture, ['observation', 'binding'])) return null;
  const binding = capture.binding;
  if (!exactObject(binding, ['tabId', 'windowId', 'documentId']) ||
    ![binding.tabId, binding.windowId].every(value => Number.isSafeInteger(value) && value >= 0) ||
    typeof binding.documentId !== 'string' || binding.documentId.length === 0 || binding.documentId.length > 256) return null;
  const listing = canonicalListing(capture.observation);
  return listing ? { ...listing, binding } : null;
}

export async function captureIsCurrent(api, { binding, payload, bytes }) {
  const activeMatches = async () => {
    const tabs = await api.tabs.query({ active: true, lastFocusedWindow: true });
    const t = Array.isArray(tabs) && tabs.length === 1 ? tabs[0] : null;
    return t?.active === true && t.id === binding.tabId && t.windowId === binding.windowId && t.url === FIXTURE_URL;
  };
  const exactFrame = entries => Array.isArray(entries) && entries.length === 1 &&
    entries[0]?.frameId === 0 && entries[0].documentId === binding.documentId;
  if (!await activeMatches()) return false;
  const extracted = await api.scripting.executeScript({
    target: { tabId: binding.tabId, documentIds: [binding.documentId] },
    func: extractListing,
    args: [FIXTURE_URL, payload.observedAt],
  });
  if (!exactFrame(extracted) || !exactObject(extracted[0].result, ['kind', 'observation']) ||
    extracted[0].result.kind !== 'preview') return false;
  const current = canonicalListing(extracted[0].result.observation);
  if (!current || current.bytes.length !== bytes.length || !current.bytes.every((byte, i) => byte === bytes[i])) return false;
  if (!await activeMatches()) return false;
  const witness = await api.scripting.executeScript({
    target: { tabId: binding.tabId, frameIds: [0] }, func: () => true,
  });
  return exactFrame(witness) && witness[0].result === true && await activeMatches();
}

const unavailable = () => ({
  outcome: 'UNAVAILABLE', operationToken: null, currentSlot: null, received: false, canSend: false, canCheck: false,
  canRetry: false, retryToken: null,
});

async function bounded(operation, timeoutMs, fallback) {
  let timer;
  try {
    const deadline = new Promise(resolve => { timer = setTimeout(() => resolve(fallback), timeoutMs); });
    const result = Promise.resolve().then(operation).catch(() => fallback);
    return await Promise.race([result, deadline]);
  } finally { clearTimeout(timer); }
}

export function createDeliveryBroker({
  readRecord, writeRecord, sendNative, checkCapture,
  mintId = () => crypto.randomUUID(), now = Date.now, timeoutMs = 8000,
}) {
  let queue = Promise.resolve();
  // Current occupancy and a one-use grant are intentionally never restored from storage.
  let status = null;
  const currentStatus = record => record && status?.operationId === record.operationId && status.payloadSha256 === record.payloadSha256 ? status : null;
  const canReplace = record => record?.initialRefused === true || currentStatus(record)?.replaceable === true;
  const retainedOutcome = record => record?.receipt ? 'RECORDED_FOR_THIS_SEND' : record?.initialRefused ? 'BUSY_REFUSED' : 'UNCONFIRMED';
  const freshGrant = record => {
    if (record?.initialRefused) return null;
    const current = currentStatus(record);
    const age = record ? now() - record.approvedAt : -1;
    return age >= 0 && age < DAY && current?.grant ? current.grant : null;
  };
  const projection = (outcome, record = null, currentSlot = null) => {
    const retryToken = record?.receipt ? null : freshGrant(record);
    return {
      outcome, operationToken: record?.operationId ?? null, currentSlot, received: !!record?.receipt,
      canSend: !record || canReplace(record),
      canCheck: !!record, canRetry: retryToken !== null, retryToken,
    };
  };

  function id(excluded = []) {
    const value = mintId();
    if (!uuid(value) || excluded.includes(value)) throw new Error('Invalid delivery identity');
    return value;
  }

  async function exchange(request) {
    const startedAt = now();
    const reply = await bounded(() => sendNative(request), timeoutMs, null);
    return decodeReply(reply, request, startedAt, now());
  }

  async function rememberReceipt(record, receipt) {
    record.receipt = receipt;
    // A verified native receipt is authoritative even if the browser cannot
    // update its recovery cache. The pre-dispatch record still permits Check.
    await Promise.resolve().then(() => writeRecord(record)).catch(() => {});
  }

  async function submit(action, capture, previous, operationToken, retryToken) {
    const approval = comparableCapture(capture);
    const held = retainedOutcome(previous);
    const retry = action === 'retry';
    const grant = freshGrant(previous);
    if (retry && (!previous || !grant || previous.receipt || retryToken !== grant)) {
      return { ...projection(held, previous), canRetry: false, retryToken: null };
    }
    if (!approval) return projection('STALE_PREVIEW', previous);
    if (!retry && previous && !canReplace(previous)) return projection(held, previous);
    const payloadSha256 = await listingDigest(approval.bytes);
    if (retry ? previous.payloadSha256 !== payloadSha256 : previous?.payloadSha256 === payloadSha256) {
      return projection('STALE_PREVIEW', previous);
    }

    if (!retry && [previous?.operationId, previous?.attemptExchangeId, previous?.receipt?.commitReceiptId].includes(operationToken)) {
      return projection('STALE_PREVIEW', previous);
    }
    const operationId = retry ? previous.operationId : operationToken;
    const exchangeId = retry ? grant : id([operationId, previous?.operationId, previous?.attemptExchangeId]);
    const record = {
      version: 1, operationId, payloadSha256, attemptExchangeId: exchangeId,
      approvedAt: retry ? previous.approvedAt : now(), receipt: null, initialRefused: false,
    };
    // Secure a recovery record before the external call. If the popup closes or
    // the worker stops after dispatch, the same native operation can be checked.
    await writeRecord(record);
    status = null;
    const current = await bounded(() => checkCapture(approval), timeoutMs, false);
    if (current !== true) {
      await writeRecord(previous);
      return projection('STALE_PREVIEW', previous);
    }
    const request = { version: 1, kind: 'SUBMIT', exchangeId, operationId, payloadSha256, payload: approval.payload };
    const result = await exchange(request).catch(() => null);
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
    if (!record || record.operationId !== operationToken) return { ...unavailable(), outcome: 'UNCONFIRMED' };
    // Beginning a later STATUS supersedes the older grant even if its reply is lost.
    status = null;
    const { operationId, payloadSha256 } = record;
    const request = {
      version: 1, kind: 'STATUS', exchangeId: id([operationId, record.attemptExchangeId, record.receipt?.commitReceiptId]),
      operationId, payloadSha256,
    };
    const result = await exchange(request).catch(() => null);
    if (record.initialRefused) {
      // An unobserved operation cannot obtain a grant. Keep the separately proved refusal.
      return projection('BUSY_REFUSED', record, { state: 'UNKNOWN', checkedAt: null });
    }
    if (!result || result.outcome === 'UNAVAILABLE' ||
      (record.receipt && !result.receipt) ||
      (result.receipt && result.receipt.committedExchangeId !== record.attemptExchangeId) ||
      (record.receipt && record.receipt.commitReceiptId !== result.receipt?.commitReceiptId)) {
      return projection(record.receipt ? 'RECORDED_FOR_THIS_SEND' : 'UNCONFIRMED', record, { state: 'UNKNOWN', checkedAt: null });
    }
    if (!record.receipt && result.receipt) await rememberReceipt(record, result.receipt);
    const grant = result.retryExchangeId === record.attemptExchangeId ? null : result.retryExchangeId;
    status = { operationId, payloadSha256, grant, replaceable: result.currentSlot.state === 'EMPTY' && !!record.receipt };
    return projection(result.outcome, record, result.currentSlot);
  }

  async function perform(message) {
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
        canSend: !record || record.initialRefused, canRetry: false, retryToken: null,
      };
      case 'send':
      case 'retry': return submit(action, message.capture, record, message.operationToken, message.retryToken);
      case 'check': return check(record, message.operationToken);
    }
  }

  return message => {
    const next = queue.then(() => perform(message)).catch(unavailable);
    queue = next;
    return next;
  };
}

export function installDelivery(api) {
  const { runtime, storage } = api;
  const broker = createDeliveryBroker({
    readRecord: async () => (await storage.local.get(STORAGE_KEY))[STORAGE_KEY] ?? null,
    writeRecord: record => record ? storage.local.set({ [STORAGE_KEY]: record }) : storage.local.remove(STORAGE_KEY),
    checkCapture: capture => captureIsCurrent(api, capture),
    sendNative: request => new Promise((resolve, reject) => {
      runtime.sendNativeMessage(HOST_NAME, request, reply => {
        if (runtime.lastError) reject(new Error('Native delivery unavailable'));
        else resolve(reply);
      });
    }),
  });
  runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message?.channel !== 'listing-delivery' || sender?.id !== runtime.id ||
      sender.url !== runtime.getURL('popup.html') || sender.tab) return false;
    void broker(message).then(sendResponse);
    return true;
  });
}

if (globalThis.chrome?.runtime?.onMessage) installDelivery(globalThis.chrome);
