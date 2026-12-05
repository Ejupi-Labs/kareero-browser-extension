const preflightKeys = ['type', 'sessionId', 'grantRevision', 'seq', 'actionId', 'attemptRef', 'purpose',
  'pageRef', 'identity', 'witnessRef', 'deadline'];
const fillKeys = ['type', 'sessionId', 'grantRevision', 'seq', 'actionId', 'readyRef', 'password'];
const refusal = new Set(['mfa', 'passkey', 'sso', 'captcha', 'ambiguous_account']);
const uuid = value => typeof value === 'string'
  && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(value);
const elementId = value => typeof value === 'string' && /^[a-zA-Z][a-zA-Z0-9_-]{0,63}$/u.test(value);
const text = (value, limit) => typeof value === 'string' && value.length > 0 && value.length <= limit
  && !/[\p{Cc}\p{Cs}]/u.test(value);
const exact = (object, keys) => object && Object.getPrototypeOf(object) === Object.prototype
  && Object.keys(object).length === keys.length && keys.every(key => Object.hasOwn(object, key));
const canonical = value => {
  if (!text(value, 1024) || /[?#]/u.test(value)) return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && url.href === value && !url.username && !url.password ? url : null;
  } catch {
    return null;
  }
};

function sameIdentity(first, second) {
  if (!exact(first, ['origin', 'realm', 'account']) || first.origin !== second.origin || first.account !== second.account) {
    return false;
  }
  return second.realm.kind === 'single' ? exact(first.realm, ['kind']) && first.realm.kind === 'single'
    : exact(first.realm, ['kind', 'key']) && first.realm.kind === 'tenant' && first.realm.key === second.realm.key;
}

function visible(element) {
  if (!element?.isConnected || element.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
  let node = element;
  for (let depth = 0; node && depth < 64; depth++, node = node.parentElement) {
    const style = getComputedStyle(node);
    if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
  }
  if (node) return false;
  const box = element.getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}

function unique(id) {
  const nodes = document.querySelectorAll('#' + id);
  return nodes.length === 1 ? nodes[0] : null;
}

function hit(control) {
  const box = control.getBoundingClientRect();
  return document.hasFocus() && box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight
    && control.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
}

function validRoute(route) {
  if (!exact(route, ['pageUrl', 'destination', 'purpose', 'identity', 'formId', 'accountMarkerId',
    'realmMarkerId', 'realmLabel', 'accountInputId', 'passwordInputId', 'passwordLabel', 'checkpoints'])) return false;
  if (!exact(route.identity, ['origin', 'realm', 'account']) || !text(route.identity.account, 256)
      || !text(route.realmLabel, 128) || !text(route.passwordLabel, 128)) return false;
  const { realm, origin } = route.identity;
  const ids = [route.formId, route.accountMarkerId, route.realmMarkerId, route.accountInputId, route.passwordInputId];
  if (!Array.isArray(route.checkpoints) || route.checkpoints.length > 8) return false;
  for (const marker of route.checkpoints) {
    if (!exact(marker, ['id', 'reason']) || !refusal.has(marker.reason)) return false;
    ids.push(marker.id);
  }
  return typeof origin === 'string' && ['sign_in', 'registration'].includes(route.purpose) && canonical(route.pageUrl)?.origin === origin
    && canonical(route.destination)?.origin === origin && ids.every(elementId) && new Set(ids).size === ids.length
    && ((exact(realm, ['kind']) && realm.kind === 'single') ||
      (exact(realm, ['kind', 'key']) && realm.kind === 'tenant' && text(realm.key, 128)));
}

function liveForm(route) {
  if (window !== window.top || document.visibilityState !== 'visible' || location.href !== route.pageUrl) {
    return { reason: 'stale_page' };
  }
  for (const marker of route.checkpoints) {
    if (Array.from(document.querySelectorAll('#' + marker.id)).some(visible)) return { reason: marker.reason };
  }
  const realm = unique(route.realmMarkerId);
  const accountMarker = unique(route.accountMarkerId);
  const form = unique(route.formId);
  const account = unique(route.accountInputId);
  const password = unique(route.passwordInputId);
  if (!visible(realm) || realm.innerText.trim() !== route.realmLabel || !visible(accountMarker)
      || accountMarker.innerText.trim() !== route.identity.account) return { reason: 'scope_mismatch' };
  if (!visible(form) || form.tagName !== 'FORM' || form.getAttribute('action') === null
      || form.action !== route.destination || form.method !== 'post' || !['', '_self'].includes(form.target)
      || form.elements.length > 12) return { reason: 'unsupported_form' };
  if (!visible(account) || account.form !== form || account.tagName !== 'INPUT' || !['text', 'email'].includes(account.type)
      || account.value !== route.identity.account) return { reason: 'ambiguous_account' };
  const inputs = Array.from(form.elements).filter(node => node.tagName === 'INPUT');
  if (inputs.some(node => /(?:^|\s)one-time-code(?:\s|$)/iu.test(node.autocomplete))) return { reason: 'mfa' };
  const expectedAutocomplete = route.purpose === 'sign_in' ? 'current-password' : 'new-password';
  if (!visible(password) || password.form !== form || password.type !== 'password' || !inputs.includes(password)
      || inputs.filter(node => node.type === 'password').length !== 1 || password.autocomplete !== expectedAutocomplete
      || password.readOnly || password.matches(':disabled, [aria-disabled="true"]') || !hit(password)) {
    return { reason: 'unsupported_form' };
  }
  const [label, extra] = Array.from(password.labels ?? []);
  if (extra || !visible(label) || label.innerText.trim() !== route.passwordLabel) return { reason: 'unsupported_form' };
  return { nodes: [realm, accountMarker, form, account, password, label], password };
}

function sameNodes(first, current) {
  return current.nodes?.every((node, index) => first.nodes[index] === node);
}

export function createPortalCredentialEvaluator() {
  let observation = null;
  let ready = null;
  let observing = false;
  const encoder = new TextEncoder();

  async function observe(route, session) {
    if (observing) return null;
    observing = true;
    observation = null;
    ready = null;
    try {
      if (!validRoute(route) || !exact(session, ['sessionId', 'grantRevision', 'pageRef']) || !uuid(session.sessionId)
          || !uuid(session.pageRef) || !Number.isInteger(session.grantRevision)
          || session.grantRevision < 1 || session.grantRevision > 0xffffffff) return null;
      route = structuredClone(route);
      session = structuredClone(session);
      const current = liveForm(route);
      if (!current.nodes) return { outcome: 'unavailable', reason: current.reason };
      const bytes = await crypto.subtle.digest('SHA-256', encoder.encode(JSON.stringify(route)));
      const formDigest = Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');
      if (!sameNodes(current, liveForm(route))) return { outcome: 'unavailable', reason: 'stale_page' };
      const witness = { session: { sessionId: session.sessionId, grantRevision: session.grantRevision },
        identity: route.identity, purpose: route.purpose, pageRef: session.pageRef, witnessRef: crypto.randomUUID(),
        formDigest, destination: route.destination, topLevel: true };
      observation = { route: structuredClone(route), witness: structuredClone(witness), current };
      return { outcome: 'observed', witness };
    } finally { observing = false; }
  }

  function preflight(frame) {
    const selected = observation;
    ready = null;
    // Each observed witness permits one broker preflight. Re-observe before a new action.
    observation = null;
    if (!selected || !exact(frame, preflightKeys) || frame.type !== 'credential_preflight') return null;
    const { witness, current, route } = selected;
    const remaining = frame.deadline - Date.now();
    const expires = performance.now() + remaining;
    if (!uuid(frame.actionId) || !uuid(frame.attemptRef) || !Number.isInteger(frame.seq) || frame.seq < 1
        || frame.seq >= 0xffffffff || !Number.isSafeInteger(frame.deadline) || remaining <= 0 || remaining > 30_000
        || frame.sessionId !== witness.session.sessionId || frame.grantRevision !== witness.session.grantRevision
        || frame.pageRef !== witness.pageRef || frame.witnessRef !== witness.witnessRef || frame.purpose !== witness.purpose
        || !sameIdentity(frame.identity, witness.identity) || !sameNodes(current, liveForm(route))
        || Date.now() >= frame.deadline || performance.now() >= expires) return null;
    const readyRef = crypto.randomUUID();
    ready = { ...selected, readyRef, deadline: frame.deadline, expires, seq: frame.seq + 1, actionId: frame.actionId };
    return { type: 'credential_ready', sessionId: frame.sessionId, seq: frame.seq, actionId: frame.actionId, readyRef };
  }

  function fill(frame) {
    const admitted = ready;
    ready = null;
    if (!admitted || !exact(frame, fillKeys) || frame.type !== 'credential_fill') return null;
    const { witness, current, route } = admitted;
    const result = (outcome, reason) => ({ type: 'credential_result', sessionId: witness.session.sessionId,
      seq: admitted.seq, actionId: admitted.actionId, outcome, ...(reason ? { reason } : {}) });
    const elapsed = () => Date.now() >= admitted.deadline || performance.now() >= admitted.expires;
    if (frame.sessionId !== witness.session.sessionId || frame.grantRevision !== witness.session.grantRevision
        || frame.seq !== admitted.seq || frame.actionId !== admitted.actionId || frame.readyRef !== admitted.readyRef) {
      return result('no_effect', 'scope_mismatch');
    }
    if (typeof frame.password !== 'string' || frame.password.length === 0 || frame.password.length > 1024
        || /[\0\r\n\p{Cs}]/u.test(frame.password) || encoder.encode(frame.password).length > 1024) {
      return result('no_effect', 'unsupported_form');
    }
    const live = liveForm(route);
    if (elapsed()) return result('no_effect', 'revoked');
    if (refusal.has(live.reason)) return result('awaiting_person', live.reason);
    if (!sameNodes(current, live)) return result('no_effect', live.reason ?? 'stale_page');
    try {
      live.password.value = frame.password;
      live.password.dispatchEvent(new Event('input', { bubbles: true }));
      if (elapsed() || !sameNodes(current, liveForm(route))) return result('uncertain');
      live.password.dispatchEvent(new Event('change', { bubbles: true }));
      return result(!elapsed() && sameNodes(current, liveForm(route)) ? 'filled' : 'uncertain');
    } catch { return result('uncertain'); }
  }

  return { observe, preflight, fill };
}
