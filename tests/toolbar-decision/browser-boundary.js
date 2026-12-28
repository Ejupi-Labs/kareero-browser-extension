(() => {
  'use strict';

  // An ordinary document-start script installed by the loopback test window.
  if (window !== window.top || location.protocol !== 'http:' || location.hostname !== '127.0.0.1') return;

  const fixture = __TOOLBAR_FIXTURE__;
  const paired = fixture.profile === 'paired';
  const tabId = 41;
  const windowId = 42;
  const documentId = 'original-synthetic-job';
  const readSteps = ['tab', 'witness', 'extract', 'tab', 'witness', 'tab'];
  const eventNames = ['tabs.onActivated', 'tabs.onRemoved', 'tabs.onUpdated', 'windows.onFocusChanged'];
  if (paired) eventNames.push('permissions.onAdded', 'permissions.onRemoved');

  let ok = true;
  let reads = 0, writes = 0, grants = 0, calls = 0, observedAt = null;
  let manifestRead = false, deliveryLoaded = false, permissionChecked = false;
  let readStep = 0, armedKey = null, readAuthorized = false, closing = false;
  let synthetic = null;
  const subscriptions = new Map();

  function requireCondition(condition) {
    if (!condition) ok = false;
    if (!ok) throw new Error('Unexpected packaged toolbar activity');
  }

  const exact = (value, keys) => value !== null && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
  const only = (array, value) => Array.isArray(array) && array.length === 1 &&
    Object.keys(array).length === 1 && array[0] === value;
  const canonicalTime = value => typeof value === 'string' && value.length === 24 &&
    !value.startsWith('0000') && Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value;
  const functionText = func => typeof func === 'function' ? Function.prototype.toString.call(func) : null;
  const ready = () => ok && !!synthetic && manifestRead && deliveryLoaded &&
    (!paired || permissionChecked) && subscriptions.size === eventNames.length && !closing;

  Object.defineProperty(window, 'toolbarProbe', {
    value: () => ({ok, ready: ready(), reads, writes, grants, calls, observedAt}),
    writable: false,
    configurable: false,
  });

  const job = typeof fixture.url === 'string' && fixture.url.match(
    /^https:\/\/jobs\.lever\.co\/[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/u,
  );
  requireCondition((paired || fixture.profile === 'chromium') &&
    typeof fixture.title === 'string' && fixture.title.length > 0 && fixture.title.length <= 200 &&
    !!job && fixture.jobId === job[1] && fixture.jobId !== '00000000-0000-0000-0000-000000000000');
  const manifest = fixture.manifest;
  requireCondition(manifest?.action?.default_popup === 'popup.html' && (paired
    ? manifest.browser_specific_settings?.gecko?.id === 'listing-inbox@kareero.org' &&
      manifest.optional_permissions?.includes('nativeMessaging')
    : manifest.permissions?.includes('nativeMessaging') &&
      manifest.background?.service_worker === 'listing-delivery-background.mjs'));

  function isolatePage() {
    const frame = document.createElement('iframe');
    frame.setAttribute('sandbox', 'allow-same-origin');
    frame.setAttribute('inert', '');
    frame.setAttribute('aria-hidden', 'true');
    frame.tabIndex = -1;
    frame.style.cssText = 'position:fixed;left:-10000px;top:0;width:640px;height:480px;border:0;pointer-events:none';
    document.body.append(frame);
    const page = frame.contentDocument;
    requireCondition(!!page?.body && page.URL === 'about:blank');
    const header = page.createElement('header');
    header.className = 'posting-header';
    const headline = page.createElement('div');
    headline.className = 'posting-headline';
    const heading = page.createElement('h1');
    heading.textContent = fixture.title;
    const link = page.createElement('a');
    link.setAttribute('href', fixture.url + '/apply');
    link.textContent = 'Apply for this job';
    headline.append(heading);
    header.append(headline, link);
    page.body.append(header);
    synthetic = {frame, page};
  }
  window.addEventListener('DOMContentLoaded', isolatePage, {once: true});

  function extracted(request) {
    // The injected declaration is the exact packaged function. Only its three
    // browser globals are provided here, with the original popup left intact.
    const document = synthetic.page;
    const location = Object.freeze({href: fixture.url});
    const getComputedStyle = node => synthetic.frame.contentWindow.getComputedStyle(node);
    __EXTRACT_LISTING__
    requireCondition(functionText(request.func) === functionText(extractListing));
    const result = extractListing(...request.args);
    const observation = result?.observation;
    requireCondition(exact(result, ['kind', 'observation']) && result.kind === 'preview' &&
      exact(observation, ['schemaVersion', 'source', 'title', 'employer', 'excerpt', 'observedAt']) &&
      observation.schemaVersion === 2 && observation.title === fixture.title &&
      observation.employer === null && observation.excerpt === null &&
      observation.observedAt === request.args[1] &&
      exact(observation.source, ['kind', 'origin', 'listingId', 'originalUrl']) &&
      observation.source.kind === 'lever-posting' && observation.source.origin === 'https://jobs.lever.co' &&
      observation.source.listingId === fixture.jobId && observation.source.originalUrl === fixture.url);
    observedAt = observation.observedAt;
    return result;
  }

  function isReadKey(event) {
    return event.isTrusted && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey &&
      !event.shiftKey && (event.key === 'Enter' || event.key === ' ');
  }

  window.addEventListener('keydown', event => {
    armedKey = isReadKey(event) && event.target === document.getElementById('read') &&
      event.target === document.activeElement ? event.key : null;
  }, true);
  // A Space click follows keyup. Clear its authorization after that dispatch.
  window.addEventListener('keyup', event => {
    if (armedKey === event.key) setTimeout(() => { armedKey = null; }, 0);
  }, true);
  window.addEventListener('focusin', () => { armedKey = null; }, true);
  window.addEventListener('click', event => {
    const button = event.target instanceof Element && event.target.closest('button');
    if (!['read', 'read-again'].includes(button?.id)) return;
    requireCondition(ready() && !readAuthorized && !!armedKey && button.id === 'read' &&
      button === document.activeElement && event.isTrusted && event.detail === 0);
    armedKey = null;
    readAuthorized = true;
  }, true);
  window.addEventListener('pagehide', () => { closing = true; }, {once: true, capture: true});

  function step(name) {
    requireCondition(ready() && readAuthorized && readSteps[readStep] === name);
    readStep++;
  }

  function surface(methods) {
    return new Proxy(Object.freeze(methods), {
      get(target, name, receiver) {
        requireCondition(Object.hasOwn(target, name));
        return Reflect.get(target, name, receiver);
      },
    });
  }

  function eventApi(name) {
    return surface({
      addListener(...args) {
        calls++;
        requireCondition(args.length === 1 && typeof args[0] === 'function' &&
          manifestRead && !deliveryLoaded && !closing && !subscriptions.has(name));
        subscriptions.set(name, args[0]);
      },
      removeListener(...args) {
        calls++;
        requireCondition(closing && args.length === 1 && subscriptions.get(name) === args[0]);
        subscriptions.delete(name);
      },
    });
  }

  function denied(kind) {
    return () => {
      calls++;
      if (kind === 'write') writes++;
      if (kind === 'grant') grants++;
      requireCondition(false);
    };
  }

  function result(value) { return [{frameId: 0, documentId, result: value}]; }

  const emptyInbox = {
    outcome: 'EMPTY', currentSlot: null, received: false, priorReceived: false, canCheck: false,
    canRetry: false, canSend: true, retryToken: null, operationToken: null,
  };
  let returningLoad = false;
  const runtime = surface({
    id: paired ? manifest.browser_specific_settings.gecko.id : undefined,
    getManifest(...args) {
      calls++;
      requireCondition(args.length === 0 && !manifestRead && !closing);
      manifestRead = true;
      return JSON.parse(JSON.stringify(manifest));
    },
    sendMessage(...args) {
      calls++;
      const message = args[0];
      if (message?.action === 'send' || message?.action === 'retry') writes++;
      requireCondition(manifestRead && !deliveryLoaded && !closing && subscriptions.size === eventNames.length &&
        (!paired || permissionChecked) && exact(message, ['channel', 'action']) &&
        message.channel === 'listing-delivery' && message.action === 'load' &&
        (paired ? args.length === 1 : args.length === 2 && typeof args[1] === 'function'));
      deliveryLoaded = true;
      if (paired) return Promise.resolve({...emptyInbox});
      queueMicrotask(() => {
        returningLoad = true;
        try { args[1]({...emptyInbox}); }
        finally { returningLoad = false; }
      });
    },
    get lastError() {
      requireCondition(returningLoad);
      return undefined;
    },
    connect: denied('write'),
    sendNativeMessage: denied('write'),
    connectNative: denied('write'),
  });

  const tabs = surface({
    onActivated: eventApi('tabs.onActivated'),
    onRemoved: eventApi('tabs.onRemoved'),
    onUpdated: eventApi('tabs.onUpdated'),
    async query(...args) {
      calls++;
      const query = args[0];
      requireCondition(args.length === 1 && exact(query, ['active', 'lastFocusedWindow']) &&
        query.active === true && query.lastFocusedWindow === true);
      step('tab');
      return [{id: tabId, windowId, url: fixture.url, active: true}];
    },
    create: denied(), update: denied(), remove: denied(),
  });

  const scripting = surface({
    async executeScript(...args) {
      calls++;
      const request = args[0];
      if (request && Object.hasOwn(request, 'args')) {
        reads++;
        requireCondition(args.length === 1 && exact(request, ['target', 'func', 'args']) &&
          exact(request.target, ['tabId', 'documentIds']) && request.target.tabId === tabId &&
          only(request.target.documentIds, documentId) && Array.isArray(request.args) &&
          request.args.length === 2 && Object.keys(request.args).length === 2 &&
          request.args[0] === fixture.url && canonicalTime(request.args[1]));
        step('extract');
        return result(extracted(request));
      }
      requireCondition(args.length === 1 && exact(request, ['target', 'func']) &&
        exact(request.target, ['tabId', 'frameIds']) && request.target.tabId === tabId &&
        only(request.target.frameIds, 0) && functionText(request.func) === '() => true');
      step('witness');
      requireCondition(synthetic.frame.isConnected && synthetic.frame.contentDocument === synthetic.page);
      return result(true);
    },
  });

  const permissions = surface({
    ...(paired ? {
      onAdded: eventApi('permissions.onAdded'),
      onRemoved: eventApi('permissions.onRemoved'),
      async getAll(...args) {
        calls++;
        requireCondition(manifestRead && !permissionChecked && !closing && args.length === 0 &&
          subscriptions.has('permissions.onAdded') && subscriptions.has('permissions.onRemoved'));
        permissionChecked = true;
        return {permissions: ['nativeMessaging'], data_collection: ['browsingActivity', 'websiteContent']};
      },
    } : {}),
    request: denied('grant'),
    remove: denied('grant'),
  });

  const windows = surface({onFocusChanged: eventApi('windows.onFocusChanged'), create: denied(), update: denied(), remove: denied()});
  const api = surface({runtime, tabs, scripting, permissions, windows});
  Object.defineProperties(window, {
    browser: {value: paired ? api : undefined},
    chrome: {value: paired ? undefined : api},
  });
})();
