import { extractListing, FIXTURE_URL } from './listing.mjs';

const messages = {
  initial: '',
  reading: 'Reading this listing…',
  preview: 'Listing ready to review.',
  inaccessible: 'Kareero couldn’t read this tab. Keep viewing the page, or reopen the browser action on a supported listing and try again.',
  unsupported: 'Open a supported Odoo job listing, then try again.',
  unverifiable: 'This listing couldn’t be verified. Open it from the Odoo jobs list and try again.',
  changed: 'The page changed. Open the listing you want and read it again.',
  unavailable: 'Couldn’t read this listing right now. Try again.',
  timeout: 'Reading took too long. Try again.'
};

function exactKeys(value, keys) {
  return value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).sort().join('|') === [...keys].sort().join('|');
}
function validObservation(value, timestamp) {
  if (!exactKeys(value, ['schemaVersion', 'source', 'title', 'employer', 'excerpt', 'observedAt']) || !exactKeys(value.source, ['kind', 'origin', 'listingId', 'originalUrl'])) return false;
  const validText = (text, max) => typeof text === 'string' && text.length > 0 && text.length <= max && !/[\u0000-\u001f\u007f-\u009f]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(text);
  return value.schemaVersion === 1 && value.source.kind === 'odoo-recruitment' && value.source.origin === 'http://127.0.0.1:18669' && value.source.listingId === '1' && value.source.originalUrl === FIXTURE_URL && validText(value.title, 200) && (value.employer === null || validText(value.employer, 200)) && (value.excerpt === null || validText(value.excerpt, 1000)) && value.observedAt === timestamp && new TextEncoder().encode(JSON.stringify(value)).length <= 16384;
}
function frame(results) {
  if (!Array.isArray(results) || results.length !== 1) return null;
  const entry = results[0];
  return entry?.frameId === 0 && typeof entry.documentId === 'string' && entry.documentId.length > 0 && entry.documentId.length <= 256 ? entry : null;
}
function sameTab(a, b) { return !!a && !!b && a.id === b.id && a.windowId === b.windowId && a.url === b.url && b.active === true; }

export function createController({api, view, timeoutMs = 8000, now = () => new Date()}) {
  let generation = 0, disposed = false, busy = false, context = null, observation = null;
  const listeners = [];
  const listen = (event, handler) => { if (event?.addListener) { event.addListener(handler); listeners.push([event, handler]); } };
  const paint = (state, data = null) => { if (!disposed) view.render({state, message: messages[state], observation: data}); };
  const invalidate = () => {
    if (disposed || (!busy && !observation)) return;
    generation++; busy = false; context = null; observation = null; paint('changed');
  };
  listen(api.tabs?.onActivated, info => { if ((busy || observation) && (!context || info.windowId === context.windowId && info.tabId !== context.id)) invalidate(); });
  listen(api.tabs?.onRemoved, tabId => { if (context?.id === tabId) invalidate(); });
  listen(api.tabs?.onUpdated, (tabId, change) => { if (context?.id === tabId && (change?.status === 'loading' || 'url' in (change ?? {}))) invalidate(); });
  listen(api.windows?.onFocusChanged, windowId => { if ((busy || observation) && (!context || windowId !== context.windowId)) invalidate(); });
  paint('initial');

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
    if (tab.url !== FIXTURE_URL) return {state: 'unsupported'};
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
    if (!exactKeys(data, ['kind', 'observation']) || data.kind !== 'preview' || !validObservation(data.observation, timestamp)) return {state: 'unverifiable'};
    return {state: 'preview', observation: data.observation};
  }
  async function read() {
    if (disposed || busy) return;
    const token = ++generation; busy = true; observation = null; context = null; paint('reading');
    let timer;
    try {
      const deadline = new Promise(resolve => { timer = setTimeout(() => resolve({state: 'timeout'}), timeoutMs); });
      const result = await Promise.race([operation(token).catch(() => ({state: 'unavailable'})), deadline]);
      if (disposed || token !== generation || !result) return;
      busy = false;
      if (result.state === 'timeout') { generation++; context = null; }
      observation = result.observation ?? null; paint(result.state, observation);
    } finally { clearTimeout(timer); }
  }
  function dispose() { disposed = true; generation++; busy = false; context = null; observation = null; for (const [event, handler] of listeners) event.removeListener(handler); }
  return {read, dispose};
}

export function mountPopup(doc, api) {
  const button = doc.getElementById('read'), status = doc.getElementById('status'), preview = doc.getElementById('preview');
  const fields = Object.fromEntries(['title', 'employer', 'source', 'url', 'time', 'excerpt'].map(key => [key, doc.getElementById(key)]));
  const view = {render({state, message, observation}) {
    button.setAttribute('aria-disabled', String(state === 'reading'));
    status.textContent = message;
    preview.hidden = !observation;
    if (!observation) { for (const field of Object.values(fields)) field.textContent = ''; return; }
    fields.title.textContent = observation.title;
    fields.employer.textContent = observation.employer ?? 'Employer not identified on this listing.';
    fields.source.textContent = `Odoo Recruitment · Job ${observation.source.listingId}`;
    fields.url.textContent = observation.source.originalUrl;
    fields.time.textContent = `${observation.observedAt} (UTC)`;
    fields.excerpt.textContent = observation.excerpt ?? 'No excerpt was available on this listing.';
  }};
  const controller = createController({api, view});
  button.addEventListener('click', event => { if (event.isTrusted) return controller.read(); });
  doc.defaultView.addEventListener('pagehide', controller.dispose, {once: true});
  return controller;
}

if (typeof document !== 'undefined') mountPopup(document, globalThis.browser ?? globalThis.chrome);
