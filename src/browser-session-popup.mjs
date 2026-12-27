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

function current(turn) {
  return !dismissed && turn === version;
}

function enable(control, enabled) {
  control.setAttribute('aria-disabled', String(!enabled));
  control.tabIndex = enabled ? 0 : -1;
}

function show(message, { idle = false, ending = false } = {}) {
  for (const control of starters) enable(control, idle);
  enable(stop, !ending);
  enable(allow, !!offer);
  status.textContent = message;
}

function action(control, perform) {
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
    void perform(++version);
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

action(stop, async turn => {
  retireOpening();
  clearOffer();
  show('Ending the browser session…', { ending: true });
  try {
    const reply = await chrome.runtime.sendMessage({ type: 'end' });
    if (!current(turn)) return;
    if (reply?.state === 'ended') {
      show('Browser session ended.', { idle: true });
      return;
    }
  } catch { if (!current(turn)) return; }
  show('The session end was not confirmed. Choose End session again.');
});

window.addEventListener('pagehide', () => {
  dismissed = true;
  version++;
  retireOpening();
  clearOffer();
});

async function recover(turn) {
  show('');
  try {
    const reply = await chrome.runtime.sendMessage({ type: 'approved_read_recovery' });
    if (!current(turn)) return;
    if (reply?.state === 'none') show('', { idle: true });
    else if (reply?.state === 'access_unconfirmed') show(unconfirmed);
    else if (reply?.state === 'permission_pending') {
      show('A previous site request is unfinished. End this session before asking Kareero to open a page again.');
    } else show(unavailable);
  } catch { if (current(turn)) show(unavailable); }
}

const attach = document.querySelector('#attachment');
const withReceipt = document.querySelector('#attachment-with-receipt');
starters.push(attach, withReceipt);

async function attachTab(turn, requestReceipt) {
  show('Checking the current tab…');
  let verifyReceipt = false;
  if (requestReceipt) {
    try {
      verifyReceipt = await chrome.permissions.request({ permissions: ['webRequest'] }) === true;
    } catch { /* Keep the ordinary attachment path without receipt verification. */ }
    if (!current(turn)) return;
  }
  try {
    const reply = await chrome.runtime.sendMessage(verifyReceipt ? { type: 'attach', verifyReceipt: true } : { type: 'attach' });
    if (!current(turn)) return;
    if (reply?.state === 'portal_attached' || reply?.state === 'reader_attached') {
      show(reply.state === 'portal_attached' ? 'Tab attached to Kareero. Returning to the portal.'
        : 'Tab attached for read-only observation. Results appear in Kareero.');
      window.close();
    } else show(reply?.state === 'attached' ? 'Tab attached to Kareero.' : unavailable);
  } catch { if (current(turn)) show(unavailable); }
}

action(attach, turn => attachTab(turn, false));
action(withReceipt, turn => attachTab(turn, true));

void recover(version);
