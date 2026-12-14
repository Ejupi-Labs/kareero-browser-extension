import test from 'node:test';
import assert from 'node:assert/strict';
import { allowFirefoxTransfer, hasFirefoxTransfer, mountFirefoxConsent } from '../src/firefox-transfer-permission.mjs';

const grant = () => ({permissions: ['storage', 'nativeMessaging'], data_collection: ['browsingActivity','websiteContent']});

test('Firefox checks every grant in the profile and treats missing support as unavailable', async () => {
  for (const permissions of [null, {}, {permissions:['nativeMessaging']},
    {permissions:[],data_collection:['browsingActivity','websiteContent']},
    {permissions:['nativeMessaging'],data_collection:['websiteContent']},
    {permissions:['nativeMessaging'],data_collection:['browsingActivity']}]) {
    assert.equal(await hasFirefoxTransfer({permissions:{getAll:async () => permissions}}), false);
  }
  assert.equal(await hasFirefoxTransfer({}), false);
  assert.equal(await hasFirefoxTransfer({permissions:{getAll:async () => grant()}}), true);
});

test('a trusted activation synchronously requests the exact scope then reads back all grants', async () => {
  const calls = [];
  let effective = {};
  const api = {permissions: {
    request(options) { calls.push(options); return Promise.resolve(true); },
    async getAll() { return effective; },
  }};
  assert.equal(await allowFirefoxTransfer(api, {isTrusted:false}), false);
  assert.equal(calls.length, 0);
  const pending = allowFirefoxTransfer(api, {isTrusted:true});
  assert.deepEqual(calls, [{permissions:['nativeMessaging'],data_collection:['browsingActivity','websiteContent']}]);
  assert.equal(await pending, false);
  effective = grant();
  assert.equal(await allowFirefoxTransfer(api, {isTrusted:true}), true);
  api.permissions.request = async () => false;
  assert.equal(await allowFirefoxTransfer(api, {isTrusted:true}), false);
});

test('permission setup, refusal and revocation keep the local preview usable', async () => {
  const flush = () => new Promise(resolve => setImmediate(resolve));
  const event = () => {
    const listeners = new Set();
    return {
      addListener: fn => listeners.add(fn), removeListener: fn => listeners.delete(fn),
      emit() { for (const fn of listeners) fn(); },
    };
  };
  const nodes = [];
  const node = tag => {
    const listeners = new Map();
    const attributes = new Map();
    const element = {
      tag, addEventListener: (key, fn) => listeners.set(key, fn), append() {}, before() {},
      setAttribute: (key, value) => attributes.set(key, value), getAttribute: key => attributes.get(key),
      activate() { listeners.get('click')?.({isTrusted: true}); }, focus() { doc.activeElement = element; },
      closest: () => null,
    };
    nodes.push(element);
    return element;
  };
  const controls = new Map(['read','send','delivery','delivery-status','preview'].map(id => [id, node(id)]));
  controls.get('preview').parentElement = {classList: new Set()};
  const doc = {getElementById: id => controls.get(id), createElement: node, activeElement: null,
    focused: true, hasFocus() { return this.focused; }};
  let effective = {}, accept = false, requests = 0;
  const permissions = {
    getAll: async () => effective, onAdded: event(), onRemoved: event(),
    async request() { requests++; if (accept) effective = grant(); return accept; },
  };
  const consent = mountFirefoxConsent(doc, {permissions}, () => {});
  const setup = nodes.find(n => n.tag === 'button'), status = nodes.find(n => n.id === 'local-delivery-status');
  const disclosure = nodes.find(n => n.id === 'local-delivery-disclosure');
  for (const scope of ['native messaging', 'browsing activity', 'website content', 'profile', 'title', 'employer',
    'excerpt', 'URL', 'source', 'listing ID', 'read time', 'Browser inbox']) {
    assert.ok(disclosure.textContent.toLowerCase().includes(scope.toLowerCase()), 'missing disclosure of ' + scope);
  }
  assert.match(setup.getAttribute('aria-describedby'), /local-delivery-disclosure/);
  await flush();
  assert.equal(requests, 0);
  assert.equal(consent.allowed(), false);
  assert.equal(setup.hidden, true); // Unsupported grant readback keeps Read available.
  effective = {permissions:[],data_collection:[]};
  permissions.onAdded.emit();
  await flush();
  assert.equal(setup.hidden, false);
  setup.focus();
  setup.activate();
  await flush();
  assert.match(status.textContent, /You can still read listings/);
  assert.match(status.textContent, /local delivery is off/i);
  assert.equal(status.getAttribute('role'), 'status');
  assert.equal(status.getAttribute('aria-live'), 'polite');
  assert.equal(doc.activeElement, setup);
  accept = true;
  setup.activate();
  await flush();
  assert.equal(consent.allowed(), true);
  assert.equal(setup.hidden, true);
  assert.equal(doc.activeElement, controls.get('send'));
  effective = {permissions:[],data_collection:[]};
  permissions.onRemoved.emit();
  assert.equal(consent.allowed(), false);
  await flush();
  assert.equal(setup.hidden, false);
  assert.equal(requests, 2);
  const descriptionIds = setup.getAttribute('aria-describedby').split(' ');
  const description = descriptionIds.map(id => nodes.find(n => n.id === id))
    .filter(n => n && n.getAttribute('role') !== 'status' && n.getAttribute('aria-live') !== 'polite')
    .map(n => n.textContent).join(' ');
  assert.equal(description, status.textContent + ' ' + disclosure.textContent);
  consent.dispose();

  const reopened = mountFirefoxConsent(doc, {permissions}, () => {});
  const reopenedStatus = nodes.filter(n => n.id === 'local-delivery-status').at(-1);
  const reopenedAllow = nodes.filter(n => n.tag === 'button').at(-1);
  await flush();
  assert.match(reopenedStatus.textContent, /local delivery is off/i);
  assert.match(reopenedStatus.textContent, /allow local delivery/i);
  assert.equal(requests, 2);
  reopenedAllow.focus();
  doc.focused = false;
  reopenedAllow.activate();
  await flush();
  assert.equal(reopened.allowed(), true);
  assert.equal(doc.activeElement, reopenedAllow, 'a stale active element does not establish popup focus');

  effective = {permissions:[],data_collection:[]};
  permissions.onRemoved.emit();
  await flush();
  doc.focused = true;
  reopenedAllow.focus();
  controls.get('send').setAttribute('aria-disabled', 'true');
  reopenedAllow.activate();
  await flush();
  assert.equal(doc.activeElement, controls.get('read'), 'a visible but ineligible Send is not a grant fallback');
  assert.equal(requests, 4);

  effective = {permissions:[],data_collection:[]};
  permissions.onRemoved.emit();
  await flush();
  permissions.request = async () => { requests++; effective = null; return true; };
  reopenedAllow.focus();
  reopenedAllow.activate();
  await flush();
  assert.equal(reopened.allowed(), false);
  assert.equal(doc.activeElement, controls.get('read'));
  assert.match(reopenedStatus.textContent, /Firefox delivery permission is unavailable/);
  assert.equal(requests, 5);

  effective = {permissions:[],data_collection:[]};
  permissions.onRemoved.emit();
  await flush();
  permissions.request = async () => { requests++; };
  reopenedAllow.focus();
  reopenedAllow.activate();
  await flush();
  assert.equal(reopened.allowed(), false);
  assert.equal(doc.activeElement, controls.get('read'));
  assert.match(reopenedStatus.textContent, /Firefox delivery permission is unavailable/);
  assert.equal(requests, 6);
  reopened.dispose();
});
