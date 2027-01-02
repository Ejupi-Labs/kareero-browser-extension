import { extractListing, FIXTURE_URL, isLeverObservation, leverPostingId } from './listing.mjs';

const messages = {
  initial: '',
  reading: 'Reading this listing…',
  preview: 'Listing ready to review.',
  inaccessible: 'Kareero couldn’t read this tab. Keep viewing the page, or reopen the browser action on a supported listing and try again.',
  unsupported: 'Open a supported Odoo job listing or a public Lever job without tracking parameters. Choose the job page before applying.',
  unverifiable: 'This listing couldn’t be verified. Open the job from the Lever or Odoo listings and read it again.',
  changed: 'The page changed. Open the listing you want and read it again.',
  stale: 'This preview is no longer available for sending. Read the listing again before trying.',
  unavailable: 'Couldn’t read this listing right now. Try again.',
  timeout: 'Reading took too long. Try again.'
};

function exactKeys(value, keys) {
  return value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).sort().join('|') === [...keys].sort().join('|');
}
function validObservation(value, timestamp, originalUrl) {
  if (!exactKeys(value, ['schemaVersion', 'source', 'title', 'employer', 'excerpt', 'observedAt']) || !exactKeys(value.source, ['kind', 'origin', 'listingId', 'originalUrl'])) return false;
  if (value.source.originalUrl !== originalUrl || value.observedAt !== timestamp) return false;
  if (value.schemaVersion === 2) return isLeverObservation(value);
  const validText = (text, max) => typeof text === 'string' && text.length > 0 && text.length <= max && !/[\u0000-\u001f\u007f-\u009f]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(text);
  return value.schemaVersion === 1 && value.source.kind === 'odoo-recruitment' && value.source.origin === 'http://127.0.0.1:18669' && value.source.listingId === '1' && value.source.originalUrl === FIXTURE_URL && validText(value.title, 200) && (value.employer === null || validText(value.employer, 200)) && (value.excerpt === null || validText(value.excerpt, 1000)) && value.observedAt === timestamp && new TextEncoder().encode(JSON.stringify(value)).length <= 16384;
}
function frame(results) {
  if (!Array.isArray(results) || results.length !== 1) return null;
  const entry = results[0];
  return entry?.frameId === 0 && typeof entry.documentId === 'string' && entry.documentId.length > 0 && entry.documentId.length <= 256 ? entry : null;
}
function sameTab(a, b) { return !!a && !!b && a.id === b.id && a.windowId === b.windowId && a.url === b.url && b.active === true; }
function boundedDelivery(promise, timeoutMs) {
  return new Promise(resolve => {
    const timer = setTimeout(() => resolve({timedOut: true}), timeoutMs);
    Promise.resolve(promise).then(value => { clearTimeout(timer); resolve({timedOut: false, value}); }, () => { clearTimeout(timer); resolve({timedOut: false, value: null}); });
  });
}

const deliveryOutcomes = new Set(['EMPTY', 'UNCONFIRMED', 'COMMITTED', 'RECORDED_FOR_THIS_SEND', 'IDENTICAL_ALREADY_WAITING', 'OCCUPIED_DIFFERENT', 'VERIFIED_EMPTY_NOT_COMMITTED', 'UNAVAILABLE', 'INVALID_INPUT', 'BUSY_REFUSED', 'STALE_PREVIEW', 'PREVIOUS_CHECK_REQUIRED', 'NOT_DISPATCHED', 'SUPPORT_UNAVAILABLE']);
const safeDelivery = (received = false, canCheck = false, operationToken = null) => ({outcome: 'UNCONFIRMED', currentSlot: null, received, priorReceived: false, canCheck, canRetry: false, canSend: false, retryToken: null, operationToken});
const retryId = value => typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);
function normalizedDelivery(value, fresh = false) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !deliveryOutcomes.has(value.outcome)
      || typeof value.received !== 'boolean' || typeof value.priorReceived !== 'boolean' || typeof value.canCheck !== 'boolean' || typeof value.canRetry !== 'boolean' || typeof value.canSend !== 'boolean') return null;
  if (!['outcome','currentSlot','received','priorReceived','canCheck','canRetry','canSend','retryToken','operationToken'].every(key => Object.hasOwn(value, key)) || Object.keys(value).some(key => !['outcome','currentSlot','received','priorReceived','canCheck','canRetry','canSend','retryToken','operationToken','observation'].includes(key))) return null;
  if (value.operationToken !== null && !retryId(value.operationToken)) return null;
  if ((value.received || value.canCheck || value.canRetry) && value.operationToken === null) return null;
  if (value.canRetry ? !retryId(value.retryToken) : value.retryToken !== null) return null;
  if (value.outcome === 'SUPPORT_UNAVAILABLE' &&
      (value.currentSlot !== null || value.canRetry || value.canCheck !== (value.operationToken !== null))) return null;
  if (value.outcome === 'PREVIOUS_CHECK_REQUIRED' && (value.operationToken === null || !value.canCheck || value.canSend || value.canRetry || value.currentSlot !== null)) return null;
  if (value.outcome === 'NOT_DISPATCHED' && (value.operationToken === null || value.received || !value.canCheck || !value.canSend || value.canRetry || value.currentSlot !== null)) return null;
  let slot = value.currentSlot;
  if (slot !== null) {
    if (!exactKeys(slot, ['state', 'checkedAt']) || !['MATCHING_CURRENT', 'EMPTY', 'OTHER', 'UNKNOWN'].includes(slot.state)) return null;
    if (slot.state === 'UNKNOWN' ? slot.checkedAt !== null : typeof slot.checkedAt !== 'string' || !slot.checkedAt.endsWith('Z') || !Number.isFinite(Date.parse(slot.checkedAt))) return null;
    if (slot.state === 'MATCHING_CURRENT' && !value.received) return null;
  }
  if (['COMMITTED', 'RECORDED_FOR_THIS_SEND'].includes(value.outcome) && !value.received) return null;
  if (value.received && ['EMPTY', 'VERIFIED_EMPTY_NOT_COMMITTED'].includes(value.outcome)) return null;
  if (!fresh) slot = null;
  const canRetry = fresh && value.canRetry && !value.received && value.outcome === 'VERIFIED_EMPTY_NOT_COMMITTED' && slot?.state === 'EMPTY';
  const canSend = value.canSend && (value.outcome === 'EMPTY' || value.outcome === 'STALE_PREVIEW' || value.outcome === 'BUSY_REFUSED' || value.outcome === 'NOT_DISPATCHED' || value.outcome === 'SUPPORT_UNAVAILABLE' || value.outcome === 'VERIFIED_EMPTY_NOT_COMMITTED' || value.received);
  return {outcome: value.outcome, currentSlot: slot, received: value.received, priorReceived: value.priorReceived, canCheck: value.canCheck, canRetry, canSend, retryToken: canRetry ? value.retryToken : null, operationToken: value.operationToken};
}
const checkAgain = 'Check again. If this stays, update Kareero and pair this browser again.';
// A new reading cannot be sent until the earlier send is checked again.
const staleAwaitsCheck = (state, freshPreview) =>
  state?.outcome === 'STALE_PREVIEW' && freshPreview && state.canCheck && !state.canSend;

function deliveryCopy(state, checked, freshPreview, retryOffered) {
  if (!state || state.outcome === 'EMPTY') return '';
  if (state.outcome === 'SUPPORT_UNAVAILABLE') {
    const earlier = state.received ? ' The earlier receipt is still available.' :
      state.canCheck ? ' Check the original send before retrying.' : '';
    return 'This listing wasn’t sent. Update or reconnect the Kareero desktop app to save Lever jobs.' + earlier;
  }
  if (state.outcome === 'PREVIOUS_CHECK_REQUIRED') return state.received
    ? 'An earlier send reached Kareero. Check the previous send to continue.'
    : 'Check the previous send before sending this listing.';
  let text;
  if (state.received) {
    text = freshPreview && state.canCheck && !state.canSend && !state.currentSlot && !checked
      ? 'This send reached Kareero.' : 'This send reached Kareero on this device.';
    if (state.currentSlot?.state === 'MATCHING_CURRENT') text += ' The listing was waiting at the last check.';
    else if (state.currentSlot?.state === 'EMPTY') text += ' No listing was waiting at the last check.';
    else if (state.currentSlot?.state === 'OTHER') text += ' A listing was waiting at the last check.';
    else if (checked || state.currentSlot?.state === 'UNKNOWN') text += ' We can’t confirm whether a listing is waiting for review right now.';
    if (freshPreview && state.canCheck && !state.canSend) {
      text += ['MATCHING_CURRENT', 'OTHER'].includes(state.currentSlot?.state)
        ? ' Review the Browser inbox in Kareero, then check again before sending this listing.'
        : checked ? ` ${checkAgain}` : ' Check the previous send before sending this listing.';
    }
  } else {
    const copy = {
      UNCONFIRMED: checked
        ? `Couldn’t confirm ${freshPreview ? 'the previous' : 'this'} send. ${checkAgain}`
        : freshPreview && state.canCheck
          ? 'Couldn’t confirm the previous send. Check its status before sending this listing.'
          : 'Couldn’t confirm this send. Check Kareero before trying again.',
      IDENTICAL_ALREADY_WAITING: 'A matching listing was waiting in Kareero when this send was checked. Review the Browser inbox in Kareero, then check again.',
      OCCUPIED_DIFFERENT: 'A listing was waiting in Kareero when this send was checked, so this one was not saved. Review the Browser inbox in Kareero, then check again.',
      VERIFIED_EMPTY_NOT_COMMITTED: 'This send was not recorded and no listing was waiting at the last check.' +
        (freshPreview ? state.canSend ? ' You can send this listing.' : ' You can’t retry the previous send with this preview.'
          : retryOffered ? '' : ' Read a listing to start a new send.'),
      UNAVAILABLE: 'Kareero is unavailable or the send could not be checked. Keep this listing open and try again later.',
      INVALID_INPUT: 'This listing couldn’t be sent. Read it again before trying.',
      BUSY_REFUSED: state.canSend
        ? 'Kareero was busy and did not accept this send.' + (freshPreview ? '' : ' Read the listing again before starting a new send, or check this attempt.')
        : 'Kareero was busy and refused the retry. Check review status before trying again.',
      NOT_DISPATCHED: 'This send didn’t reach Kareero.' + (freshPreview ? '' : ' Read the listing again to start a new send.'),
      STALE_PREVIEW: staleAwaitsCheck(state, freshPreview)
        ? 'Check the previous send before sending this listing.'
        : 'This preview couldn’t be sent. Read the listing again before trying.'
    };
    text = copy[state.outcome] ?? 'Couldn’t confirm this send. Check Kareero before trying again.';
    if (state.outcome === 'UNCONFIRMED' && state.currentSlot?.state === 'EMPTY') text += ' No listing was waiting at the last check.';
    else if (state.outcome === 'UNCONFIRMED' && state.currentSlot?.state === 'OTHER') text += ' A listing was waiting at the last check.';
  }
  return text;
}

export function createController({api, view, delivery = null, timeoutMs = 8000, now = () => new Date(), makeOperationId = () => globalThis.crypto.randomUUID()}) {
  let generation = 0, disposed = false, busy = false, context = null, observation = null, capture = null, readState = 'initial';
  let client = null, deliveryReady = false, deliveryBusy = null, deliveryState = null, deliveryChecked = false, attemptCapture = null, attemptToken = null, deliverySequence = 0, priorReceipt = false;
  let deliveryGeneration = 0, permissionRevision = 0, readBeganWithRetry = false;
  let predecessor = null;
  const issuedOperations = new Set();
  const listeners = [];
  const listen = (event, handler) => { if (event?.addListener) { event.addListener(handler); listeners.push([event, handler]); } };
  const render = (presentation = null, layoutChange = null) => {
    if (disposed) return;
    const history = !!attemptCapture || !!deliveryState?.canCheck || !!deliveryState?.received;
    const previous = history && (!attemptCapture || capture !== attemptCapture) && !(readState === 'stale' && !attemptToken);
    const canRetry = !!capture && capture === attemptCapture && !!deliveryState?.canRetry && deliveryChecked;
    const arrived = capture?.observation.schemaVersion === 2 && capture === attemptCapture &&
      deliveryState?.outcome === 'COMMITTED' && deliveryState.received;
    const result = arrived ? 'Listing saved. Open Browser inbox in Kareero to choose a goal.'
      : deliveryState?.outcome === 'UNAVAILABLE' && !history
      ? 'Kareero delivery is unavailable. You can keep viewing the listing.'
      : deliveryCopy(deliveryState, deliveryChecked, previous && !!capture,
        // While a Read is running, whether an offered Retry will stay is not yet known.
        canRetry || readState === 'reading' && readBeganWithRetry && !!deliveryState?.canRetry);
    const earlierReceipt = priorReceipt && !deliveryState?.received;
    const namesPrevious = ['PREVIOUS_CHECK_REQUIRED', 'SUPPORT_UNAVAILABLE'].includes(deliveryState?.outcome) ||
      !deliveryState?.received && staleAwaitsCheck(deliveryState, previous && !!capture);
    const summary = previous && !namesPrevious ? `Previous send: ${result}` : result;
    const deliveryMessage = earlierReceipt ? `An earlier send reached Kareero on this device. ${summary}`.trim() : summary;
    const previousCheck = !!capture && deliveryState?.outcome === 'PREVIOUS_CHECK_REQUIRED';
    const sending = deliveryBusy === 'send';
    const send = !!capture && !!deliveryState?.canSend && deliveryReady && (!attemptCapture || capture !== attemptCapture) || sending || previousCheck;
    const check = (!!deliveryState?.canCheck || !!attemptToken && deliveryState?.outcome === 'UNCONFIRMED') && deliveryReady || deliveryBusy === 'check';
    const retry = canRetry && deliveryReady || deliveryBusy === 'retry';
    view.render({state: readState, message: messages[readState], observation,
      delivery: {visible: !!delivery && !!(deliveryMessage || send || check || retry), message: deliveryMessage,
        previous, result, inboxNextStep: arrived ? '' : 'Open Browser inbox in Kareero.',
        earlierReceipt: earlierReceipt || !!deliveryState?.priorReceived, received: !!deliveryState?.received,
        send, check, retry, sendDisabled: previousCheck, earlierActionPending: !!deliveryBusy && deliveryGeneration !== generation,
        busy: deliveryBusy}}, presentation, layoutChange);
  };
  const paint = (state, data = null) => { if (!disposed) { readState = state; observation = data; render(); } };
  const invalidate = () => {
    if (disposed || (!busy && !observation)) return;
    generation++; busy = false; context = null; capture = null; observation = null;
    readState = 'changed';
    render(null, 'document-change');
  };
  listen(api.tabs?.onActivated, info => { if ((busy || observation) && (!context || info.windowId === context.windowId && info.tabId !== context.id)) invalidate(); });
  listen(api.tabs?.onRemoved, tabId => { if (context?.id === tabId) invalidate(); });
  listen(api.tabs?.onUpdated, (tabId, change) => { if (context?.id === tabId && (change?.status === 'loading' || 'url' in (change ?? {}))) invalidate(); });
  listen(api.windows?.onFocusChanged, windowId => { if ((busy || observation) && (!context || windowId !== context.windowId)) invalidate(); });
  paint('initial');
  if (delivery) {
    const loading = Promise.resolve(delivery).then(async value => {
      if (!value || !['load','send','check','retry'].every(name => typeof value[name] === 'function')) return null;
      const state = normalizedDelivery(await value.load());
      return state ? {client: value, state} : null;
    });
    void boundedDelivery(loading, timeoutMs).then(result => {
      if (disposed) return;
      client = result.value?.client ?? null;
      deliveryState = result.value?.state ?? {...safeDelivery(), outcome: 'UNAVAILABLE'};
      priorReceipt ||= deliveryState.priorReceived;
      attemptToken = deliveryState.operationToken; deliveryReady = true; render(null, 'delivery-load');
    });
  }

  async function activeTab() {
    const tabs = await api.tabs.query({active: true, lastFocusedWindow: true});
    if (!Array.isArray(tabs) || tabs.length !== 1) return null;
    const tab = tabs[0];
    return tab?.active === true && Number.isSafeInteger(tab.id) && tab.id >= 0 && Number.isSafeInteger(tab.windowId) && tab.windowId >= 0 && typeof tab.url === 'string' ? {id: tab.id, windowId: tab.windowId, url: tab.url, active: true} : null;
  }
  async function witness(tab) {
    const result = frame(await api.scripting.executeScript({target: {tabId: tab.id, frameIds: [0]}, func: () => true}));
    if (!result || result.result !== true) throw new Error('unavailable');
    return result.documentId;
  }
  async function operation(token) {
    let tab;
    try { tab = await activeTab(); } catch { return {state: 'inaccessible'}; }
    if (!tab) return {state: 'inaccessible'};
    if (tab.url !== FIXTURE_URL && !leverPostingId(tab.url)) return {state: 'unsupported'};
    if (disposed || token !== generation) return null;
    context = tab;
    let documentId;
    try { documentId = await witness(tab); } catch { return {state: 'inaccessible'}; }
    if (disposed || token !== generation) return null;
    const timestamp = now().toISOString();
    let data;
    try {
      const result = frame(await api.scripting.executeScript({target: {tabId: tab.id, documentIds: [documentId]}, func: extractListing, args: [tab.url, timestamp]}));
      if (!result || result.documentId !== documentId) return {state: 'changed'};
      data = result.result;
    } catch { return {state: 'inaccessible'}; }
    if (disposed || token !== generation) return null;
    const afterRead = await activeTab().catch(() => null);
    if (disposed || token !== generation) return null;
    if (!sameTab(tab, afterRead)) return {state: 'changed'};
    let lastId;
    try { lastId = await witness(tab); } catch { return {state: 'inaccessible'}; }
    if (disposed || token !== generation) return null;
    if (lastId !== documentId) return {state: 'changed'};
    const afterWitness = await activeTab().catch(() => null);
    if (disposed || token !== generation) return null;
    if (!sameTab(tab, afterWitness)) return {state: 'changed'};
    if (data?.kind === 'changed') return {state: 'changed'};
    if (!exactKeys(data, ['kind', 'observation']) || data.kind !== 'preview' || !validObservation(data.observation, timestamp, tab.url)) return {state: 'unverifiable'};
    return {state: 'preview', observation: data.observation, binding: {tabId: tab.id, windowId: tab.windowId, documentId}};
  }
  async function read() {
    if (disposed || busy) return;
    readBeganWithRetry = !!capture && capture === attemptCapture && !!deliveryState?.canRetry && deliveryChecked;
    const token = ++generation; busy = true; observation = null; capture = null; context = null; paint('reading');
    let timer;
    try {
      const deadline = new Promise(resolve => { timer = setTimeout(() => resolve({state: 'timeout'}), timeoutMs); });
      const result = await Promise.race([operation(token).catch(() => ({state: 'unavailable'})), deadline]);
      if (disposed || token !== generation || !result) return;
      busy = false;
      if (result.state === 'timeout') { generation++; context = null; }
      observation = result.observation ?? null;
      if (observation && result.binding) {
        const approved = Object.freeze({...observation, source: Object.freeze({...observation.source})});
        capture = Object.freeze({observation: approved, binding: Object.freeze({...result.binding})});
        observation = approved;
      }
      paint(result.state, observation);
    } finally { clearTimeout(timer); }
  }
  async function act(kind) {
    if (disposed || !client || !deliveryReady || deliveryBusy) return;
    const current = capture, state = deliveryState, previousAttempt = attemptCapture, previousToken = attemptToken;
    if (kind === 'send' && (!current || !state?.canSend || current === attemptCapture)) return;
    if (kind === 'check' && (!attemptToken || (!state?.canCheck && state?.outcome !== 'UNCONFIRMED'))) return;
    if (kind === 'retry' && (!current || current !== attemptCapture || !state?.canRetry || !deliveryChecked)) return;
    if (kind === 'send') {
      let candidate;
      try { candidate = makeOperationId(); } catch { candidate = null; }
      if (!retryId(candidate) || candidate === state?.operationToken || issuedOperations.has(candidate)) {
        deliveryState = {...safeDelivery(!!state?.received, !!state?.canCheck, state?.operationToken ?? null), outcome: 'UNAVAILABLE'}; render(); return;
      }
      issuedOperations.add(candidate); attemptToken = candidate;
      predecessor = previousToken === null ? null : {attempt: candidate, token: previousToken, capture: current, previousAttempt, generation};
    }
    const expectedOperation = attemptToken;
    const token = ++deliverySequence, readToken = generation, permissionAtStart = permissionRevision;
    deliveryBusy = kind; deliveryGeneration = readToken;
    if (kind === 'send') { if (state.received) priorReceipt = true; attemptCapture = current; deliveryState = safeDelivery(); deliveryChecked = false; }
    if (kind === 'retry') { deliveryState = {...safeDelivery(), canCheck: state.canCheck}; deliveryChecked = false; }
    // Starting a new check supersedes the earlier current-slot observation and
    // any retry grant, even if this check later times out or is superseded.
    if (kind === 'check') { deliveryState = {...state, outcome: state.received ? 'RECORDED_FOR_THIS_SEND' : 'UNCONFIRMED', currentSlot: null, canRetry: false, canSend: false, retryToken: null}; deliveryChecked = false; }
    render();
    const presentation = view.deliveryStarted?.(kind);
    const pending = Promise.resolve().then(() => {
      if (kind === 'check') return client.check(expectedOperation);
      if (kind === 'retry' && permissionAtStart !== permissionRevision) return null;
      return kind === 'retry' ? client.retry(current, state.retryToken) : client.send(current, expectedOperation);
    }).catch(() => null);
    const predecessorResult = next => !!predecessor && attemptToken === predecessor.attempt && expectedOperation === predecessor.attempt
      && next?.operationToken === predecessor.token
      && ['PREVIOUS_CHECK_REQUIRED', 'STALE_PREVIEW', 'SUPPORT_UNAVAILABLE'].includes(next.outcome);
    const restorePredecessor = next => {
      const saved = predecessor; predecessor = null;
      attemptCapture = saved.previousAttempt; attemptToken = saved.token;
      priorReceipt ||= next.priorReceived;
      deliveryState = {...next, currentSlot: null, canSend: false, canRetry: false, retryToken: null}; deliveryChecked = false;
      if (next.outcome === 'STALE_PREVIEW' && capture === saved.capture && generation === saved.generation) {
        generation++; busy = false; context = null; capture = null; observation = null; readState = 'stale';
      }
    };
    const settle = result => {
      if (disposed || token !== deliverySequence) return;
      deliveryBusy = null;
      const newerView = generation !== readToken;
      const currentPresentation = newerView ? null : presentation;
      const next = normalizedDelivery(result, kind === 'check');
      const layoutChange = newerView ? 'earlier-delivery' : 'delivery-settlement';
      if (kind === 'check' && predecessorResult(next)) { restorePredecessor(next); render(currentPresentation, layoutChange); return; }
      if (kind === 'check' && newerView) { render(null, layoutChange); return; }
      const stalePrevious = kind === 'send' && next?.outcome === 'STALE_PREVIEW' && next.operationToken === previousToken;
      const previousCheck = kind === 'send' && next?.outcome === 'PREVIOUS_CHECK_REQUIRED' && previousToken !== null && next.operationToken === previousToken;
      const unsupported = next?.outcome === 'SUPPORT_UNAVAILABLE';
      const correlated = !!next && (unsupported
        ? (kind === 'send' || kind === 'retry') && current?.observation.schemaVersion === 2 &&
          next.operationToken === previousToken && next.received === state.received
        : (next.outcome !== 'PREVIOUS_CHECK_REQUIRED' || previousCheck) &&
          (stalePrevious || previousCheck || next.operationToken === expectedOperation));
      if (!correlated) {
        deliveryState = safeDelivery(!!deliveryState?.received, !!deliveryState?.canCheck, deliveryState?.operationToken ?? null);
        if (kind === 'check') deliveryChecked = true;
      } else {
        if (kind === 'send' || kind === 'retry' || kind === 'check' && next.outcome !== 'UNCONFIRMED' && next.outcome !== 'UNAVAILABLE') predecessor = null;
        priorReceipt ||= next.priorReceived;
        if (stalePrevious) { attemptCapture = previousAttempt ?? current; attemptToken = previousToken; }
        if (previousCheck || unsupported) { attemptCapture = previousAttempt; attemptToken = previousToken; }
        deliveryState = next; deliveryChecked = kind === 'check';
        if (permissionAtStart !== permissionRevision) forgetRetry();
        if (next.outcome === 'STALE_PREVIEW' && capture === current && generation === readToken) {
          generation++; busy = false; context = null; capture = null; observation = null; readState = 'stale';
        }
      }
      render(currentPresentation, layoutChange);
    };
    const result = await boundedDelivery(pending, timeoutMs);
    if (disposed || token !== deliverySequence) return;
    if (result.timedOut) {
      deliveryBusy = null;
      if (kind === 'check') deliveryChecked = true;
      if (generation === readToken) render(presentation, 'delivery-settlement');
      else render(null, 'earlier-delivery');
      // Only a correlated Send reply may settle late. A timed-out STATUS can
      // never publish its slot snapshot or retry grant into this view.
      if (kind !== 'check') void pending.then(value => {
        if (kind === 'send' && !disposed && token !== deliverySequence) {
          const next = normalizedDelivery(value);
          if (predecessorResult(next)) {
            deliverySequence++; deliveryBusy = null; restorePredecessor(next);
            render(null, generation !== readToken ? 'earlier-delivery' : 'delivery-settlement');
          }
          return;
        }
        settle(value);
      });
      return;
    }
    settle(result.value);
  }
  function forgetRetry() {
    // A receipt still belongs to its send. A one-use grant cannot outlive
    // permission loss, even if an earlier Check returns after regrant.
    if (!deliveryState?.canRetry) return;
    deliveryState = safeDelivery(false, deliveryState.canCheck, deliveryState.operationToken);
    deliveryChecked = false;
  }
  function refreshPermission(lost = false) {
    if (lost) { permissionRevision++; forgetRetry(); }
    render(null, 'permission');
  }
  function dispose() {
    if (disposed) return;
    disposed = true; generation++; deliverySequence++; busy = false; context = null; capture = null; observation = null;
    for (const [event, handler] of listeners) event.removeListener(handler);
    view.dispose?.();
  }
  return {read, send: () => act('send'), check: () => act('check'), retry: () => act('retry'),
    refreshPermission, dispose};
}

function outlineExtent(doc, element) {
  const style = doc.defaultView.getComputedStyle(element);
  return Math.max(0, (parseFloat(style.outlineWidth) || 0) + (parseFloat(style.outlineOffset) || 0));
}

// On small displays Firefox can crop a toolbar below both reported viewports.
// Use the same visible bottom for keyboard focus and the end of the document.
function toolbarRoom(win) {
  const top = win.mozInnerScreenY;
  if (!Number.isFinite(top)) return null;
  const start = win.screen?.availTop;
  const height = win.screen?.availHeight;
  const room = Math.floor(start + height - top) - 1; // the panel's bottom border
  return Number.isFinite(room) && top >= start && room > 0 ? room : null;
}

function watchToolbarRoom(doc) {
  const win = doc.defaultView;
  const style = doc.documentElement?.style;
  const update = () => {
    const room = toolbarRoom(win);
    if (room) style?.setProperty('--toolbar-room', room + 'px');
    else style?.removeProperty('--toolbar-room');
  };
  update();
  win.addEventListener('resize', update);
  win.visualViewport?.addEventListener('resize', update);
  return () => {
    win.removeEventListener?.('resize', update);
    win.visualViewport?.removeEventListener('resize', update);
  };
}

function viewportHeight(doc) {
  const layout = doc.documentElement?.clientHeight;
  const visual = doc.defaultView.visualViewport?.height;
  const viewport = visual > 0 && layout > 0 ? Math.min(layout, visual) : layout;
  const room = toolbarRoom(doc.defaultView);
  return room && viewport > 0 ? Math.min(room, viewport) : viewport;
}

function focusBounds(doc, focus, status) {
  const rect = focus.getBoundingClientRect();
  const outline = outlineExtent(doc, focus);
  const action = {top: rect.top - outline, bottom: rect.bottom + outline};
  if (!status?.textContent || status.hidden) return action;
  const feedback = status.getBoundingClientRect();
  const top = Math.min(action.top, feedback.top), bottom = Math.max(action.bottom, feedback.bottom);
  return bottom - top <= viewportHeight(doc) ? {top, bottom} : action;
}

function includeBounds(doc, bounds, nodes, outlined = null, clearance = 0) {
  let result = bounds;
  for (const node of nodes) {
    if (!node || node.hidden || node.closest?.('[hidden]')) continue;
    const rect = node.getBoundingClientRect();
    if (!(rect.bottom > rect.top)) continue;
    const outline = node === outlined ? Math.max(clearance, outlineExtent(doc, node)) : 0;
    const combined = {top: Math.min(result.top, rect.top - outline), bottom: Math.max(result.bottom, rect.bottom + outline)};
    if (combined.bottom - combined.top <= viewportHeight(doc)) result = combined;
    else break;
  }
  return result;
}

function revealBounds(doc, {top, bottom}) {
  const viewport = viewportHeight(doc);
  const scroller = doc.scrollingElement;
  if (!viewport || !scroller) return;
  if (top < 0) scroller.scrollTop += Math.floor(top);
  else if (bottom > viewport) scroller.scrollTop += Math.ceil(bottom - viewport);
}

function revealDeliveryResult(doc, focus, status) {
  if (focus.getBoundingClientRect) revealBounds(doc, focusBounds(doc, focus, status));
}

function fitsViewport(doc, bounds) {
  return bounds.bottom > bounds.top && bounds.top >= 0 && bounds.bottom <= viewportHeight(doc);
}

// Reading moves the same button into a compact header. The toolbar can grow
// after that paint, shifting its scroll position even while Read keeps focus.
function followRead(doc, button, status, replacement) {
  const win = doc.defaultView, scroller = doc.scrollingElement;
  const owns = () => !doc.hidden && doc.activeElement === button && doc.hasFocus?.() !== false &&
    doc.getSelection?.()?.isCollapsed !== false;
  if (!scroller || !win.requestAnimationFrame || !owns()) return null;
  const listeners = new AbortController();
  const {signal} = listeners;
  let frame = null, settled = false, feedback = null;
  let height = viewportHeight(doc), top = scroller.scrollTop;
  function cancel() {
    listeners.abort();
    if (frame !== null) win.cancelAnimationFrame(frame);
    frame = null;
  }
  function reveal() {
    if (signal.aborted || frame !== null) return;
    frame = win.requestAnimationFrame(() => {
      frame = null;
      if (!owns() || button.hidden || scroller.scrollTop !== top) return cancel();
      const bounds = button.getBoundingClientRect();
      if (bounds.bottom > bounds.top) {
        const action = focusBounds(doc, button, feedback);
        const identity = replacement && settled && !feedback ? ['role', 'company', 'origin'].map(id => doc.getElementById(id)) : [];
        revealBounds(doc, includeBounds(doc, action, identity));
      }
      top = scroller.scrollTop;
    });
  }
  function moved() {
    if (settled && viewportHeight(doc) !== height) {
      height = viewportHeight(doc);
      top = scroller.scrollTop;
      reveal();
    } else if (scroller.scrollTop !== top) cancel();
  }
  for (const type of ['keydown', 'pointerdown', 'focusin', 'wheel', 'touchmove', 'dragstart']) {
    doc.addEventListener(type, cancel, {capture: true, passive: true, signal});
  }
  doc.addEventListener('selectionchange', () => { if (!owns()) cancel(); }, {signal});
  doc.addEventListener('visibilitychange', () => { if (doc.hidden) cancel(); }, {signal});
  win.addEventListener('blur', cancel, {signal});
  win.addEventListener('scroll', moved, {passive: true, signal});
  win.addEventListener('resize', moved, {signal});
  win.visualViewport?.addEventListener('resize', moved, {signal});
  return {cancel, beforeLayout() {
    if (!owns() || scroller.scrollTop !== top) cancel();
  }, afterLayout() {
    if (!signal.aborted && owns()) top = scroller.scrollTop;
  }, settle(preview) {
    if (signal.aborted || !owns() || scroller.scrollTop !== top) return cancel();
    settled = true;
    feedback = preview ? null : status;
    reveal();
  }};
}

function capturePopupLayout(doc, preview, check, status) {
  const viewport = viewportHeight(doc);
  if (!viewport || !doc.scrollingElement || doc.hasFocus?.() === false) return null;
  const previewBounds = !preview.hidden && preview.getBoundingClientRect?.();
  const previewTop = previewBounds && previewBounds.bottom > Math.max(0, previewBounds.top) &&
    previewBounds.top < viewport ? previewBounds.top : null;
  // A toolbar action can be fully visible even when the preview is offscreen.
  let control = null;
  let feedback = null;
  const focused = doc.activeElement;
  if (focused && focused !== doc.body && focused !== doc.documentElement && !preview.contains?.(focused) && focused.getBoundingClientRect) {
    const bounds = focused.getBoundingClientRect();
    if (bounds.bottom > bounds.top && fitsViewport(doc, focusBounds(doc, focused))) {
      control = focused;
      if (focused === check && !status.hidden && fitsViewport(doc, status.getBoundingClientRect())) feedback = status;
    }
  }
  return previewTop !== null || control ? {previewTop, control, feedback} : null;
}

function restorePopupLayout(doc, preview, anchor) {
  const scroller = doc.scrollingElement;
  let movement = anchor.previewTop === null ? 0 : preview.getBoundingClientRect().top - anchor.previewTop;
  if (anchor.control && doc.activeElement === anchor.control && !anchor.control.closest?.('[hidden]')) {
    const {top, bottom} = focusBounds(doc, anchor.control, anchor.feedback);
    const minimum = bottom - viewportHeight(doc);
    if (minimum <= top && movement < minimum) movement = Math.ceil(minimum);
    else if (minimum <= top && movement > top) movement = Math.floor(top);
  }
  if (movement) scroller.scrollTop += movement;
}

function mountDeliveryPresentation(doc, controls, status, read, readStatus, consent, destination, warning) {
  const win = doc.defaultView;
  const actions = Object.values(controls);
  const pair = consent?.pair, allow = consent?.allow, disclosure = pair?.parentElement;
  const usable = control => !control.hidden && control.getAttribute?.('aria-disabled') !== 'true';
  const compatibility = doc.getElementById('inbox-compatibility');
  const decisionNodes = () => [destination, consent?.feedback,
    compatibility && !compatibility.hidden ? doc.getElementById('identity') : null].filter(Boolean);
  const decisionBounds = (target, feedback, outlined) => {
    const action = focusBounds(doc, target);
    const decision = includeBounds(doc, action, decisionNodes(), outlined);
    // On a very short Odoo popup the permission answer sits between the
    // destination and Send. It can still fit even when the full group cannot.
    return decision === action && feedback ? focusBounds(doc, target, feedback) : decision;
  };
  const recoveryVisible = () => pair && consent?.allowed() && warning && !warning.hidden && !!warning.textContent;
  const recoveryBounds = target => {
    // Both controls use the same keyboard outline. Reserve the currently
    // measured clearance for the other control before its next Tab arrival.
    const clearance = Math.max(outlineExtent(doc, read), outlineExtent(doc, pair));
    const rect = read.getBoundingClientRect();
    const readBounds = {top: rect.top - clearance, bottom: rect.bottom + clearance};
    const group = includeBounds(doc, readBounds, [warning, consent.feedback]);
    if (pair.parentElement?.open) return target === read ? group : focusBounds(doc, pair);
    const combined = includeBounds(doc, group, [pair], pair, clearance);
    if (target === read || combined !== group && combined.bottom >= focusBounds(doc, pair).bottom) return combined;
    return focusBounds(doc, pair);
  };
  let interaction = 0, scrollTop = doc.scrollingElement?.scrollTop, current = null, frame = null;
  let tab = null, tabExpiry = null, pairWasVisible = false, sendPositionOwned = false;
  let travel = null, travelFrame = null;
  let collapse = null, collapseFrame = null;
  const cancelTravel = () => {
    if (travel?.immediate && travel.target === controls.send) sendPositionOwned = false;
    travel = null;
    if (travelFrame !== null) { win.cancelAnimationFrame(travelFrame); travelFrame = null; }
  };
  const cancelCollapse = () => {
    collapse = null;
    if (collapseFrame !== null) { win.cancelAnimationFrame(collapseFrame); collapseFrame = null; }
  };
  const rememberPairVisibility = () => {
    pairWasVisible = !!pair && doc.activeElement === pair && doc.hasFocus?.() !== false &&
      fitsViewport(doc, focusBounds(doc, pair));
  };
  const review = doc.getElementById('review-job-details'), back = doc.getElementById('back-to-decision');
  const detailsHeading = doc.getElementById('details-heading');
  const localDetailsTarget = target => !!target && (target === review || target === back);
  const returnedToDecision = from => from === destination && !!destination && !destination.hidden &&
    destination.getAttribute('tabindex') === '-1' && !!review && !review.hidden;
  const travelNodes = target => localDetailsTarget(target) ? [target]
    : target === controls.send ? [target, ...decisionNodes()] : [read, warning, consent.feedback, pair];
  const geometry = (nodes, position) => nodes.map(node => {
    if (!node || node.hidden || node.closest?.('[hidden]')) return null;
    const {top, bottom} = node.getBoundingClientRect();
    return [top + position, bottom + position];
  });
  const unchanged = (before, after) => before.every((box, index) => box === null ? after[index] === null :
    after[index] && box.every((edge, side) => Math.abs(edge - after[index][side]) <= 0.5));
  const acceptTravelScroll = position => {
    if (!travel?.immediate || !travel.departed || !unchanged(travel.geometry, geometry(travel.nodes, position)) ||
        viewportHeight(doc) !== travel.height) return false;
    if (position === travel.position) return true;
    if (travel.closed || travel.position !== travel.startScroll) return false;
    const {initial, height} = travel;
    const targetBounds = focusBounds(doc, travel.target);
    // Sequential focus can stop at an integer offset just short of the
    // measured fractional bottom edge of the collapsed recovery summary.
    const fractionalSummary = travel.target === pair && travel.from === read && !disclosure?.open && recoveryVisible() &&
      targetBounds.top >= 0 && targetBounds.bottom > height && targetBounds.bottom < height + 1;
    // WebKit can stop after exposing the button box and leave its outline clipped.
    const returning = travel.target === controls.send && returnedToDecision(travel.from);
    const detailsBoxVisible = (localDetailsTarget(travel.target) || returning) &&
      fitsViewport(doc, travel.target.getBoundingClientRect());
    if (fitsViewport(doc, initial) || !fitsViewport(doc, targetBounds) && !fractionalSummary && !detailsBoxVisible ||
        !(initial.top < 0 && position < travel.startScroll || initial.bottom > height && position > travel.startScroll)) return false;
    travel.position = position;
    return true;
  };
  const readScroll = () => {
    const position = doc.scrollingElement?.scrollTop;
    if (scrollTop !== position) {
      if (acceptTravelScroll(position) || acceptCollapseScroll(position)) { scrollTop = position; return; }
      cancelTravel();
      cancelCollapse();
      scrollTop = position;
      interaction++;
      sendPositionOwned = false;
      rememberPairVisibility();
    }
  };
  const snapshot = (element, feedback = element === read ? readStatus : status, permission = false) =>
    ({element, interaction, feedback, permission});
  const moveFocus = (target, feedback, permission) => {
    target.focus({preventScroll: true});
    scrollTop = doc.scrollingElement?.scrollTop;
    return snapshot(target, feedback, permission);
  };
  const presentsResult = element => element === status || actions.includes(element);
  const changedReadPosition = position => position?.element === read && !position.permission && position.feedback !== readStatus;
  const recoveringReadPosition = position => changedReadPosition(position) || position?.permissionFallback;
  const selectingText = () => doc.getSelection?.()?.isCollapsed === false;
  const owns = position => {
    readScroll();
    // A selection may be observable at paint or readback before its event.
    // Retire this permission handoff even if that selection later collapses.
    if (position?.permissionFallback && selectingText()) {
      if (current === position) {
        interaction++;
        clear();
      }
      return false;
    }
    return position && position.interaction === interaction &&
      !doc.hidden && doc.activeElement === position.element && doc.hasFocus?.() !== false &&
      (!presentsResult(position.element) && !recoveringReadPosition(position) || !selectingText());
  };
  const clear = () => {
    current = null;
    if (frame !== null) { win.cancelAnimationFrame(frame); frame = null; }
  };
  const schedule = position => {
    if (!owns(position) || !win.requestAnimationFrame || frame !== null) return;
    frame = win.requestAnimationFrame(() => {
      frame = null;
      if (current !== position || !owns(position)) return;
      const target = position.element;
      if (target.hidden || target.closest?.('[hidden]')) return;
      if (position.decision) {
        if (!available(target) || !immediateTarget(read, target, false)) return;
        revealBounds(doc, decisionBounds(target, position.permission ? position.feedback : null));
      } else if (changedReadPosition(position) && recoveryVisible()) revealBounds(doc, recoveryBounds(target));
      else revealDeliveryResult(doc, target, position.feedback);
      scrollTop = doc.scrollingElement?.scrollTop;
      rememberPairVisibility();
    });
  };
  const forgetTab = () => {
    tab = null;
    if (tabExpiry !== null) { win.clearTimeout(tabExpiry); tabExpiry = null; }
  };
  const expireTab = () => {
    if (travel?.physicalReverse && !travel.arrived) cancelTravel();
    forgetTab();
  };
  // Selection can precede selectionchange. Check it at settlement and paint
  // as well as retiring the pending reveal when the event arrives.
  const leaveAction = () => {
    cancelTravel();
    cancelCollapse();
    forgetTab();
    if (doc.activeElement === controls.send) sendPositionOwned = false;
    // A render can clear the queued frame while the action still owns
    // its original position. Invalidate that position as well.
    if (presentsResult(doc.activeElement) || recoveringReadPosition(current) && current.element === doc.activeElement) {
      interaction++;
      clear();
    }
  };
  const selectionChanged = () => { if (selectingText()) leaveAction(); };
  // The legacy Tab marker owns immediate delivery presentation only. Firefox
  // can finish sequential focus in a later task. Its matching key release may
  // reveal that destination once, without acquiring a position for settlement.
  const localTabTarget = (from, backwards) => {
    const order = [...doc.querySelectorAll('button, summary')].filter(element =>
      !element.disabled && !(element.tabIndex < 0) && !element.closest('[hidden]'));
    if (detailsHeading && from === detailsHeading && !backwards) return back;
    if (returnedToDecision(from) && !backwards) return controls.send;
    const index = order.indexOf(from);
    return index < 0 ? null : order[index + (backwards ? -1 : 1)];
  };
  const travelTargetUsable = target => consent?.allowed() && actions.includes(target) &&
    usable(target) && !target.disabled && !(target.tabIndex < 0) && !target.closest('[hidden]') && target.isConnected;
  const immediateTarget = (from, target, backward) =>
    (localDetailsTarget(target) && (!consent || consent.allowed()) && localTabTarget(from, backward) === target) ||
    (!backward && (from === read || returnedToDecision(from)) && target === controls.send &&
      destination && !destination.hidden && (!consent || consent.allowed())) ||
    (recoveryVisible() && (backward ? from === pair && target === read : from === read && target === pair));
  const available = target => target && usable(target) && !target.disabled && !(target.tabIndex < 0) &&
    !target.closest('[hidden]') && target.isConnected;
  const plainKey = event => event.isTrusted && !event.defaultPrevented && !event.isComposing &&
    !event.altKey && !event.ctrlKey && !event.metaKey;
  const scrollLimit = () => {
    const scroller = doc.scrollingElement;
    return scroller?.scrollHeight - (scroller?.clientHeight ?? doc.documentElement?.clientHeight);
  };
  const ownsCollapse = ticket => doc.activeElement === pair && doc.hasFocus?.() && !doc.hidden && !selectingText() &&
    pair.parentElement === disclosure && available(pair) && viewportHeight(doc) === ticket.height &&
    consent.description().id === ticket.grant && !ticket.press.defaultPrevented &&
    !ticket.release?.defaultPrevented && !ticket.click?.defaultPrevented;
  const acceptCollapseScroll = position => {
    if (!collapse?.click || disclosure.open || !ownsCollapse(collapse) || collapse.position !== collapse.startScroll) return false;
    // Closing a long disclosure can clamp the document to its new maximum
    // before either the toggle or the corresponding scroll notice arrives.
    const maximum = scrollLimit();
    if (!(maximum >= 0 && maximum < collapse.maximum && position < collapse.startScroll && Math.abs(position - maximum) < 1)) return false;
    collapse.position = position;
    return true;
  };
  const beginCollapse = (event, from) => {
    const activation = event.key === 'Enter' && (event.code === 'Enter' && event.location === 0 ||
      event.code === 'NumpadEnter' && event.location === 3) || event.key === ' ' && event.code === 'Space' && event.location === 0;
    if (!activation || event.repeat || event.shiftKey || !disclosure?.open || from !== pair || event.target !== pair ||
        doc.hidden || selectingText() || !available(pair) || !doc.scrollingElement || !win.requestAnimationFrame) return false;
    readScroll();
    clear();
    collapse = {press: event, startScroll: scrollTop, position: scrollTop, maximum: scrollLimit(), height: viewportHeight(doc),
      grant: consent.description().id};
    return true;
  };
  const scheduleCollapse = () => {
    if (!collapse?.release || !collapse.toggled || collapseFrame !== null) return;
    const ticket = collapse;
    collapseFrame = win.requestAnimationFrame(() => {
      collapseFrame = null;
      readScroll();
      if (collapse !== ticket) return;
      collapse = null;
      if (disclosure.open || !ownsCollapse(ticket) || scrollTop !== ticket.position) return;
      const bounds = pair.getBoundingClientRect();
      if (bounds.bottom > bounds.top) revealBounds(doc, focusBounds(doc, pair));
      scrollTop = doc.scrollingElement?.scrollTop;
      rememberPairVisibility();
    });
  };
  const releaseCollapse = event => {
    if (!collapse) return;
    const {press} = collapse;
    if (collapse.release || !plainKey(event) || event.repeat || event.shiftKey || event.target !== pair ||
        event.key !== press.key || event.code !== press.code || event.location !== press.location || !ownsCollapse(collapse)) return cancelCollapse();
    collapse.release = event;
    scheduleCollapse();
  };
  const disclosureClick = event => {
    if (travel?.physicalReverse) cancelTravel();
    if (!collapse) return;
    if (collapse.click || !event.isTrusted || event.defaultPrevented || event.target !== pair || event.detail !== 0 ||
        event.button !== 0 || !disclosure.open || !ownsCollapse(collapse)) return cancelCollapse();
    collapse.click = event;
  };
  const disclosureToggled = event => {
    if (event.target !== disclosure) return;
    if (travel?.physicalReverse) cancelTravel();
    if (!collapse) return;
    if (collapse.toggled || !collapse.click || !event.isTrusted || disclosure.open || !ownsCollapse(collapse) ||
        event.oldState && event.oldState !== 'open' || event.newState && event.newState !== 'closed') return cancelCollapse();
    collapse.toggled = true;
    readScroll();
    scheduleCollapse();
  };
  const physicalRecovery = () => recoveryVisible() && warning.isConnected && !warning.closest('[hidden]') &&
    consent.feedback.isConnected && !consent.feedback.closest('[hidden]') && consent.description().state === 'allowed' &&
    pair.parentElement === disclosure && !disclosure?.open && available(pair) && available(read) && localTabTarget(pair, true) === read;
  const validTarget = ticket => ticket.immediate ? available(ticket.target) &&
    immediateTarget(ticket.from, ticket.target, ticket.event.shiftKey) && (!ticket.physicalReverse ||
      physicalRecovery() && consent.description().id === ticket.grant && warning.textContent === ticket.warningText) :
    travelTargetUsable(ticket.target);
  const finishImmediate = ticket => {
    if (travel !== ticket) return;
    readScroll();
    if (travel !== ticket || !acceptTravelScroll(ticket.position) || ticket.event.defaultPrevented ||
        ticket.release?.defaultPrevented || ticket.shiftRelease?.defaultPrevented || doc.activeElement !== ticket.target ||
        !doc.hasFocus?.() || doc.hidden || selectingText() || !validTarget(ticket)) return cancelTravel();
    if (!ticket.release) {
      // The first Read-to-Send focus can paint before the browser scrolls.
      // Keep that one native adjustment eligible until the same Tab releases.
      if (ticket.from !== read || ticket.target !== controls.send) ticket.closed = true;
      return;
    }
    ticket.closed = true;
    travel = null;
    const target = ticket.target;
    if (target === controls.send) {
      revealBounds(doc, decisionBounds(target));
      sendPositionOwned = true;
      // Only a completed immediate travel owns this decision on later reflow.
      current = {...snapshot(target), decision: true};
    } else if (localDetailsTarget(target)) revealBounds(doc, focusBounds(doc, target));
    else revealBounds(doc, recoveryBounds(target));
    scrollTop = doc.scrollingElement?.scrollTop;
    rememberPairVisibility();
  };
  const keyDown = event => {
    // Any newer key retires the previous automatic position, even when its
    // default action is prevented. A genuine Tab can start new travel below.
    cancelCollapse();
    if (current?.decision || recoveringReadPosition(current)) leaveAction();
    else {
      cancelTravel();
      forgetTab();
    }
    if (!plainKey(event) || !doc.hasFocus?.()) return;
    const from = doc.activeElement;
    if (beginCollapse(event, from)) return;
    const physicalReverse = event.key === 'Unidentified' && event.shiftKey && event.code === 'Tab' && event.location === 0 &&
      !event.repeat && from === pair && event.target === from && doc.querySelectorAll && physicalRecovery();
    if (event.key !== 'Tab' && !physicalReverse) return;
    // An ambiguous press never enters the general native Tab marker.
    if (!physicalReverse) tab = {event, from};
    if (!event.repeat && event.code === 'Tab' && event.target === from && !doc.hidden && !selectingText() &&
        doc.querySelectorAll && win.requestAnimationFrame) {
      const target = localTabTarget(from, event.shiftKey);
      const startScroll = doc.scrollingElement?.scrollTop;
      if (available(target) && immediateTarget(from, target, event.shiftKey)) {
        const nodes = travelNodes(target);
        travel = {event, from, target, startScroll, position: startScroll, immediate: true,
          nodes, geometry: geometry(nodes, startScroll), initial: focusBounds(doc, target), height: viewportHeight(doc)};
        if (physicalReverse) Object.assign(travel, {physicalReverse: true, grant: consent.description().id, warningText: warning.textContent});
      } else if (!physicalReverse && consent && travelTargetUsable(target)) travel = {event, from, target, startScroll};
    }
    // Native sequential focus can follow key dispatch, but a later task must
    // not use this key to explain an unrelated focus restoration.
    tabExpiry = win.setTimeout(expireTab, 0);
  };
  const focusDeparted = event => {
    cancelCollapse();
    if (!travel) return;
    if (travel.departed || !event.isTrusted || event.target !== travel.from || event.relatedTarget !== travel.target ||
        !doc.hasFocus?.() || doc.hidden || selectingText() || travel.event.defaultPrevented) cancelTravel();
    else travel.departed = true;
  };
  const keyUp = event => {
    releaseCollapse(event);
    if (travel) {
      if (event.key === 'Shift' && travel.event.shiftKey && !travel.shiftRelease && event.isTrusted &&
          !event.defaultPrevented && event.target === doc.activeElement && (!travel.physicalReverse ||
            plainKey(event) && !event.repeat && (event.code === 'ShiftLeft' || event.code === 'ShiftRight') &&
              travel.arrived && event.target === travel.target && validTarget(travel))) {
        // Reverse travel can release Shift before releasing Tab.
        travel.shiftRelease = event;
      } else if (event.key === 'Tab' && event.code === travel.event.code && event.location === travel.event.location &&
          event.isTrusted && !event.defaultPrevented && !event.isComposing && !event.altKey && !event.ctrlKey && !event.metaKey &&
          (!travel.physicalReverse || !event.repeat) &&
          event.shiftKey === (travel.event.shiftKey && !travel.shiftRelease) && !travel.shiftRelease?.defaultPrevented && !travel.release && travel.arrived &&
          event.target === travel.target && doc.activeElement === travel.target && doc.hasFocus?.() && !doc.hidden &&
          !selectingText() && !travel.event.defaultPrevented && validTarget(travel) && win.requestAnimationFrame) {
        const completed = travel;
        completed.release = event;
        if (completed.immediate) {
          readScroll();
          if (travel === completed) {
            completed.closed = true;
            if (travelFrame === null) travelFrame = win.requestAnimationFrame(() => { travelFrame = null; finishImmediate(completed); });
          }
          forgetTab();
          return;
        }
        travelFrame = win.requestAnimationFrame(() => {
          travelFrame = null;
          if (travel !== completed) return;
          readScroll();
          if (travel !== completed) return;
          travel = null;
          if (completed.event.defaultPrevented || completed.release.defaultPrevented || completed.shiftRelease?.defaultPrevented ||
              doc.activeElement !== completed.target ||
              !doc.hasFocus?.() || doc.hidden || selectingText() || !travelTargetUsable(completed.target)) return;
          const bounds = completed.target.getBoundingClientRect();
          if (bounds.bottom <= bounds.top) return;
          revealDeliveryResult(doc, completed.target, status);
          scrollTop = doc.scrollingElement?.scrollTop;
        });
      } else cancelTravel();
    }
    if (event.key === 'Tab') forgetTab();
  };
  const focusChanged = event => {
    cancelCollapse();
    const target = doc.activeElement;
    const navigated = tab && !tab.event.defaultPrevented && event.isTrusted &&
      event.target === target && target !== tab.from && doc.hasFocus?.();
    const immediateCandidate = travel?.immediate;
    if (travel) {
      // Firefox's later sequential arrival retains its existing button-only
      // reveal. It never acquires the immediate decision's position ownership.
      if (travel.immediate && !navigated && consent && travel.target === controls.send) travel.immediate = false;
      if ((travel.immediate ? !navigated && !travel.physicalReverse : navigated) || !travel.departed || travel.arrived || !event.isTrusted || event.target !== travel.target ||
          event.relatedTarget !== travel.from || target !== travel.target || !doc.hasFocus?.() || doc.hidden ||
          selectingText() || travel.event.defaultPrevented || !validTarget(travel)) cancelTravel();
      else {
        travel.arrived = true;
        // Native focus can scroll synchronously before focusin; its subsequent
        // scroll event does not represent a second reading gesture.
        travel.nativeScrollPending = travel.startScroll !== doc.scrollingElement?.scrollTop;
        if (travel.immediate) {
          const arrived = travel;
          if (!acceptTravelScroll(doc.scrollingElement?.scrollTop)) cancelTravel();
          else travelFrame = win.requestAnimationFrame(() => { travelFrame = null; finishImmediate(arrived); });
        }
      }
    }
    forgetTab();
    interaction++;
    scrollTop = doc.scrollingElement?.scrollTop;
    sendPositionOwned = target === controls.send && !immediateCandidate;
    rememberPairVisibility();
    clear();
    if (navigated && !immediateCandidate && (actions.includes(target) || target === allow || target === pair)) {
      current = snapshot(target, target === pair ? null : target === allow ? consent.feedback : status);
      schedule(current);
    }
  };
  const scrolled = () => {
    readScroll();
    if (!travel) return;
    if (travel.immediate) {
      if (travel.position !== travel.startScroll) {
        if (travel.scrollNotified) cancelTravel();
        else travel.scrollNotified = true;
      }
      return;
    }
    if (travel.arrived && travel.nativeScrollPending) travel.nativeScrollPending = false;
    else cancelTravel();
  };
  const resize = () => {
    if (collapse && viewportHeight(doc) !== collapse.height) cancelCollapse();
    readScroll();
    // A disclosure that fit before resize can need a reveal without a new Tab.
    if (pairWasVisible && doc.activeElement === pair) {
      clear();
      current = snapshot(pair, null);
    }
    schedule(current);
  };
  const blur = () => { interaction++; pairWasVisible = false; sendPositionOwned = false; cancelTravel(); cancelCollapse(); forgetTab(); clear(); };
  const visibilityChanged = () => { if (doc.hidden) blur(); };
  doc.addEventListener?.('keydown', keyDown, true);
  doc.addEventListener?.('keyup', keyUp, true);
  doc.addEventListener?.('pointerdown', leaveAction, true);
  doc.addEventListener?.('selectionchange', selectionChanged);
  doc.addEventListener?.('focusin', focusChanged);
  doc.addEventListener?.('focusout', focusDeparted);
  doc.addEventListener?.('click', disclosureClick, true);
  doc.addEventListener?.('toggle', disclosureToggled, true);
  for (const type of ['wheel', 'touchmove', 'dragstart']) doc.addEventListener?.(type, leaveAction, true);
  doc.addEventListener?.('visibilitychange', visibilityChanged);
  win.addEventListener('blur', blur);
  win.addEventListener('scroll', scrolled, {passive: true});
  win.addEventListener('resize', resize);
  win.visualViewport?.addEventListener('resize', resize);
  return {
    started(kind) {
      cancelTravel();
      cancelCollapse();
      readScroll();
      const element = controls[kind];
      current = !doc.hidden && doc.activeElement === element && doc.hasFocus?.() !== false ? snapshot(element) : null;
      schedule(current);
      // The action still owns its settlement if focus initially stayed elsewhere.
      return {kind, position: current};
    },
    beforeRender(transition, layoutChange, permissionFeedback, readAgain) {
      cancelTravel();
      cancelCollapse();
      let focus = null;
      const target = doc.activeElement;
      if (layoutChange === 'document-change' && consent && (doc.hidden || selectingText())) {
        forgetTab();
        clear();
        return null;
      }
      const retainPermission = current?.permission && !!layoutChange;
      const retainChangedRead = layoutChange && changedReadPosition(current);
      const retainAction = (transition || layoutChange === 'earlier-delivery' || layoutChange === 'delivery-settlement') &&
        actions.includes(current?.element);
      const retainDisclosure = layoutChange && current && (current.element === pair || current.element === allow);
      if (permissionFeedback && doc.hasFocus?.() !== false &&
          (actions.includes(target) || target === status || target === readAgain)) {
        const reveal = owns(current);
        focus = {...snapshot(target, permissionFeedback, true), permissionLoss: true, reveal};
      } else if (layoutChange === 'document-change' && actions.includes(target) && doc.hasFocus?.() !== false) {
        readScroll();
        // A disappearing Send still needs a keyboard fallback, but a prior
        // scroll or gesture has retired its automatic reveal.
        focus = {...snapshot(target), reveal: target !== controls.send || sendPositionOwned};
      } else if (owns(transition?.position)) focus = transition.position;
      else if ((retainAction || retainPermission || retainDisclosure || retainChangedRead) && owns(current)) focus = current;
      forgetTab();
      clear();
      return focus;
    },
    replacement(focus, sectionHidden) {
      if (!focus || focus.permissionLoss || doc.hasFocus?.() === false) return;
      const target = focus.element;
      if (doc.activeElement !== target && doc.activeElement !== doc.body) return;
      if (target === read || target === allow || target === pair || (!sectionHidden && usable(target))) return;
      return sectionHidden ? read : actions.find(usable) ?? (status.hidden ? read : status);
    },
    settle(transition, focus, next, layoutChange, readWarning) {
      const target = focus.element;
      if (doc.hasFocus?.() === false || (doc.activeElement !== target && doc.activeElement !== doc.body)) return;
      if (focus.permissionLoss) {
        if (focus.reveal) {
          current = {...moveFocus(read, focus.feedback, true), permissionFallback: true};
          schedule(current);
        } else read.focus({preventScroll: true});
        return;
      }
      if (next === read && readWarning && focus.reveal === false) {
        read.focus({preventScroll: true});
        return;
      }
      current = focus;
      if (next) {
        // A timeout may be followed by a late settlement for this action.
        current = moveFocus(next, next === read ? readWarning || readStatus : status);
        if (transition) transition.position = current;
      }
      // Even if focus survives, the new result can wrap after a resize frame ran.
      if (transition || focus.permission || next || changedReadPosition(focus) || layoutChange === 'earlier-delivery' || layoutChange === 'delivery-settlement' ||
          layoutChange && (target === allow || target === pair)) schedule(current);
    },
    revealDecision() {
      const focused = focusBounds(doc, destination);
      const decision = decisionBounds(controls.send, consent?.feedback, destination);
      revealBounds(doc, decision.top <= focused.top && decision.bottom >= focused.bottom ? decision : focused);
      scrollTop = doc.scrollingElement?.scrollTop;
      rememberPairVisibility();
    },
    layoutScrollSettled() {
      scrollTop = doc.scrollingElement?.scrollTop;
      rememberPairVisibility();
    },
    permissionStarted(target) {
      cancelTravel();
      cancelCollapse();
      readScroll();
      return doc.activeElement === target && doc.hasFocus?.() !== false ? snapshot(target) : null;
    },
    ownsPermission: owns,
    permissionPending(position, feedback) {
      cancelTravel();
      cancelCollapse();
      if (!owns(position)) return;
      current = snapshot(position.element, feedback, true);
      schedule(current);
    },
    ownsFocused(target) { return current?.element === target && owns(current); },
    permissionReturned(target, feedback, reveal) {
      cancelTravel();
      cancelCollapse();
      if (reveal) {
        current = moveFocus(target, feedback, true);
        // The permission prompt can leave Send visible while the local inbox
        // and upgrade warning are just above the viewport.
        if (target === controls.send && available(target) && immediateTarget(read, target, false)) {
          current.decision = true;
        }
        schedule(current);
      } else {
        target.focus({preventScroll: true});
      }
    },
    dispose() {
      cancelTravel();
      cancelCollapse();
      forgetTab();
      clear();
      doc.removeEventListener?.('keydown', keyDown, true);
      doc.removeEventListener?.('keyup', keyUp, true);
      doc.removeEventListener?.('pointerdown', leaveAction, true);
      doc.removeEventListener?.('selectionchange', selectionChanged);
      doc.removeEventListener?.('focusin', focusChanged);
      doc.removeEventListener?.('focusout', focusDeparted);
      doc.removeEventListener?.('click', disclosureClick, true);
      doc.removeEventListener?.('toggle', disclosureToggled, true);
      for (const type of ['wheel', 'touchmove', 'dragstart']) doc.removeEventListener?.(type, leaveAction, true);
      doc.removeEventListener?.('visibilitychange', visibilityChanged);
      win.removeEventListener?.('blur', blur);
      win.removeEventListener?.('scroll', scrolled);
      win.removeEventListener?.('resize', resize);
      win.visualViewport?.removeEventListener('resize', resize);
    },
  };
}

// The cue is only a reading aid. When a name needs shortening, keep the
// unabridged value in the selectable details from the same observation.
const roleCueLimit = 46;
function mountObservation(doc, preview) {
  const panel = doc.getElementById('read-panel'), identity = doc.getElementById('identity');
  const fields = Object.fromEntries(['title', 'employer', 'source', 'url', 'time', 'excerpt'].map(key => [key, doc.getElementById(key)]));
  const cue = Object.fromEntries(['role', 'company', 'origin', 'read-time'].map(key => [key, doc.getElementById(key)]));
  function name(key, field, text, limit) {
    const letters = Array.from(text);
    doc.getElementById('full-' + field).hidden = letters.length <= limit;
    cue[key].textContent = letters.length > limit ? letters.slice(0, limit).join('').trimEnd() + '…' : text;
  }
  return observation => {
    preview.hidden = !observation;
    const lever = observation?.schemaVersion === 2;
    const compatibility = doc.getElementById('inbox-compatibility');
    if (compatibility) compatibility.hidden = !lever;
    const limit = doc.getElementById('excerpt-limit');
    if (limit) limit.hidden = lever;
    if (identity) {
      identity.hidden = !observation;
      panel.setAttribute('data-preview', String(!!observation));
      if (observation) {
        name('role', 'title', observation.title, roleCueLimit);
        name('company', 'employer', lever ? 'Employer not captured' : observation.employer ?? 'Employer not identified', 28);
        cue.origin.textContent = lever ? 'Lever · jobs.lever.co' : `Odoo Recruitment · Job ${observation.source.listingId}`;
        cue['read-time'].setAttribute('datetime', observation.observedAt);
        cue['read-time'].textContent = `Read ${observation.observedAt.slice(11, 19)} UTC`;
      } else {
        for (const element of Object.values(cue)) element.textContent = '';
        cue['read-time'].removeAttribute?.('datetime');
      }
    }
    if (!observation) {
      for (const field of Object.values(fields)) field.textContent = '';
      return;
    }
    fields.title.textContent = observation.title;
    fields.employer.textContent = lever ? 'Employer not captured.' : observation.employer ?? 'Employer not identified on this listing.';
    fields.source.textContent = `${lever ? 'Lever' : 'Odoo Recruitment'} · Job ${observation.source.listingId}`;
    fields.url.textContent = observation.source.originalUrl;
    fields.time.textContent = `${observation.observedAt} (UTC)`;
    fields.excerpt.textContent = lever ? 'Description not captured. Return to the job page to read it.' : observation.excerpt ?? 'Excerpt unavailable.';
  };
}

function mountJobDecision(doc, presentation, send, destination, consent) {
  const get = id => doc.getElementById(id);
  const review = get('review-job-details'), back = get('back-to-decision'), heading = get('details-heading');
  const role = get('full-title'), source = get('source'), job = get('job-identity'), jobId = get('job-id');
  const address = get('url'), time = get('time');
  if (!review || !back || !heading || !destination || !job || !jobId) return null;
  const win = doc.defaultView;
  const actions = [review, back];
  const keys = new Map();
  const position = () => doc.scrollingElement?.scrollTop;
  const selected = () => doc.getSelection?.()?.isCollapsed === false;
  const visible = node => node.isConnected && !node.hidden && !node.closest?.('[hidden]');
  let current = null, pointer = null, movement = 0;
  const decisionAvailable = () => current && (!consent || consent.allowed()) && visible(send) &&
    send.getAttribute('aria-disabled') !== 'true' && !(send.tabIndex < 0) &&
    !doc.hidden && doc.hasFocus?.() !== false;
  const available = () => decisionAvailable() && !selected();
  const mark = target => ({capture: current, target, movement, position: position()});
  const live = input => input?.movement === movement && !input.finished;
  const owns = input => live(input) && input.capture === current && input.position === position();
  const activation = event => event.key === 'Enter' || event.key === ' ';
  const keyDown = event => {
    if (!event.isTrusted || !activation(event)) return;
    const origin = keys.get(event.key);
    if (event.repeat) {
      if (!origin) keys.set(event.key, {});
      else origin.finished = true;
      if (actions.includes(event.target) || event.target === send && actions.includes(origin?.target)) event.preventDefault();
      return;
    }
    const valid = actions.includes(event.target) && doc.activeElement === event.target && available() &&
      !event.defaultPrevented && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
    keys.set(event.key, valid ? mark(event.target) : {target: event.target});
  };
  const keyUp = event => {
    if (!event.isTrusted || !activation(event)) return;
    const input = keys.get(event.key);
    // Native Space activation follows keyup in the same task.
    win.setTimeout(() => { if (keys.get(event.key) === input) keys.delete(event.key); }, 0);
  };
  const pointerDown = event => {
    if (!event.isTrusted) return;
    // Native pointer focus can collapse an existing selection after pointerdown.
    // Any new selection during the gesture still interrupts local navigation.
    pointer = event.isPrimary && event.button === 0 && actions.includes(event.target) && decisionAvailable()
      ? {...mark(event.target), id: event.pointerId, released: false} : null;
  };
  const pointerUp = event => {
    if (!event.isTrusted) return;
    if (!pointer || !event.isPrimary || event.button !== 0 || event.target !== pointer.target ||
        event.pointerId !== pointer.id || !owns(pointer) || !available()) pointer = null;
    else pointer.released = true;
  };
  const interrupt = () => { pointer = null; movement++; };
  const selectionChanged = () => { if (selected()) interrupt(); };
  const inputMoved = changed => [pointer, ...keys.values()].some(input => live(input) && changed(input));
  const focusChanged = event => { if (inputMoved(input => event.target !== input.target)) interrupt(); };
  const scrolled = () => {
    const top = position();
    if (inputMoved(input => input.position !== top)) interrupt();
  };
  const activate = (event, control, target) => {
    if (!event.isTrusted || !available() || !visible(control) || !visible(target)) return;
    if (event.detail > 0) {
      if (!pointer?.released || pointer.target !== control || !owns(pointer)) return;
      pointer = null;
    } else {
      if (event.detail !== 0 || doc.activeElement !== control ||
          [...keys.values()].some(input => input.target !== control || !owns(input))) return;
    }
    for (const input of keys.values()) input.finished = true;
    const visit = mark(target);
    target.focus({preventScroll: true});
    if (doc.activeElement !== target || !owns(visit) || !available() || !visible(target)) return;
    if (target === destination) presentation.revealDecision();
    else {
      const headingBounds = focusBounds(doc, heading);
      const title = role.getBoundingClientRect();
      const readingEnd = headingBounds.top + viewportHeight(doc);
      // When the title exceeds the available room, start reading at the heading.
      const bounds = title.bottom > title.top && title.bottom > readingEnd
        ? {top: headingBounds.top, bottom: readingEnd}
        : includeBounds(doc, headingBounds, [role, job, address, time, back]);
      revealBounds(doc, bounds);
      presentation.layoutScrollSettled();
    }
  };
  const open = event => activate(event, review, heading);
  const close = event => activate(event, back, destination);
  const inputListeners = {keydown: keyDown, keyup: keyUp, pointerdown: pointerDown, pointerup: pointerUp,
    pointercancel: interrupt, wheel: interrupt, touchmove: interrupt, dragstart: interrupt,
    focusin: focusChanged, selectionchange: selectionChanged, visibilitychange: interrupt};
  for (const [type, listener] of Object.entries(inputListeners)) doc.addEventListener(type, listener, true);
  win.addEventListener('blur', interrupt);
  win.addEventListener('scroll', scrolled);
  review.addEventListener('click', open);
  back.addEventListener('click', close);
  const render = (observation, eligible) => {
    const next = eligible ? observation : null;
    if (next === current) return;
    current = next;
    interrupt();
    review.hidden = back.hidden = job.hidden = !current;
    for (const target of [heading, destination]) {
      if (current) target.setAttribute('tabindex', '-1');
      else target.removeAttribute('tabindex');
    }
    jobId.textContent = current?.source.listingId ?? '';
    if (observation?.schemaVersion === 2) {
      role.hidden = !current && Array.from(observation.title).length <= roleCueLimit;
      source.textContent = current ? 'Lever' : `Lever · Job ${observation.source.listingId}`;
    }
  };
  return {render, dispose() {
    render(null, false);
    for (const [type, listener] of Object.entries(inputListeners)) doc.removeEventListener(type, listener, true);
    win.removeEventListener('blur', interrupt);
    win.removeEventListener('scroll', scrolled);
    review.removeEventListener('click', open);
    back.removeEventListener('click', close);
    keys.clear();
  }};
}

function showFeedback(element, text, described, announcement = element, updateMode = false) {
  const updating = element.textContent !== text;
  if (!updating && !updateMode) return;
  // Firefox ignores a live paragraph in the toolbar even as a description.
  // Leave the visible text plain when focus itself will convey the update.
  if (described) {
    for (const name of ['role', 'aria-live', 'aria-atomic']) announcement.removeAttribute?.(name);
  } else if (announcement.getAttribute?.('role') !== 'status') {
    announcement.setAttribute?.('role', 'status');
    announcement.setAttribute?.('aria-live', 'polite');
    announcement.setAttribute?.('aria-atomic', 'true');
  }
  if (updating) element.textContent = text;
}

function setDescription(control, ids) {
  if ((control.getAttribute?.('aria-describedby') ?? '') === ids) return;
  if (ids) control.setAttribute('aria-describedby', ids);
  else control.removeAttribute?.('aria-describedby');
}

function withoutResult(ids) {
  return ids.split(' ').filter(id => id !== 'delivery-message').join(' ');
}

// A changing description on the focused action is a second speech path
// alongside the live result. Keep its stable context during the update,
// then make the full result available on the next visit to that action.
function deliveryDescriptions(doc) {
  let deferred = null;
  function restore() {
    if (!deferred || deferred.control === doc.activeElement) return;
    deferred.control.setAttribute('aria-describedby', deferred.ids);
    deferred = null;
  }
  doc.addEventListener?.('focusin', restore);
  doc.addEventListener?.('focusout', restore);
  return {
    describeNow(control, ids) {
      if (deferred?.control === control) deferred = null;
      setDescription(control, ids);
    },
    describe(control, ids, updating, notify = false) {
      restore();
      const focused = doc.activeElement === control;
      if (focused && (updating || notify || deferred?.control === control) && ids.includes('delivery-message')) {
        // A notification already includes the previous-send cue. A shortened
        // description can speak that cue separately, even on a passive render.
        const deferAll = notify || (deferred?.control === control && deferred.deferAll);
        deferred = {control, ids, deferAll};
        ids = deferAll ? '' : withoutResult(ids);
      } else if (deferred?.control === control) deferred = null;
      setDescription(control, ids);
    },
    dispose() {
      deferred = null;
      doc.removeEventListener?.('focusin', restore);
      doc.removeEventListener?.('focusout', restore);
    },
  };
}

export function mountPopup(doc, api, firefoxConsent = null) {
  const button = doc.getElementById('read'), status = doc.getElementById('status'), preview = doc.getElementById('preview');
  const scope = doc.getElementById('read-scope');
  const changedWarning = doc.getElementById('changed-page-warning');
  const firefoxFeedback = ['listing-preview@kareero.org', 'listing-inbox@kareero.org'].includes(api.runtime?.id);
  const deliverySection = doc.getElementById('delivery'), deliveryStatus = doc.getElementById('delivery-status');
  // Keep the text itself plain on keyboard return. Firefox can otherwise
  // expose only the previous-send heading from the two description IDs.
  const deliveryMessage = doc.getElementById('delivery-message');
  const announcement = doc.getElementById('delivery-announcement');
  const previous = doc.getElementById('previous-send'), earlier = doc.getElementById('earlier-receipt');
  const destination = doc.getElementById('destination');
  const readAgain = doc.getElementById('read-again');
  const deliveryButtons = Object.fromEntries(['send', 'check', 'retry'].map(key => [key, doc.getElementById(key)]));
  let enabled = false;
  try {
    const manifest = api.runtime?.getManifest?.();
    enabled = Array.isArray(manifest?.permissions) && manifest.permissions.includes('nativeMessaging') && manifest.background?.service_worker === 'listing-delivery-background.mjs';
  } catch { enabled = false; }
  const stopWatchingRoom = watchToolbarRoom(doc);
  let controller, presentation, permissionAnchor;
  const consent = firefoxConsent?.(doc, api, lost => controller?.refreshPermission(lost), {
    beforeChange() { permissionAnchor = capturePopupLayout(doc, preview, deliveryButtons.check, deliveryStatus); },
    started: target => presentation?.permissionStarted(target),
    pending: (position, feedback) => presentation?.permissionPending(position, feedback),
    owns: position => presentation?.ownsPermission(position),
    ownsFocused: target => presentation?.ownsFocused(target),
    returned(target, feedback, reveal) {
      if (presentation) presentation.permissionReturned(target, feedback, reveal);
      else target.focus({preventScroll: true});
    },
  });
  const deliveryClient = enabled || consent
    ? import('./listing-delivery-client.mjs').then(module => module.createDeliveryClient(api, !!consent)) : null;
  const transferInfo = doc.getElementById('transfer-info');
  if (transferInfo) transferInfo.hidden = !enabled || !!consent;
  const showObservation = mountObservation(doc, preview);
  const progress = {send: 'Sending this listing to Kareero…', retry: 'Retrying this send…', check: 'Checking review status…'};
  const hasDeliveryControls = deliverySection && deliveryStatus && deliveryMessage && Object.values(deliveryButtons).every(Boolean);
  presentation = deliveryClient && hasDeliveryControls
    ? mountDeliveryPresentation(doc, deliveryButtons, deliveryStatus, button, status, consent, destination, changedWarning) : null;
  const jobDecision = presentation && (api.runtime?.id !== 'listing-inbox@kareero.org' || consent)
    ? mountJobDecision(doc, presentation, deliveryButtons.send, destination, consent) : null;
  let displayedObservation, readPosition, lastReadState, changedHandoff = false, replacementIdentity = false;
  let chromiumChangedHandoff = false;
  let lastPermissionAllowed = consent?.allowed();
  const plainReadFeedback = consent && doc.createElement('span');
  if (plainReadFeedback) {
    plainReadFeedback.id = 'read-permission-context';
    plainReadFeedback.hidden = true;
    status.before(plainReadFeedback);
  }
  let readContext = button.getAttribute?.('aria-describedby') ?? '';
  let permissionRead = '', permissionReadTarget = button, permissionReadContext = '', deferPermissionRead = false;
  const describeReadAction = () => {
    const answer = deferPermissionRead ? '' : permissionRead;
    const primaryAnswer = permissionReadTarget === button ? answer : '';
    setDescription(button, primaryAnswer ? [primaryAnswer, permissionReadContext].filter(Boolean).join(' ') : readContext);
    if (readAgain) setDescription(readAgain, permissionReadTarget === readAgain && answer ? answer + ' delivery-message' : '');
  };
  const restorePermissionRead = () => {
    if (!deferPermissionRead || doc.activeElement === permissionReadTarget) return;
    deferPermissionRead = false;
    describeReadAction();
  };
  if (consent) {
    doc.addEventListener('focusin', restorePermissionRead);
    doc.addEventListener('focusout', restorePermissionRead);
  }
  const descriptions = hasDeliveryControls ? deliveryDescriptions(doc) : null;
  const view = {deliveryStarted: presentation?.started, dispose() {
    readPosition?.cancel();
    stopWatchingRoom();
    jobDecision?.dispose();
    consent?.dispose();
    presentation?.dispose();
    descriptions?.dispose();
    if (consent) {
      permissionRead = '';
      describeReadAction();
      doc.removeEventListener('focusin', restorePermissionRead);
      doc.removeEventListener('focusout', restorePermissionRead);
    }
  }, render({state, message, observation, delivery}, transition, layoutChange) {
    const preservesPreview = observation && observation === displayedObservation;
    // Starting a new action renders without a layout change. Any reply that
    // keeps this exact preview can leave its existing Read reveal alone.
    const sameRead = preservesPreview && !!layoutChange;
    const startedRead = lastReadState !== state && state === 'reading';
    const finishedRead = lastReadState === 'reading' && state !== 'reading' && state !== 'changed';
    if (lastPermissionAllowed && !consent?.allowed()) readPosition?.cancel();
    lastPermissionAllowed = consent?.allowed();
    if (startedRead) {
      readPosition?.cancel();
      readPosition = followRead(doc, button, status, replacementIdentity);
    } else if (!finishedRead && state !== 'reading' && !sameRead) {
      readPosition?.cancel();
      readPosition = null;
    }
    if (state !== 'changed') replacementIdentity = false;
    // Measure both sides of the synchronous owned render. Native anchoring
    // from publication belongs to this render; a position already displaced
    // before entering it belongs to another reader or layout.
    const ownsReadLayout = startedRead || finishedRead;
    if (ownsReadLayout) readPosition?.beforeLayout();
    const readLayoutComplete = () => {
      if (ownsReadLayout) readPosition?.afterLayout();
      if (finishedRead) readPosition?.settle(!!observation);
    };
    lastReadState = state;
    const sectionHidden = !delivery.visible || !!consent && !consent.allowed();
    // Paired Firefox already has Pair after the result. A stale preview needs Read first.
    const showReadAgain = readAgain && !(sectionHidden || !delivery.message || delivery.send || delivery.check || delivery.retry ||
      state === 'initial' || state === 'reading' || !!consent && state !== 'stale' ||
      state === 'stale' && doc.activeElement === button);
    const permissionHidesDelivery = layoutChange === 'permission' && sectionHidden && !deliverySection?.hidden;
    const deliveryFocus = presentation?.beforeRender(transition, layoutChange, permissionHidesDelivery ? consent?.feedback : null, readAgain);
    let anchor = null;
    if (consent && layoutChange === 'permission') anchor = permissionAnchor;
    else if (layoutChange === 'earlier-delivery' || layoutChange === 'delivery-load' ||
        layoutChange === 'delivery-settlement' && (!deliveryFocus || doc.activeElement === consent?.pair)) {
      anchor = capturePopupLayout(doc, preview, deliveryButtons.check, deliveryStatus);
    }
    // During the current action leave deliberate positions among the controls alone.
    // Only follow a surviving excerpt at the reading edge or an already visible disclosure.
    if (layoutChange === 'delivery-settlement' && doc.activeElement !== consent?.pair &&
        (anchor?.previewTop == null || anchor.previewTop > 0)) anchor = null;
    if (anchor && !preservesPreview) anchor.previewTop = null;
    permissionAnchor = null;
    button.setAttribute('aria-disabled', String(state === 'reading'));
    if (scope && state !== 'reading') scope.hidden = state !== 'initial';
    let permission = consent?.description();
    const sendCanDescribeGrant = !sectionHidden && observation && delivery.send && !delivery.sendDisabled && !delivery.busy;
    const changedSend = changedWarning && consent && firefoxFeedback && layoutChange === 'document-change' &&
      state === 'changed' && consent.allowed() && !delivery.visible && !delivery.earlierReceipt &&
      deliveryFocus?.element === deliveryButtons.send;
    const chromiumWarningCurrent = state === 'changed' && !delivery.visible &&
      !delivery.earlierReceipt && !delivery.received && !delivery.previous && !delivery.busy;
    const chromiumChangedSend = enabled && !consent && !firefoxFeedback && !!deliveryFocus &&
      layoutChange === 'document-change' && chromiumWarningCurrent &&
      deliveryFocus.element === deliveryButtons.send && !deliveryButtons.send.hidden &&
      deliveryButtons.send.getAttribute('aria-disabled') !== 'true';
    const canDescribeChromiumChange = chromiumChangedSend && !doc.hidden &&
      doc.getSelection?.()?.isCollapsed !== false;
    const updateReadFeedback = (next, describeChromiumChange = chromiumChangedHandoff) => {
      const wasChromiumChange = chromiumChangedHandoff;
      chromiumChangedHandoff = chromiumWarningCurrent && describeChromiumChange;
      // Only the disappearing, owned Send without earlier delivery chooses
      // this presentation. The warning then stays before Read until a new Read.
      if (changedWarning && consent && firefoxFeedback) {
        changedHandoff = state === 'changed' && (changedHandoff || changedSend && next === button);
        if (changedWarning.hidden === changedHandoff) changedWarning.hidden = !changedHandoff;
        const warning = changedHandoff ? message : '';
        if (changedWarning.textContent !== warning) changedWarning.textContent = warning;
      }
      const readFeedback = changedHandoff || (state === 'stale' && !sectionHidden && !delivery.received) ? '' : message;
      const describeRead = changedHandoff || firefoxFeedback && doc.activeElement === button && doc.hasFocus?.() !== false && !!readFeedback;
      if (chromiumChangedHandoff || wasChromiumChange) {
        readContext = chromiumChangedHandoff ? 'status' : scope && !scope.hidden ? 'read-scope' : '';
        setDescription(button, readContext);
      } else if (changedHandoff) readContext = changedWarning.id;
      else if (scope && status.textContent !== readFeedback) {
        readContext = describeRead ? 'status' : scope.hidden ? '' : 'read-scope';
        if (!consent) setDescription(button, readContext);
      }
      if (permission) {
        // The current Read action can carry the answer when Send is unavailable.
        // Its ordinary feedback still owns an active Read.
        const grantOnRead = permission.state === 'allowed' && !sendCanDescribeGrant;
        const readAnswer = state !== 'reading' && (grantOnRead ||
          permission.state === 'checking' || permission.state === 'unavailable') ? permission.id : '';
        const target = showReadAgain ? readAgain : button;
        if (!readAnswer) deferPermissionRead = false;
        else if (target !== permissionReadTarget || readAnswer !== permissionRead || status.textContent !== readFeedback) {
          deferPermissionRead = doc.activeElement === target && doc.hasFocus?.() !== false;
        }
        permissionRead = readAnswer;
        permissionReadTarget = target;
        // Errors can have been announced while another control had focus.
        // Keep that live feedback independent of the plain text used on return.
        const plain = grantOnRead && readAnswer && target === button && readFeedback ? readFeedback : '';
        const staleContext = state === 'stale' && !sectionHidden && !readFeedback;
        permissionReadContext = plain ? plainReadFeedback.id : staleContext ? 'delivery-message' : readContext;
        describeReadAction();
        if (plainReadFeedback.textContent !== plain) plainReadFeedback.textContent = plain;
      }
      showFeedback(status, readFeedback, describeRead || chromiumChangedHandoff, status,
        chromiumChangedHandoff !== wasChromiumChange);
    };
    if (!changedSend && !chromiumChangedSend) updateReadFeedback();
    if (observation !== displayedObservation) {
      if (ownsReadLayout) { readPosition?.afterLayout(); readPosition?.beforeLayout(); }
      displayedObservation = observation;
      showObservation(observation);
      if (ownsReadLayout) readPosition?.afterLayout();
    }
    if (!hasDeliveryControls) { readLayoutComplete(); return; }
    deliverySection.hidden = sectionHidden;
    deliverySection.setAttribute('data-previous', String(delivery.previous && !sectionHidden));
    // Showing a sibling inside a live region can announce the receipt twice.
    // Keep this send and its next step in one update. An earlier receipt
    // cannot tell someone to review a newer, unsent listing.
    const openInbox = delivery.received && !delivery.busy && !(delivery.previous && observation);
    const result = progress[delivery.busy] ?? (openInbox && delivery.inboxNextStep
      ? delivery.result + '\n' + delivery.inboxNextStep : delivery.result);
    deliveryStatus.hidden = !result;
    if (previous) previous.hidden = !delivery.previous;
    if (earlier) earlier.hidden = !delivery.earlierReceipt;
    const updating = deliveryMessage.textContent !== result;
    const {send, check, retry} = deliveryButtons;
    const returningFromRetry = firefoxFeedback && consent && layoutChange === 'delivery-settlement' &&
      transition?.kind === 'retry' && deliveryFocus?.element === retry && !retry.hidden &&
      !check.hidden && check.isConnected && check.nextElementSibling === retry;
    if (destination) destination.hidden = !deliveryClient || !observation ||
      delivery.received && !delivery.previous && !sectionHidden;
    // A fresh preview can become sendable while Check still belongs to an
    // older operation. Keep the two descriptions tied to their own evidence.
    check.setAttribute('aria-label', delivery.previous ? 'Check review status for previous send' : 'Check review status');
    const needsCheck = delivery.sendDisabled || !delivery.retry && !delivery.send && (!delivery.received || delivery.previous);
    check.setAttribute('data-primary', String(!!observation && needsCheck));
    for (const [name, control] of Object.entries(deliveryButtons)) {
      control.hidden = !delivery[name];
      control.setAttribute('aria-disabled', String(!!delivery.busy || name === 'send' && !!delivery.sendDisabled));
      // Earlier pending actions can stay visible while the newer preview is read.
      control.tabIndex = delivery.earlierActionPending ? -1 : 0;
    }
    jobDecision?.render(observation, state === 'preview' && observation?.schemaVersion === 2 &&
      sendCanDescribeGrant && !delivery.earlierActionPending);
    let next = presentation?.replacement(deliveryFocus, sectionHidden);
    const ownsReadDestination = () =>
      !doc.hidden && doc.hasFocus?.() !== false && doc.getSelection?.()?.isCollapsed !== false &&
      (doc.activeElement === send || doc.body && doc.activeElement === doc.body) &&
      button.isConnected && button.parentNode && !button.hidden && !button.disabled &&
      !(button.tabIndex < 0) && button.getAttribute('aria-disabled') !== 'true' && !button.closest('[hidden]');
    const ownsChangedRead = () => {
      const grant = consent?.description();
      return consent?.allowed() && grant?.state === 'allowed' && grant.id === permission?.id && ownsReadDestination();
    };
    if (changedSend) {
      if (next === button && !ownsChangedRead()) next = null;
      permission = consent.description();
      if (!changedHandoff && next === button) {
        // Finish the recovery before Firefox can queue a description event on
        // the connected Read. Preserve the native object and its actual slot,
        // including text nodes and the hidden permission context.
        const parent = button.parentNode, sibling = button.nextSibling;
        button.remove();
        try {
          updateReadFeedback(next);
        } finally {
          parent.insertBefore(button, sibling);
        }
      } else updateReadFeedback(next);
    }
    const owner = next ?? (doc.hasFocus?.() !== false ? doc.activeElement : null);
    const history = delivery.previous ? 'previous-send delivery-message' : 'delivery-message';
    const cue = 'role company origin read-time destination';
    const describeSend = firefoxFeedback && owner === send && delivery.busy === 'send';
    let sendContext = observation && delivery.send && !delivery.earlierActionPending && !describeSend
      ? cue + (delivery.sendDisabled ? ' delivery-message' : '') : history;
    if (permission?.state === 'allowed' && sendCanDescribeGrant) {
      sendContext = permission.id + ' ' + sendContext;
    }
    // Moving focus can interrupt or coalesce a quick live result with progress.
    // Let the incoming action carry its own receipt at the moment it takes focus.
    const actionDescribesResult = owner === check || owner === retry ||
      owner === send && sendContext.includes('delivery-message');
    const described = !sectionHidden && !owner?.hidden &&
      (owner === deliveryStatus || (firefoxFeedback || !!next) && actionDescribesResult);
    if (firefoxFeedback && consent) {
      // Firefox may speak a group's own child twice as a description. Name
      // the focused result once, including the visible previous-send heading.
      const name = described && owner === deliveryStatus ? 'delivery-status ' + history : null;
      if (deliveryStatus.getAttribute('aria-labelledby') !== name) {
        setDescription(deliveryStatus, name ? '' : 'delivery-message');
        if (name) deliveryStatus.setAttribute('aria-labelledby', name);
        else deliveryStatus.removeAttribute('aria-labelledby');
      }
    }
    const liveUpdate = updating && !described;
    // After desktop work Firefox can retain Check while the reader has
    // returned only to the browser frame. Its description changes can be
    // silent. Keep progress visible and reserve one announcement for the
    // outcome, since rapid progress can suppress a terminal notification.
    const stationaryCheck = updating && firefoxFeedback && consent && !sectionHidden && !doc.hidden &&
      !next && owner === check && !check.hidden && check.isConnected && typeof doc.ariaNotify === 'function';
    const announceCheck = stationaryCheck && result && layoutChange === 'delivery-settlement' &&
      transition?.kind === 'check' && deliveryFocus?.element === check && deliveryFocus === transition.position;
    descriptions.describe(send, sendContext, liveUpdate);
    descriptions.describe(check, history, liveUpdate, announceCheck || (stationaryCheck && delivery.busy === 'check'));
    descriptions.describe(retry, 'delivery-message', liveUpdate);
    // Firefox can announce a change to an already visible Check after
    // reading the same result on focus. Let that same button reappear with
    // its complete description before measuring the layout or moving focus.
    const reinsertCheck = returningFromRetry && next === check && updating;
    if (reinsertCheck) check.remove();
    try {
      showFeedback(deliveryMessage, result, described, announcement);
    } finally {
      if (reinsertCheck) retry.before(check);
    }
    if (announceCheck) {
      const qualification = delivery.previous && previous ? previous.textContent + '. ' : '';
      try { doc.ariaNotify(qualification + result); }
      catch { descriptions.describeNow(check, history); }
    }
    if (readAgain) {
      readAgain.hidden = !showReadAgain;
      button.hidden = state === 'stale' && showReadAgain;
    }
    if (anchor) restorePopupLayout(doc, preview, anchor);
    if (chromiumChangedSend) {
      if (next === button && (!canDescribeChromiumChange || !ownsReadDestination())) next = null;
      updateReadFeedback(next, next === button);
    }
    if (anchor || deliveryFocus) presentation?.layoutScrollSettled();
    if (changedSend && next === button && !ownsChangedRead()) next = null;
    if (chromiumChangedSend && next === button && !ownsReadDestination()) {
      next = null;
      updateReadFeedback(next, false);
    }
    if (deliveryFocus) presentation.settle(transition, deliveryFocus, next, layoutChange, changedHandoff ? changedWarning : null);
    // Both delivery popups can return from an unsent, replaced listing. The
    // paired warning's placement and accessible description stay independent
    // of whether the next explicit Read reveals its refreshed identity.
    if (state === 'changed' && (changedHandoff || enabled && !consent && layoutChange === 'document-change' &&
        !delivery.visible && !delivery.earlierReceipt && deliveryFocus?.element === send && next === button &&
        doc.activeElement === button && !doc.hidden && doc.hasFocus?.() !== false)) replacementIdentity = true;
    readLayoutComplete();
  }};
  controller = createController({api, view, delivery: deliveryClient});
  button.addEventListener('click', event => { if (event.isTrusted) return controller.read(); });
  readAgain?.addEventListener('click', event => {
    if (!event.isTrusted || readAgain.hidden) return;
    button.hidden = false;
    if (doc.activeElement === readAgain && doc.hasFocus?.() !== false) button.focus();
    return controller.read();
  });
  for (const [name, control] of Object.entries(deliveryButtons)) control?.addEventListener('click', event => {
    if (event.isTrusted && (!consent || consent.allowed())) return controller[name]();
  });
  doc.defaultView.addEventListener('pagehide', controller.dispose, {once: true});
  return controller;
}

if (typeof document !== 'undefined') {
  const api = globalThis.browser ?? globalThis.chrome;
  if (api?.runtime?.id === 'listing-inbox@kareero.org') {
    import('./firefox-transfer-permission.mjs').then(
      module => mountPopup(document, api, module.mountFirefoxConsent),
      () => mountPopup(document, api),
    );
  } else mountPopup(document, api);
}
