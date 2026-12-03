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
    const element = {
      tag, addEventListener: (key, fn) => listeners.set(key, fn), append() {}, before() {}, setAttribute() {},
      activate() { listeners.get('click')?.({isTrusted: true}); }, focus() { doc.activeElement = element; },
      closest: () => null,
    };
    nodes.push(element);
    return element;
  };
  const controls = new Map(['read','send','delivery'].map(id => [id, node(id)]));
  const doc = {getElementById: id => controls.get(id), createElement: node, activeElement: null};
  let effective = {}, accept = false, requests = 0;
  const permissions = {
    getAll: async () => effective, onAdded: event(), onRemoved: event(),
    async request() { requests++; if (accept) effective = grant(); return accept; },
  };
  const consent = mountFirefoxConsent(doc, {permissions}, () => {});
  const setup = nodes.find(n => n.tag === 'button'), status = nodes.at(-1);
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
  assert.match(status.textContent, /preview stays available/i);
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
  consent.dispose();
});
