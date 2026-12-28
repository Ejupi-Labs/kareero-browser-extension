import { exactKeys, FRAME_LIMIT, HOST_NAME, publicUrl } from './browser-session-wire.mjs';
import { helloAddress, retainedSelectionMatches } from './browser-configured-reader.mjs';
import { readConfiguredPage } from './browser-reader-page.mjs';
import { checkedFormInspection, formFieldKinds, inspectApplicationForm } from './browser-application-form.mjs';

const uuid = value => typeof value === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(value);
const digest = value => typeof value === 'string' && /^[a-f0-9]{64}$/u.test(value);
const encoder = new TextEncoder();
const baseKeys = ['type', 'version', 'readId', 'goalId', 'grantRevision'];
const requirementFields = ['qualifications', 'skills', 'educationRequirements', 'experienceRequirements'];

function offer(frame) {
  const keys = [...baseKeys, 'origin', 'selectionDigest', 'expiresAt'];
  const shape = exactKeys(frame, keys) || (frame?.purpose === 'application_form' && exactKeys(frame, [...keys, 'purpose']));
  if (!shape
      || frame.type !== 'automatic_reader_offer' || frame.version !== 2 || !uuid(frame.readId) || !uuid(frame.goalId)
      || !Number.isSafeInteger(frame.grantRevision) || frame.grantRevision < 1 || !digest(frame.selectionDigest)
      || typeof frame.origin !== 'string' || publicUrl(frame.origin + '/')?.origin !== frame.origin
      || new URL(frame.origin).port
      || !Number.isSafeInteger(frame.expiresAt) || frame.expiresAt <= Math.floor(Date.now() / 1000)) return null;
  return frame;
}

function sameOffer(frame, value) {
  return frame.version === 2 && frame.readId === value.readId && frame.goalId === value.goalId
    && frame.grantRevision === value.grantRevision;
}

function binding(value) {
  return { version: 2, readId: value.readId, goalId: value.goalId, grantRevision: value.grantRevision };
}

function clean(value, max) {
  return typeof value === 'string' && value.length > 0 && encoder.encode(value).length <= max
    && value.trim() === value && !/[\p{Cc}\p{Cs}]/u.test(value);
}

function validatedEvidence(raw) {
  if (!exactKeys(raw, ['outcome', 'blocks', 'title', 'description', 'complete', 'requirements', 'location', 'identity', 'channels'])
      || raw.outcome !== 'publication_candidate' || typeof raw.complete !== 'boolean'
      || !Array.isArray(raw.blocks) || raw.blocks.length < 2 || raw.blocks.length > 24
      || !raw.blocks.every(item => clean(item, 4096))) return null;
  const field = (item, max, semantic = []) => {
    if (!exactKeys(item, ['value', 'source']) || !clean(item.value, max)) return false;
    const source = item.source;
    if (exactKeys(source, ['kind', 'field']) && source.kind === 'semantic_field') {
      return semantic.includes(source.field) && raw.blocks.includes(item.value);
    }
    return exactKeys(source, ['kind', 'block', 'start', 'end']) && source.kind === 'text_span'
      && Number.isSafeInteger(source.block) && source.block >= 0 && source.block < raw.blocks.length
      && source.start === 0 && source.end === encoder.encode(raw.blocks[source.block]).length
      && item.value === raw.blocks[source.block];
  };
  if (!field(raw.title, 200) || !field(raw.description, 4096, ['description'])
      || !Array.isArray(raw.requirements) || raw.requirements.length > 4
      || !raw.requirements.every(item => field(item, 400, requirementFields))
      || !(raw.location === null || field(raw.location, 200, ['jobLocation']))
      || !(raw.identity === null || (exactKeys(raw.identity, ['organization', 'postingId'])
        && (raw.identity.organization !== null || raw.identity.postingId !== null)
        && (raw.identity.organization === null || field(raw.identity.organization, 200, ['hiringOrganization']))
        && (raw.identity.postingId === null || field(raw.identity.postingId, 200, ['identifier']))))
      || !Array.isArray(raw.channels) || raw.channels.length > 4
      || !raw.channels.every(channel => exactKeys(channel, ['kind', 'label', 'url', 'source'])
        && field({ value: channel.label, source: channel.source }, 150)
        && (channel.kind === 'application_link' ? publicUrl(channel.url)?.href === channel.url && !!channel.url
          : ['contact_hint', 'application_control'].includes(channel.kind) && channel.url === null))) return null;
  const { blocks, title, description, complete, requirements, location, identity, channels } = raw;
  return { blocks, title, description, complete, requirements, location, identity, channels };
}

export async function publicationDigest(scope, url, evidence) {
  const locator = source => source.kind === 'text_span'
    ? [source.kind, source.block, source.start, source.end] : [source.kind, source.field];
  const field = item => {
    if (item === null) return null;
    return [item.value, locator(item.source)];
  };
  const sequence = [
    scope.readId, scope.goalId, scope.grantRevision, scope.selectionDigest, url,
    evidence.blocks, field(evidence.title), field(evidence.description), evidence.complete,
    evidence.requirements.map(field), field(evidence.location),
    evidence.identity ? [field(evidence.identity.organization), field(evidence.identity.postingId)] : null,
    evidence.channels.map(channel => [channel.kind, channel.label, channel.url, locator(channel.source)]),
  ];
  const input = encoder.encode('kareero-rendered-publication-v1\0' + JSON.stringify(sequence));
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', input));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

export function automaticReader(api, {
  delay = ms => new Promise(resolve => setTimeout(resolve, ms)), lifetime = 60_000, windowClients = globalThis.clients,
} = {}) {
  let current = null;
  let starting = null;
  const unavailable = () => ({ state: 'unavailable' });
  const startOwner = () => current || starting ? null : (starting = {});
  const releaseStart = owner => { if (starting === owner) starting = null; };
  const live = session => current === session;
  const valid = session => live(session) && Date.now() < session.deadline;
  const permission = session => api.permissions.contains({ origins: [session.offer.origin + '/*'] });
  const waitingState = session => session.offer.purpose === 'application_form' ? 'waiting_for_form' : 'waiting_for_read';

  function closeDecisionObserver(session) {
    const observer = session.decisionObserver;
    if (!observer) return;
    session.decisionObserver = null;
    clearTimeout(observer.timer);
    try { observer.port.disconnect(); } catch { /* Already closed. */ }
  }

  function awaitsDecision(session) {
    return session && valid(session) && session.phase === 'permission'
      && session.decision === 'permission_pending' && !session.approving;
  }

  function observeDecision(port) {
    const session = current;
    if (!awaitsDecision(session) || session.decisionObserver) {
      port.disconnect();
      return;
    }
    const observer = { port, acknowledged: false };
    session.decisionObserver = observer;
    observer.timer = setTimeout(() => {
      if (session.decisionObserver === observer) closeDecisionObserver(session);
    }, session.deadline - Date.now());
    port.onDisconnect.addListener(() => {
      if (session.decisionObserver !== observer) return;
      session.decisionObserver = null;
      clearTimeout(observer.timer);
    });
    port.onMessage.addListener(message => {
      if (session.decisionObserver !== observer) return;
      if (observer.acknowledged || !awaitsDecision(session) || !exactKeys(message, ['readId', 'origin'])
          || message.readId !== session.offer.readId || message.origin !== session.offer.origin) {
        closeDecisionObserver(session);
        return;
      }
      observer.acknowledged = true;
      try { port.postMessage({ state: 'current', deadline: session.deadline }); }
      catch { closeDecisionObserver(session); }
    });
  }

  function end() {
    const opening = starting;
    starting = null;
    opening?.cancel?.();
    const session = current;
    current = null;
    if (!session) return;
    clearTimeout(session.timer);
    closeDecisionObserver(session);
    session.resolve({ state: 'unavailable' });
    try { session.port.disconnect(); } catch { /* Already closed. */ }
  }

  function ready(session, granted) {
    if (!valid(session) || session.phase !== 'permission') return;
    session.phase = granted ? 'ready' : 'settled';
    session.decision = granted ? null : 'access_unconfirmed';
    const state = granted ? 'ready' : 'permission_required';
    session.port.postMessage({ type: 'automatic_reader_ready', ...binding(session.offer), state });
  }

  async function approve(readId, granted) {
    const session = current;
    if (!awaitsDecision(session) || readId !== session.offer.readId) return { state: 'unavailable' };
    session.approving = true;
    closeDecisionObserver(session);
    try {
      const allowed = granted && await permission(session);
      if (!valid(session)) return { state: 'unavailable' };
      ready(session, allowed);
      return { state: allowed ? waitingState(session) : 'unavailable' };
    } catch { if (live(session)) end(); return { state: 'unavailable' }; }
  }

  async function active(session, exact) {
    const [tab, extra] = await api.tabs.query({ active: true, windowId: session.windowId });
    if (!valid(session) || extra || !tab?.active || tab.incognito || tab.id !== session.tabId || tab.url !== exact
        || tab.status !== 'complete' || !(await api.windows.get(session.windowId))?.focused) return null;
    return tab;
  }

  async function documentId(target, exact) {
    const [witness, extra] = await api.scripting.executeScript({ target, func: () => location.href });
    return !extra && witness?.frameId === 0 && witness.result === exact && typeof witness.documentId === 'string'
      ? witness.documentId : null;
  }

  async function awaitFocus(session, target, owner, exact) {
    for (let attempt = 0; attempt < 20 && valid(session); attempt++) {
      if (!await active(session, exact)) return false;
      const [witness, extra] = await api.scripting.executeScript({ target, func: function publicationFocused() {
        return document.visibilityState === 'visible' && document.hasFocus();
      } });
      if (extra || witness?.frameId !== 0 || witness.documentId !== owner || !valid(session)) return false;
      if (witness.result === true) return true;
      await delay(50);
    }
    return false;
  }

  async function navigate(session, frame) {
    const scope = session.offer;
    const formPurpose = scope.purpose === 'application_form';
    const stop = () => { if (live(session)) end(); };
    if (session.phase !== 'ready' || !exactKeys(frame, [...baseKeys, 'sequence', 'url', 'selectionDigest'])
        || frame.type !== 'automatic_reader_navigate' || !sameOffer(frame, scope) || frame.sequence !== 1
        || frame.selectionDigest !== scope.selectionDigest) return stop();
    session.phase = 'navigating';
    session.exact = frame.url;
    session.redirected = new Set();
    const address = helloAddress(frame.url);
    const result = async (outcome, evidence = null, witness = null) => {
      const url = outcome === 'publication_candidate' ? address.href : null;
      const evidenceDigest = !formPurpose && evidence ? await publicationDigest(scope, url, evidence) : null;
      if (!valid(session)) return stop();
      if (witness && (!await active(session, frame.url) || !await permission(session)
          || await documentId(witness.target, frame.url) !== witness.owner || !valid(session))) {
        return result('wrong_document');
      }
      const common = { ...binding(scope), sequence: 1, selectionDigest: scope.selectionDigest, outcome };
      const reply = formPurpose ? { type: 'application_form_result', ...common, form: evidence }
        : { type: 'automatic_reader_result', ...common, url, evidence, evidenceDigest };
      if (encoder.encode(JSON.stringify(reply)).length > FRAME_LIMIT) return result(formPurpose ? 'ambiguous' : 'insufficient_evidence');
      session.phase = 'settled';
      session.port.postMessage(reply);
    };
    try {
      if (!address || address.origin !== scope.origin
          || !await retainedSelectionMatches({
        sessionId: scope.readId, selectionDigest: scope.selectionDigest, url: address.href,
      }, frame.url) || !valid(session)) return stop();
      if (!await permission(session)) return result('permission_required');
      if (!valid(session) || !(await api.windows.get(session.windowId))?.focused || !valid(session)) return stop();
      const opened = await api.tabs.create({ windowId: session.windowId, active: true, url: frame.url });
      if (!valid(session) || !Number.isInteger(opened?.id) || opened.windowId !== session.windowId) return stop();
      session.tabId = opened.id;
      let tab = null;
      for (let attempt = 0; attempt < 100 && valid(session); attempt++) {
        tab = await active(session, frame.url);
        if (tab || session.redirected.has(session.tabId)) break;
        await delay(50);
      }
      if (!tab || session.redirected.has(session.tabId) || !valid(session)) return result('wrong_document');
      if (!await permission(session)) return result('permission_required');
      const owner = await documentId({ tabId: tab.id, frameIds: [0] }, frame.url);
      if (!owner || !valid(session)) return result('wrong_document');
      const target = { tabId: tab.id, documentIds: [owner] };
      session.phase = 'reading';
      if (!await awaitFocus(session, target, owner, frame.url)) return result('wrong_document');
      if (!await permission(session)) return result('permission_required');
      if (!valid(session)) return stop();
      const [observed, extra] = await api.scripting.executeScript({ target, world: 'ISOLATED',
        func: formPurpose ? inspectApplicationForm : readConfiguredPage,
        args: formPurpose ? [frame.url, formFieldKinds] : [frame.url, 'detail', null, false, false, true] });
      if (extra || observed?.frameId !== 0 || observed.documentId !== owner
          || !await active(session, frame.url) || !await permission(session)
          || await documentId(target, frame.url) !== owner || !valid(session)) return result('wrong_document');
      if (formPurpose) {
        const inspection = checkedFormInspection(observed.result, scope.origin);
        return result(inspection.outcome, inspection.form, { target, owner });
      }
      if (observed.result?.outcome === 'needs_navigation') return result('needs_navigation');
      const evidence = validatedEvidence(observed.result);
      return evidence ? result('publication_candidate', evidence, { target, owner }) : result('insufficient_evidence');
    } catch { if (valid(session)) return result('wrong_document'); stop(); }
  }

  async function beginReader(windowId) {
    const port = api.runtime.connectNative(HOST_NAME);
    const session = { port, windowId, phase: 'hello', deadline: Date.now() + lifetime };
    current = session;
    const accepted = new Promise(resolve => { session.resolve = resolve; });
    try {
      session.timer = setTimeout(() => { if (live(session)) end(); }, lifetime);
      port.onDisconnect.addListener(() => { if (live(session)) end(); });
      port.onMessage.addListener(async frame => {
        if (!valid(session)) return;
        if (session.phase !== 'hello') { void navigate(session, frame); return; }
        session.offer = offer(frame);
        if (!session.offer) return end();
        session.deadline = Math.min(session.deadline, session.offer.expiresAt * 1000);
        session.phase = 'permission';
        try {
          const granted = await permission(session);
          if (!valid(session)) return;
          if (granted) {
            ready(session, true);
            session.resolve({ state: waitingState(session) });
          } else {
            session.decision = 'permission_pending';
            session.resolve({ state: 'permission_required', origin: session.offer.origin, readId: session.offer.readId });
          }
        } catch { if (live(session)) end(); }
      });
      port.postMessage({ type: 'automatic_reader_hello', version: 2 });
      return await accepted;
    } catch {
      if (live(session)) end();
      return unavailable();
    }
  }

  async function start() {
    const owner = startOwner();
    if (!owner) return unavailable();
    try {
      const window = await api.windows.getLastFocused();
      if (starting !== owner || !window?.focused || window.incognito || window.type !== 'normal'
          || !Number.isInteger(window.id)) return unavailable();
      return await beginReader(window.id);
    } catch { return unavailable(); }
    finally { releaseStart(owner); }
  }

  function observeOpen(port, popupUrl, blocked = () => false) {
    const sender = port.sender;
    const disconnect = () => { try { port.disconnect(); } catch { /* Already closed. */ } };
    if (port.name !== 'approved_read_open' || sender?.id !== api.runtime.id
        || sender.url !== popupUrl || sender.tab !== undefined || blocked()) return disconnect();
    const owner = startOwner();
    if (!owner) return disconnect();

    const localEnd = performance.now() + 5000;
    let deadline = localEnd;
    const listeners = [];
    let stage = 'request', scope, clientId, sample, timer;
    const owned = () => starting === owner && performance.now() < deadline && !blocked();
    const browserId = value => Number.isSafeInteger(value) && value >= 0;

    function retireProof() {
      stage = 'closed';
      clearTimeout(timer);
      for (const [event, listener] of listeners) {
        try { event.removeListener(listener); } catch { /* The browser endpoint was retired. */ }
      }
      listeners.length = 0;
      releaseStart(owner);
    }

    function refuse() {
      if (stage === 'closed') return;
      retireProof();
      disconnect();
    }
    owner.cancel = refuse;

    function disconnected() {
      if (stage !== 'closed') retireProof();
    }

    async function matchesBrowser() {
      const window = await api.windows.getLastFocused();
      if (!owned() || window?.type !== 'normal' || window.incognito !== false
          || typeof window.focused !== 'boolean' || window.id !== scope.windowId) return false;
      const tabs = await api.tabs.query({ active: true, windowId: scope.windowId });
      if (!owned() || !Array.isArray(tabs) || tabs.length !== 1) return false;
      const [tab] = tabs;
      return tab?.id === scope.tabId && tab.windowId === scope.windowId
        && tab.active === true && tab.incognito === false;
    }

    async function popupClient() {
      const clients = await windowClients.matchAll({ type: 'window', includeUncontrolled: true });
      if (!owned() || !Array.isArray(clients)) return null;
      const popups = clients.filter(client => client?.url === popupUrl);
      const [popup] = popups;
      return popups.length === 1 && typeof popup.id === 'string' && popup.id.length > 0 && popup.id.length <= 128
        && popup.focused === true && popup.visibilityState === 'visible' && typeof popup.postMessage === 'function'
        && (clientId === undefined || clientId === popup.id) ? popup : null;
    }

    async function challenge() {
      try {
        if (!await matchesBrowser()) return refuse();
        const popup = await popupClient();
        if (!popup || !owned()) return refuse();
        clientId = popup.id;
        sample = crypto.randomUUID();
        stage = 'answer';
        popup.postMessage({ type: 'check_approved_popup', sample, windowId: scope.windowId, tabId: scope.tabId });
      } catch { refuse(); }
    }

    async function confirm() {
      try {
        if (!await matchesBrowser() || !await popupClient() || !owned()) return refuse();
      } catch { refuse(); return; }
      // The one opening proof is spent here. Nothing on the popup port
      // can cancel the native reader after this point. Only End can do so.
      const { windowId } = scope;
      retireProof();
      let reply;
      try { reply = await beginReader(windowId); } catch { reply = unavailable(); }
      try { port.postMessage(reply); } catch { /* The originating popup closed. */ }
      disconnect();
    }

    function onMessage(message) {
      if (!owned()) return refuse();
      if (stage === 'request' && exactKeys(message, ['type', 'windowId', 'tabId', 'expiresAt'])
          && Number.isSafeInteger(message.expiresAt)
          && message.type === 'start_approved_read' && browserId(message.windowId) && browserId(message.tabId)) {
        // Compare both monotonic timelines at the same origin. Dispatch latency
        // cannot extend the five seconds granted by the originating click.
        deadline = Math.min(localEnd, message.expiresAt - performance.timeOrigin);
        if (!owned()) return refuse();
        clearTimeout(timer);
        timer = setTimeout(refuse, Math.max(0, deadline - performance.now()));
        scope = { windowId: message.windowId, tabId: message.tabId };
        stage = 'sampling';
        void challenge();
      } else if (stage === 'answer' && exactKeys(message, ['type', 'sample', 'focused'])
          && message.type === 'approved_popup_checked' && message.sample === sample && message.focused === true) {
        stage = 'confirming';
        void confirm();
      } else refuse();
    }

    const tabChanged = id => { if (!scope || scope.tabId === id) refuse(); };
    try {
      for (const [event, listener] of [
        [port.onMessage, onMessage],
        [port.onDisconnect, disconnected],
        [api.windows.onFocusChanged, id => { if (!scope || scope.windowId !== id) refuse(); }],
        [api.windows.onRemoved, id => { if (!scope || scope.windowId === id) refuse(); }],
        [api.tabs.onActivated, tab => { if (!scope || scope.windowId === tab.windowId && scope.tabId !== tab.tabId) refuse(); }],
        [api.tabs.onRemoved, tabChanged],
        [api.tabs.onReplaced, (_added, removed) => tabChanged(removed)],
        [api.tabs.onUpdated, (id, change) => { if (change.status === 'loading' || 'url' in change) tabChanged(id); }],
      ]) {
        event.addListener(listener);
        listeners.push([event, listener]);
      }
      timer = setTimeout(refuse, Math.max(0, deadline - performance.now()));
    } catch { refuse(); }
  }
  api.tabs.onUpdated.addListener((tabId, change, tab) => {
    if (current?.tabId === tabId && current.phase === 'reading' && (change.status === 'loading' || 'url' in change)) return end();
    if (current?.phase === 'navigating' && tab?.windowId === current.windowId
        && (current.tabId === undefined || current.tabId === tabId) && 'url' in change && change.url !== current.exact) {
      if (current.redirected.size >= 16) return end();
      current.redirected.add(tabId);
    }
  });
  api.tabs.onRemoved.addListener(tabId => { if (current?.tabId === tabId) end(); });
  api.tabs.onActivated.addListener(({ tabId, windowId }) => {
    if (current?.phase === 'reading' && current.windowId === windowId && current.tabId !== tabId) end();
  });
  api.windows.onFocusChanged.addListener(windowId => { if (current && current.windowId !== windowId) end(); });
  function recovery() {
    const session = current;
    return { state: session && valid(session) ? session.decision ?? 'none' : 'none' };
  }

  return { start, approve, end, recovery, observeDecision, observeOpen, isOpen: () => starting !== null || current !== null };
}
