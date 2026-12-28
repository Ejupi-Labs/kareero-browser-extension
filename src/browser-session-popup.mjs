import { receiptOffer } from './browser-session-attachment.mjs';

const openPage = document.querySelector('#approved-read');
const allow = document.querySelector('#allow-origin');
const site = document.querySelector('#requested-site');
const stop = document.querySelector('#stop');
const status = document.querySelector('#status');
const starters = [openPage];
let version = 0;
let dismissed = false;
let offer = null;
const unconfirmed = 'Site access was not confirmed. End this session, then return to Kareero to request the page again.';
const unavailable = 'Kareero could not confirm the browser session. Choose End session before trying again.';
const clock = () => performance.timeOrigin + performance.now();
const exact = (value, names) => value && typeof value === 'object' && !Array.isArray(value) &&
  Object.keys(value).length === names.length && names.every(name => Object.hasOwn(value, name));

function current(turn) {
  return !dismissed && turn === version;
}

function enable(control, enabled) {
  control.setAttribute('aria-disabled', String(!enabled));
  control.tabIndex = enabled ? 0 : -1;
}

function show(message, { idle = false, ending = false } = {}) {
  for (const control of starters) enable(control, idle && !(control === withReceipt && retainedDetails));
  enable(stop, !ending);
  enable(allow, !!offer);
  // Keep the selected text node intact if a reply arrives while it is being read.
  const selection = document.getSelection();
  if (selection?.isCollapsed === false && selection.containsNode?.(status, true)) status.append(' ', message);
  else status.textContent = message;
}

function action(control, perform, { continuation = false } = {}) {
  const available = () => !dismissed && !control.hidden && control.getAttribute('aria-disabled') !== 'true';
  let blockedPress = false;
  control.addEventListener('pointerdown', event => {
    if (event.button === 0) blockedPress = !available();
  });
  control.addEventListener('keydown', event => {
    if ((event.key === 'Enter' || event.key === ' ') && (event.repeat || !available())) event.preventDefault();
  });
  control.addEventListener('click', event => {
    if (!event.isTrusted || !available() || event.detail > 1 || (event.detail > 0 && blockedPress)) return;
    if (continuation || control === attach || control === withReceipt) {
      if (event.button !== 0 || ![0, 1].includes(event.detail) || event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
    }
    if (!continuation && control !== stop) clearReceipt();
    void perform(continuation ? version : ++version);
  });
}

let observer = null;

function releaseObserver() {
  const prior = observer;
  observer = null;
  offer = null;
  if (!prior) return;
  clearTimeout(prior.timer);
  try { prior.port.disconnect(); } catch { /* Already closed. */ }
}

function retireDecision(owner) {
  if (observer !== owner) return;
  version++;
  releaseObserver();
  show(unconfirmed);
}

function watchDecision(request, turn) {
  const port = chrome.runtime.connect({ name: 'approved_read_decision' });
  const owner = { port, timer: null, deadline: null };
  observer = owner;
  port.onDisconnect.addListener(() => retireDecision(owner));
  port.onMessage.addListener(reply => {
    if (observer !== owner) return;
    if (!current(turn) || owner.deadline !== null || reply?.state !== 'current' ||
        Object.keys(reply).length !== 2 || !Number.isSafeInteger(reply.deadline)) {
      retireDecision(owner);
      return;
    }
    const remaining = reply.deadline - Date.now();
    if (remaining <= 0 || remaining > 60_000) {
      retireDecision(owner);
      return;
    }
    clearTimeout(owner.timer);
    owner.deadline = reply.deadline;
    owner.timer = setTimeout(() => retireDecision(owner), remaining);
    offer = request;
    site.textContent = request.origin;
    site.hidden = false;
    allow.hidden = false;
    show('Kareero needs permission to read this site.');
  });
  // An unanswered local handshake must never expose an unverified action.
  owner.timer = setTimeout(() => retireDecision(owner), 10_000);
  try { port.postMessage(request); } catch { retireDecision(owner); }
}

function clearOffer() {
  releaseObserver();
  allow.hidden = true;
  site.hidden = true;
  site.textContent = '';
}

function checkedOffer(reply) {
  if (!reply || reply.state !== 'permission_required' || Object.keys(reply).length !== 3 ||
      typeof reply.readId !== 'string' || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(reply.readId) ||
      typeof reply.origin !== 'string' || reply.origin.includes('*')) return null;
  try {
    const url = new URL(reply.origin);
    if (url.protocol !== 'https:' || url.port || url.origin !== reply.origin) return null;
    return { origin: url.origin, readId: reply.readId };
  } catch { return null; }
}

function opened(reply) {
  if (reply?.state !== 'waiting_for_read' && reply?.state !== 'waiting_for_form') return false;
  show(reply.state === 'waiting_for_form' ? 'Kareero is opening the application form for inspection.'
    : 'Kareero is opening the approved listing.');
  window.close();
  return true;
}

let opening = null;

function retireOpening() {
  const owner = opening;
  if (!owner) return;
  opening = null;
  owner.finish(null);
}

function openFromPopup(turn) {
  // Anchor the worker deadline to this action, including a cold worker start.
  const expiresAt = Math.floor(performance.timeOrigin + performance.now()) + 5000;
  const inTime = () => performance.timeOrigin + performance.now() < expiresAt;
  // Connect in the trusted activation, before any asynchronous observation.
  const port = chrome.runtime.connect({ name: 'approved_read_open' });
  return new Promise(resolve => {
    let done = false, challenged = false, windowId, tabId;
    const listeners = [];
    const watch = (event, fn) => { event.addListener(fn); listeners.push(() => event.removeListener(fn)); };
    const finish = reply => {
      if (done) return;
      done = true;
      if (opening?.port === port) opening = null;
      clearTimeout(timer);
      for (const remove of listeners) remove();
      try { port.disconnect(); } catch { /* Already closed. */ }
      resolve(reply);
    };
    const fail = () => finish(null);
    opening = { port, finish };
    const timer = setTimeout(fail, 5000);
    const listen = (target, type, fn) => {
      target.addEventListener(type, fn);
      listeners.push(() => target.removeEventListener(type, fn));
    };
    listen(window, 'blur', fail);
    listen(window, 'pagehide', fail);
    listen(document, 'visibilitychange', () => { if (document.visibilityState !== 'visible') fail(); });
    watch(chrome.tabs.onActivated, fail);
    watch(chrome.tabs.onRemoved, fail);
    watch(chrome.tabs.onReplaced, fail);
    watch(chrome.tabs.onUpdated, (id, change) => {
      if ((tabId === undefined || id === tabId) && (change.status === 'loading' || 'url' in change)) fail();
    });
    watch(chrome.windows.onFocusChanged, id => { if (windowId === undefined || id !== windowId) fail(); });
    watch(port.onDisconnect, fail);
    watch(port.onMessage, reply => {
      if (!challenged || !current(turn)) return fail();
      finish(reply);
    });
    const focused = async () => {
      const owner = await chrome.windows.getCurrent();
      const tabs = await chrome.tabs.query({ active: true, windowId });
      return !done && inTime() && current(turn) && owner?.id === windowId && owner.type === 'normal' && owner.incognito === false &&
        chrome.extension.getViews({ type: 'popup' }).includes(window) && document.visibilityState === 'visible' && document.hasFocus() &&
        Array.isArray(tabs) && tabs.length === 1 && tabs[0]?.id === tabId && tabs[0].windowId === windowId &&
        tabs[0].active === true && tabs[0].incognito === false;
    };
    listen(navigator.serviceWorker, 'message', async event => {
      const data = event.data;
      if (done) return;
      if (challenged || event.source?.scriptURL !== chrome.runtime.getURL('browser-session.mjs') ||
          !data || Object.keys(data).sort().join(',') !== 'sample,tabId,type,windowId' ||
          data.type !== 'check_approved_popup' || data.windowId !== windowId || data.tabId !== tabId ||
          typeof data.sample !== 'string' || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(data.sample)) return fail();
      challenged = true;
      try {
        if (!await focused() || !inTime()) return fail();
        port.postMessage({ type: 'approved_popup_checked', sample: data.sample, focused: true });
        clearTimeout(timer);
      } catch { fail(); }
    });
    void (async () => {
      try {
        const owner = await chrome.windows.getCurrent();
        if (done || !current(turn) || !Number.isSafeInteger(owner?.id) || owner.id < 0 ||
            owner.type !== 'normal' || owner.incognito !== false) return fail();
        windowId = owner.id;
        const tabs = await chrome.tabs.query({ active: true, windowId });
        if (done || !Array.isArray(tabs) || tabs.length !== 1 || !Number.isSafeInteger(tabs[0]?.id) || tabs[0].id < 0) return fail();
        tabId = tabs[0].id;
        if (!await focused() || !inTime()) return fail();
        port.postMessage({ type: 'start_approved_read', windowId, tabId, expiresAt });
      } catch { fail(); }
    })();
  });
}

action(openPage, async turn => {
  show('Checking the approved page…');
  try {
    const reply = await openFromPopup(turn);
    if (!current(turn) || opened(reply)) return;
    const request = checkedOffer(reply);
    if (!request) { show(unavailable); return; }
    watchDecision(request, turn);
  } catch { if (current(turn)) show(unavailable); }
});

allow.setAttribute('aria-describedby', 'requested-site');
action(allow, async turn => {
  const request = offer, owner = observer;
  if (!request || !owner) return;
  if (Date.now() >= owner.deadline) { retireDecision(owner); return; }
  offer = null;
  show('Waiting for your site access decision…');
  let granted = false;
  try {
    granted = await chrome.permissions.request({ origins: [request.origin + '/*'] }) === true;
  } catch { /* A dismissed or unavailable permission dialog grants no access. */ }
  if (!current(turn) || observer !== owner) return;
  if (Date.now() >= owner.deadline) { retireDecision(owner); return; }
  releaseObserver();
  try {
    const reply = await chrome.runtime.sendMessage({ type: 'approve_read_origin', readId: request.readId, granted });
    if (!current(turn) || (granted && opened(reply))) return;
  } catch { if (!current(turn)) return; }
  show(unconfirmed);
});

const endUnconfirmed = 'The session end was not confirmed. Choose End session again.';
let stateTimer;

async function sessionState(type, turn) {
  clearTimeout(stateTimer);
  const deadline = clock() + 5000;
  stateTimer = setTimeout(() => {
    if (!current(turn)) return;
    version++;
    show(type === 'end' ? endUnconfirmed : unavailable);
  }, 5000);
  try {
    const reply = await chrome.runtime.sendMessage({ type });
    if (current(turn) && clock() < deadline && exact(reply, ['state'])) return reply.state;
  } catch { /* Missing confirmation keeps the starters unavailable. */ }
  finally { if (current(turn)) clearTimeout(stateTimer); }
}

action(stop, async turn => {
  attachment?.dispose();
  clearReceipt();
  retireOpening();
  clearOffer();
  show('Ending the browser session…', { ending: true });
  const state = await sessionState('end', turn);
  if (!current(turn)) return;
  if (state === 'ended') show('Browser session ended.', { idle: true });
  else show(endUnconfirmed);
});

window.addEventListener('pagehide', () => {
  dismissed = true;
  version++;
  clearTimeout(stateTimer);
  attachment?.dispose();
  clearReceipt();
  retireOpening();
  clearOffer();
});

async function recover(turn) {
  show('');
  const state = await sessionState('approved_read_recovery', turn);
  if (!current(turn)) return;
  if (state === 'none') show('', { idle: true });
  else if (state === 'in_use') show('A browser session is in use. Choose End session to start another.');
  else if (state === 'access_unconfirmed') show(unconfirmed);
  else if (state === 'permission_pending') {
    show('A previous site request is unfinished. End this session before asking Kareero to open a page again.');
  } else show(unavailable);
}

const attach = document.querySelector('#attachment');
const withReceipt = document.querySelector('#attachment-with-receipt');
starters.push(attach, withReceipt);

const details = document.querySelector('#receipt-details');
const receiptOrigin = document.querySelector('#receipt-origin');
const employer = document.querySelector('#receipt-employer');
const postingId = document.querySelector('#receipt-posting');
const allowReceipt = document.querySelector('#allow-receipt');
const cancelReceipt = document.querySelector('#cancel-receipt');
const declined = 'Receipt verification is off. This tab is unattached. Choose Attach this tab to continue without verification.';
const lost = 'Kareero could not confirm the tab. Return to the tab you want and start again.';
const ineligible = 'Open a Lever application form to verify a receipt. You can also choose Attach this tab without verification.';
const validId = id => Number.isSafeInteger(id) && id >= 0;
let attachment = null;
let retainedDetails = false;
let retiredControl = null;

for (const control of [allowReceipt, cancelReceipt]) {
  control.addEventListener('blur', () => {
    if (retiredControl !== control) return;
    retiredControl = null;
    control.hidden = true;
  });
}

function readingDetails() {
  const selection = document.getSelection();
  return !details.hidden && selection?.isCollapsed === false && selection.containsNode?.(details, true);
}

function eraseDetails() {
  retainedDetails = false;
  details.hidden = true;
  for (const field of [receiptOrigin, employer, postingId]) field.textContent = '';
}

// Retiring the port must retire the choice even while its text is selected.
document.addEventListener('selectionchange', () => {
  if (!retainedDetails || readingDetails()) return;
  eraseDetails();
  enable(withReceipt, !dismissed && attach.getAttribute('aria-disabled') === 'false');
});

function clearReceipt() {
  retiredControl = null;
  for (const control of [allowReceipt, cancelReceipt]) {
    enable(control, false);
    control.hidden = control !== document.activeElement;
    if (!control.hidden) retiredControl = control;
  }
  if (readingDetails()) {
    retainedDetails = true;
    enable(withReceipt, false);
  } else eraseDetails();
}

function attachTab(turn, receipt) {
  const start = receipt ? withReceipt : attach;
  let deadline = Math.floor(clock()) + 5000;
  let phase = 'choosing', windowId, tabId, port, timer, sample, chosenUrl;
  let initiator = document.activeElement === start ? start : null;
  const removals = [];
  const owner = { dispose, request, cancel };
  attachment = owner;
  const live = () => attachment === owner && current(turn) && clock() < deadline;
  const visible = () => document.visibilityState === 'visible' && document.hasFocus() &&
    window.top === window && chrome.extension.getViews({ type: 'popup' }).includes(window);
  const selected = () => document.getSelection()?.isCollapsed === false;
  function follow(next) {
    if (initiator && document.activeElement === initiator && document.hasFocus() && !selected()) next.focus();
    initiator = null;
  }
  function dispose() {
    if (attachment !== owner) return;
    attachment = null;
    clearTimeout(timer);
    for (const remove of removals) remove();
    try { port?.disconnect(); } catch { /* Already closed. */ }
  }
  function finish(message) {
    if (attachment !== owner) return;
    dispose();
    show(message, { idle: true });
    follow(attach);
    clearReceipt();
  }
  function fail() { finish(lost); }
  function bound(end) {
    deadline = end;
    clearTimeout(timer);
    timer = setTimeout(fail, Math.max(0, Math.ceil(end - clock())));
  }
  function watch(event, fn) {
    event.addListener(fn);
    removals.push(() => event.removeListener(fn));
  }
  function listen(target, type, fn) {
    target.addEventListener(type, fn);
    removals.push(() => target.removeEventListener(type, fn));
  }
  // The host window may report unfocused while its toolbar popup has focus.
  // Never infer that exception from a window ID alone.
  async function checkTab() {
    if (!live() || !visible()) return false;
    const host = await chrome.windows.getCurrent();
    if (!live() || !visible() || !validId(host?.id) || host.type !== 'normal' || host.incognito !== false ||
        (windowId !== undefined && host.id !== windowId)) return false;
    windowId = host.id;
    const tabs = await chrome.tabs.query({ active: true, windowId });
    if (!live() || !visible() || !Array.isArray(tabs) || tabs.length !== 1) return false;
    const tab = tabs[0];
    if (!validId(tab?.id) || tab.windowId !== windowId || tab.active !== true || tab.incognito !== false ||
        tab.status === 'loading' || tab.discarded || tab.pendingUrl ||
        (tabId !== undefined && tab.id !== tabId)) return false;
    if (receipt) {
      if (typeof tab.url !== 'string' || (tabId !== undefined && tab.url !== chosenUrl)) return false;
      chosenUrl = tab.url;
    }
    tabId = tab.id;
    return true;
  }
  async function choose() {
    try {
      if (!await checkTab() || !live() || !visible()) return fail();
      phase = 'initial-proof';
      port.postMessage({ type: 'choose_tab', windowId, tabId, receipt, expiresAt: deadline });
    } catch { fail(); }
  }
  async function challenge(event) {
    try {
      const data = event.data;
      if (!['initial-proof', 'final-proof'].includes(phase) || !live() ||
          event.source?.scriptURL !== chrome.runtime.getURL('browser-session.mjs') ||
          !exact(data, ['type', 'sample', 'windowId', 'tabId']) || data.type !== 'check_attachment_popup' ||
          data.windowId !== windowId || data.tabId !== tabId || data.sample === sample ||
          typeof data.sample !== 'string' || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(data.sample)) return fail();
      const awaitingOffer = phase === 'initial-proof' && receipt;
      phase = 'checking';
      sample = data.sample;
      if (!await checkTab() || !live() || !visible()) return fail();
      phase = awaitingOffer ? 'awaiting-offer' : 'binding';
      port.postMessage({ type: 'attachment_popup_checked', sample, focused: true });
    } catch { fail(); }
  }
  function reply(value) {
    if (!live() || !visible()) return fail();
    if (phase === 'awaiting-offer' && value?.state === 'receipt_offer') {
      const expected = receiptOffer(chosenUrl);
      if (!expected || retainedDetails || !exact(value, ['state', 'origin', 'employer', 'postingId']) ||
          value.origin !== expected.origin || value.employer !== expected.employer ||
          value.postingId !== expected.postingId) return fail();
      phase = 'offered';
      retiredControl = null;
      bound(Math.floor(clock()) + 45_000);
      receiptOrigin.textContent = expected.origin;
      employer.textContent = expected.employer;
      postingId.textContent = expected.postingId;
      details.hidden = allowReceipt.hidden = cancelReceipt.hidden = false;
      enable(allowReceipt, true);
      enable(cancelReceipt, true);
      show('Choose whether to allow receipt verification.');
      follow(allowReceipt);
      return;
    }
    if (!exact(value, ['state'])) return fail();
    if (value.state === 'ineligible' && phase === 'awaiting-offer') return finish(ineligible);
    if (phase !== 'binding' || !['attached', 'reader_attached', 'portal_attached'].includes(value.state)) return fail();
    dispose();
    clearReceipt();
    show(value.state === 'portal_attached' ? 'Tab attached to Kareero. Returning to the portal.'
      : value.state === 'reader_attached' ? 'Tab attached for read-only observation. Results appear in Kareero.'
      : 'Tab attached to Kareero.');
    window.close();
  }
  function cancel() {
    initiator = cancelReceipt;
    finish(declined);
  }
  async function request() {
    initiator = allowReceipt;
    try {
      const expected = receiptOffer(chosenUrl);
      if (phase !== 'offered' || !live() || !visible() || details.hidden || retainedDetails || !expected ||
          receiptOrigin.textContent !== expected.origin || employer.textContent !== expected.employer ||
          postingId.textContent !== expected.postingId) return fail();
      phase = 'prompt';
      enable(allowReceipt, false);
      show('Waiting for your receipt decision…');
      port.postMessage({ type: 'request_receipt' });
      if (!live() || phase !== 'prompt') return fail();
      const granted = await chrome.permissions.request({ permissions: ['webRequest'] });
      if (!live()) return fail();
      if (granted !== true) return finish(declined);
      phase = 'returning';
      resume();
    } catch { finish(declined); }
  }
  async function resume() {
    if (phase !== 'returning' || !document.hasFocus()) return;
    phase = 'rechecking';
    const expiresAt = Math.floor(clock()) + 5000;
    try {
      if (!await checkTab() || !live() || !visible() || clock() >= expiresAt) return fail();
      phase = 'final-proof';
      bound(expiresAt);
      enable(cancelReceipt, false);
      show('Attaching the chosen tab…');
      port.postMessage({ type: 'receipt_granted', expiresAt });
    } catch { fail(); }
  }
  try {
    show('Checking the current tab…');
    if (!visible()) return fail();
    port = chrome.runtime.connect({ name: 'attach_chosen_tab' });
    bound(deadline);
    listen(window, 'blur', () => { if (phase !== 'prompt') fail(); });
    listen(window, 'focus', resume);
    listen(document, 'visibilitychange', () => { if (document.visibilityState !== 'visible') fail(); });
    listen(document, 'focusin', () => { if (document.activeElement !== initiator) initiator = null; });
    listen(document, 'selectionchange', () => { if (selected()) initiator = null; });
    watch(chrome.tabs.onActivated, info => { if (windowId === undefined || info.windowId === windowId) fail(); });
    watch(chrome.windows.onRemoved, id => { if (windowId === undefined || id === windowId) fail(); });
    watch(chrome.tabs.onRemoved, id => { if (tabId === undefined || id === tabId) fail(); });
    watch(chrome.tabs.onDetached, id => { if (tabId === undefined || id === tabId) fail(); });
    watch(chrome.tabs.onReplaced, (added, id) => { if (tabId === undefined || added === tabId || id === tabId) fail(); });
    watch(chrome.tabs.onUpdated, (id, change) => {
      if ((tabId === undefined || id === tabId) && (change.status === 'loading' || 'url' in change || change.discarded)) fail();
    });
    watch(chrome.windows.onFocusChanged, id => {
      if (id === (chrome.windows.WINDOW_ID_NONE ?? -1) && ['prompt', 'returning'].includes(phase)) return;
      if (windowId === undefined || id !== windowId) fail();
    });
    watch(port.onDisconnect, fail);
    watch(port.onMessage, reply);
    listen(navigator.serviceWorker, 'message', challenge);
    void choose();
  } catch { fail(); }
}

action(attach, turn => attachTab(turn, false));
action(withReceipt, turn => attachTab(turn, true));
action(allowReceipt, () => attachment?.request(), { continuation: true });
action(cancelReceipt, () => attachment?.cancel(), { continuation: true });

void recover(version);
