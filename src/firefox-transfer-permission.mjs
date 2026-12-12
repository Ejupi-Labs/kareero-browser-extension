const dataTypes = ['browsingActivity', 'websiteContent'];
const checkingPermission = 'Checking Firefox delivery permission. You can still read this listing.';

async function readGrant(api) {
  try {
    const grants = await api.permissions.getAll();
    if (!Array.isArray(grants.permissions) || !Array.isArray(grants.data_collection)) return null;
    return grants.permissions.includes('nativeMessaging') && dataTypes.every(type => grants.data_collection.includes(type));
  } catch {
    return null;
  }
}

export async function hasFirefoxTransfer(api) { return await readGrant(api) === true; }

async function requestTransferGrant(api, event, readAfterRejection = () => readGrant(api)) {
  if (event?.isTrusted !== true) return false;
  try {
    // Firefox needs the permission request inside the original user activation.
    const granted = await api.permissions.request({permissions: ['nativeMessaging'], data_collection: [...dataTypes]});
    if (granted === true) return readGrant(api);
    return granted === false ? false : null;
  } catch {
    return readAfterRejection();
  }
}

export async function allowFirefoxTransfer(api, event) { return await requestTransferGrant(api, event) === true; }

export function mountFirefoxConsent(doc, api, changed, presentation = {}) {
  const region = doc.createElement('section');
  region.setAttribute('aria-label', 'Local delivery permission');
  const explainer = doc.createElement('p');
  explainer.id = 'local-delivery-disclosure';
  explainer.textContent = 'Send shares the title, employer if listed, excerpt, original URL, source, listing ID and read time with your Browser inbox on this device. Firefox remembers native messaging, browsing activity and website content permissions in this profile.';
  const button = doc.createElement('button');
  button.id = 'allow-local-delivery';
  button.type = 'button';
  button.hidden = true;
  button.textContent = 'Allow local delivery';
  button.className = 'secondary';
  button.setAttribute('aria-describedby', 'local-delivery-status local-delivery-disclosure');
  const details = doc.createElement('details');
  const summary = doc.createElement('summary');
  summary.textContent = 'Pair with the desktop';
  const setup = doc.createElement('p');
  setup.textContent = 'Use the Firefox pairing command from the matching Kareero desktop build under this OS account. The host can receive only from the Kareero Listing Inbox add-on. Pairing alone sends nothing.';
  details.append(summary, setup);
  const status = doc.createElement('p');
  status.id = 'local-delivery-status';
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  status.setAttribute('aria-atomic', 'true');
  const announce = text => { if (status.textContent !== text) status.textContent = text; };
  region.append(button, status);
  const disclosure = doc.createElement('div');
  disclosure.className = 'local-delivery-disclosure';
  disclosure.append(details, explainer);
  const preview = doc.getElementById('preview');
  const delivery = doc.getElementById('delivery');
  // Keep consent next to the listing cue, in the same position as Send.
  // Setup instructions follow both, even when pairing details are expanded.
  delivery.before(region);
  preview.before(disclosure);
  let allowed = false, revision = 0, disposed = false, promptPosition = null;
  const supported = typeof api.permissions?.getAll === 'function' && typeof api.permissions?.request === 'function';
  const settle = (result, ticket, message = '') => {
    if (disposed || ticket !== revision) return;
    const hadFocus = doc.activeElement === button && doc.hasFocus?.() !== false;
    const reveal = hadFocus && (promptPosition ? presentation.owns?.(promptPosition) : presentation.ownsFocused?.(button));
    promptPosition = null;
    presentation.beforeChange?.();
    allowed = result === true;
    button.hidden = allowed || result === null || !supported;
    button.disabled = false;
    announce(allowed ? 'Local delivery is allowed.'
      : result === null || !supported ? 'Firefox delivery permission is unavailable. Reopen this popup to check again.'
      : message || 'Local delivery is off. Choose Allow local delivery to send after review.');
    changed(!allowed);
    if (hadFocus && button.hidden) {
      const send = doc.getElementById('send');
      const canSend = allowed && send && !send.hidden && !send.closest('[hidden]') &&
        !send.disabled && send.getAttribute('aria-disabled') !== 'true';
      const target = canSend ? send : doc.getElementById('read');
      if (presentation.returned) presentation.returned(target, status, reveal);
      else target.focus();
    }
  };
  const refresh = (removed = false) => {
    const ticket = ++revision;
    presentation.beforeChange?.();
    allowed = false;
    if (supported) announce(checkingPermission);
    changed(removed);
    void readGrant(api).then(value => settle(value, ticket));
  };
  button.addEventListener('click', event => {
    if (!event.isTrusted || !supported || button.disabled) return;
    const ticket = ++revision;
    promptPosition = presentation.started?.(button);
    const result = requestTransferGrant(api, event, async () => {
      // Let the click disable Allow even when the request throws synchronously.
      await Promise.resolve();
      if (disposed || ticket !== revision) return null;
      presentation.beforeChange?.();
      announce(checkingPermission);
      changed();
      presentation.pending?.(promptPosition, status);
      return readGrant(api);
    });
    button.disabled = true;
    void result.then(value => settle(value, ticket, 'Local delivery is off. Your preview stays available. Choose Allow local delivery to try again.'));
  });
  const added = () => refresh();
  const removed = () => refresh(true);
  api.permissions?.onAdded?.addListener(added);
  api.permissions?.onRemoved?.addListener(removed);
  refresh();
  return {
    allowed: () => allowed,
    feedback: status,
    allow: button,
    pair: summary,
    dispose() {
      disposed = true;
      api.permissions?.onAdded?.removeListener(added);
      api.permissions?.onRemoved?.removeListener(removed);
    },
  };
}
