import assert from 'node:assert/strict';
import { test } from 'node:test';
import { registerApprovedReader } from '../src/approved-reader-worker.mjs';

function fixture() {
  let dispatch, connect;
  let windowReads = 0;
  const unusedEvent = { addListener() {} };
  const extensionId = 'ecmebohahpppjkdmbelpjhgjajogncjk';
  const extensionRoot = `chrome-extension://${extensionId}/`;
  const origin = { id: extensionId, url: extensionRoot + 'approved-reader.html' };
  registerApprovedReader({
    runtime: {
      id: extensionId,
      getURL: path => extensionRoot + path,
      onMessage: { addListener: listener => { dispatch = listener; } },
      onConnect: { addListener: listener => { connect = listener; } },
      connectNative: () => assert.fail('A browser without an eligible window cannot attach.'),
    },
    tabs: { onUpdated: unusedEvent, onRemoved: unusedEvent, onActivated: unusedEvent },
    windows: {
      onFocusChanged: unusedEvent,
      getLastFocused: async () => { windowReads++; return null; },
    },
  });
  return { dispatch, connect, origin, windowReads: () => windowReads };
}

test('only the packaged toolbar page can request the approved-read lifecycle', async () => {
  const { dispatch, origin, windowReads } = fixture();
  for (const sender of [
    { ...origin, url: 'https://workshop.example/' },
    { ...origin, tab: { id: 8 } },
    { ...origin, id: 'foreign-extension' },
  ]) {
    assert.equal(dispatch({ type: 'start_approved_read' }, sender, assert.fail), false);
    assert.equal(dispatch({ type: 'approved_read_recovery' }, sender, assert.fail), false);
  }
  for (const message of [
    { type: 'approved_read_recovery', readId: 'draft' },
    { type: 'attach' },
    { type: 'portal_attach' },
    { type: 'portal_submit' },
    { type: 'load_credentials' },
    { type: 'transfer_attachment' },
    { type: 'approve_read_origin', readId: 'draft', granted: 'true' },
    { type: 'start_approved_read', url: 'https://workshop.example/override' },
  ]) {
    assert.equal(dispatch(message, origin, assert.fail), false);
  }
  const recovery = [];
  assert.equal(dispatch({ type: 'approved_read_recovery' }, origin, value => recovery.push(value)), false);
  assert.deepEqual(recovery, [{ state: 'none' }]);
  assert.equal(windowReads(), 0);

  const started = await new Promise(resolve => {
    assert.equal(dispatch({ type: 'start_approved_read' }, origin, resolve), true);
  });
  assert.deepEqual(started, { state: 'unavailable' });
  assert.equal(windowReads(), 1);
  const unboundApproval = await new Promise(resolve => {
    assert.equal(dispatch({ type: 'approve_read_origin', readId: 'draft', granted: true }, origin, resolve), true);
  });
  assert.deepEqual(unboundApproval, { state: 'unavailable' });
  const reply = [];
  assert.equal(dispatch({ type: 'end' }, origin, value => reply.push(value)), false);
  assert.deepEqual(reply, [{ state: 'ended' }]);
});

test('decision ports refuse untrusted senders and have no work without a current offer', () => {
  const { connect, origin, windowReads } = fixture();
  for (const sender of [origin, { ...origin, id: 'foreign-extension' },
    { ...origin, url: origin.url.replace('approved-reader', 'browser-session') },
    { ...origin, tab: { id: 8 } }]) {
    let closed = 0;
    connect({ name: 'approved_read_decision', sender, disconnect: () => { closed++; },
      onMessage: { addListener: assert.fail } });
    assert.equal(closed, 1);
  }
  assert.equal(windowReads(), 0);
});
