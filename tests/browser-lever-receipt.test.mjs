import assert from 'node:assert/strict';
import { test } from 'node:test';
import { observeLeverReceipt } from '../src/browser-lever-receipt.mjs';

const origin = 'https://jobs.lever.co';
const destination = origin + '/synthetic/11111111-1111-4111-8111-111111111111/apply';
const providerReference = '22222222-2222-4222-8222-222222222222';
const redirectUrl = 'https://careers.example/thank-you?LeverAppId=' + providerReference;
function mockEvent() {
  const handlers = new Set();
  return {
    addListener(listener, filter) { if (filter) assert.deepEqual(filter, { tabId: 7, types: ['main_frame'], urls: [destination + '*'] }); handlers.add(listener); },
    removeListener(listener) { handlers.delete(listener); },
    emit(details) { for (const listener of handlers) listener(details); },
    count() { return handlers.size; },
  };
}

function fixture() {
  const request = { onBeforeRequest: mockEvent(), onBeforeSendHeaders: mockEvent(), onBeforeRedirect: mockEvent() };
  const permissions = { onRemoved: mockEvent() };
  const watcher = observeLeverReceipt({ webRequest: request, permissions }, {
    tabId: 7, documentId: 'approved-document', origin, destination, pageUrl: destination + '?source=public#form',
    deadline: Date.now() + 2000,
  }, () => true);
  const event = () => ({ tabId: 7, type: 'main_frame', frameId: 0, documentId: undefined,
    initiator: origin, url: destination, method: 'POST', requestId: 'original-request', timeStamp: Date.now() });
  const reply = (extra = {}) => request.onBeforeRedirect.emit({ ...event(), statusCode: 303,
    statusLine: 'HTTP/2 303 See Other', ip: '192.0.2.1', fromCache: false, redirectUrl, ...extra });
  return { watcher, request, permissions, event, reply,
    start() { watcher.activate(Date.now()); request.onBeforeRequest.emit(event()); },
    sent() { request.onBeforeSendHeaders.emit(event()); },
    listeners() { return Object.values(request).reduce((sum, e) => sum + e.count(), 0) + permissions.onRemoved.count(); },
  };
}

test('the bound original POST and server redirect keep only the actual provider identifier', async () => {
  const f = fixture();
  f.start();
  f.sent();
  f.reply();
  assert.equal(f.watcher.changedTab({ url: redirectUrl }), true);
  assert.deepEqual(await f.watcher.settled, { outcome: 'confirmed', evidenceKind: 'lever_application_redirect', providerReference });
  assert.equal(f.listeners(), 0);
});

test('wrong document, duplicate, extension redirect, cache and an unbound success URL cannot confirm', async t => {
  const cases = {
    'no trusted form-navigation marker': f => { f.request.onBeforeRequest.emit(f.event()); f.sent(); f.reply(); },
    'duplicate navigation marker': f => { f.start(); f.watcher.activate(Date.now()); f.sent(); f.reply(); },
    'no actual before-send': f => { f.start(); f.reply(); },
    'different document': f => { f.start(); f.sent(); f.reply({ documentId: 'other' }); },
    'different request': f => { f.start(); f.sent(); f.reply({ requestId: 'another' }); },
    'different original URL': f => { f.start(); f.sent(); f.reply({ url: destination + '?unreviewed=true' }); },
    'different tab': f => { f.start(); f.sent(); f.reply({ tabId: 8 }); },
    'direct URL GET': f => { f.start(); f.sent(); f.reply({ method: 'GET' }); },
    'cached': f => { f.start(); f.sent(); f.reply({ fromCache: true }); },
    'no server address': f => { f.start(); f.sent(); f.reply({ ip: undefined }); },
    'browser redirect': f => { f.start(); f.sent(); f.reply({ statusCode: 307, statusLine: 'HTTP/1.1 307 Internal Redirect' }); },
    'duplicate redirect': f => { f.start(); f.sent(); f.reply(); f.reply(); },
    'duplicate POST': f => { f.start(); f.request.onBeforeRequest.emit({ ...f.event(), requestId: 'second-post' }); f.sent(); f.reply(); },
    'duplicate ID in redirect': f => { f.start(); f.sent(); f.reply({ redirectUrl: redirectUrl + '&LeverAppId=' + providerReference }); },
    'no provider ID': f => { f.start(); f.sent(); f.reply({ redirectUrl: 'https://careers.example/thank-you' }); },
    'permission removed': f => { f.start(); f.sent(); f.reply(); f.permissions.onRemoved.emit({ permissions: ['webRequest'] }); },
  };
  for (const [label, exercise] of Object.entries(cases)) await t.test(label, async () => {
    const f = fixture();
    exercise(f);
    // Absence can leave the observer waiting for the real operation. Simulate terminal cleanup.
    if (f.listeners() > 0) await new Promise(resolve => setTimeout(resolve, 120));
    f.watcher.close();
    assert.equal(await f.watcher.settled, null);
    assert.equal(f.listeners(), 0);
  });
});
