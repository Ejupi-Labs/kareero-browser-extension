import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { after, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const temp = mkdtempSync(path.join(tmpdir(), 'safari-listing-preview-'));
after(() => rmSync(temp, { recursive: true, force: true }));
const staged = path.join(temp, 'staged');
const python = process.platform === 'win32' ? 'python' : 'python3';
const pack = (...args) => execFileSync(python, ['-B', path.join(root, 'tools/package_safari.py'), ...args],
  { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
const receipt = JSON.parse(pack('stage', staged));
const expected = ['LICENSE', 'SOURCE.json', 'icons/NOTICE.md', 'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png',
  'listing.mjs', 'manifest.json', 'popup.css', 'popup.html', 'popup.mjs'].sort();
const manifest = JSON.parse(readFileSync(path.join(staged, 'manifest.json'), 'utf8'));
const html = readFileSync(path.join(staged, 'popup.html'), 'utf8');
const { mountPopup } = await import(pathToFileURL(path.join(staged, 'popup.mjs')));
const { FIXTURE_URL } = await import(pathToFileURL(path.join(staged, 'listing.mjs')));

test('stages only the reviewed Safari files with fixed minimal permissions', () => {
  assert.deepEqual(Object.keys(receipt.resources).sort(), expected);
  assert.deepEqual(manifest.permissions, ['activeTab', 'scripting']);
  for (const key of ['background', 'host_permissions', 'content_scripts', 'optional_permissions']) {
    assert.equal(manifest[key], undefined);
  }
  for (const name of expected) {
    const bytes = readFileSync(path.join(staged, name));
    assert.equal(createHash('sha256').update(bytes).digest('hex'), receipt.resources[name]);
  }
  assert.equal(receipt.channel, 'web resources only');
  assert.match(html, /⌘L and ⌘C/);
  assert.doesNotMatch(html, /id="(?:send|retry|check|delivery)"/);
});

test('refuses to replace a prior stage or any pre-existing content', () => {
  writeFileSync(path.join(staged, 'user-note.txt'), 'preserve');
  assert.throws(() => pack('stage', staged), /Choose a new output directory/);
  assert.equal(readFileSync(path.join(staged, 'user-note.txt'), 'utf8'), 'preserve');
});

const leverId = '7b0c2f1e-4a5d-4c3b-9e2a-1f6d8c7b5a40';
const leverUrl = 'https://jobs.lever.co/example/' + leverId;
function observed(url, observedAt) {
  return url === leverUrl
    ? {schemaVersion: 2, title: 'Synthetic Lever job', employer: null, excerpt: null, observedAt,
      source: {kind: 'lever-posting', origin: 'https://jobs.lever.co', listingId: leverId, originalUrl: url}}
    : {schemaVersion: 1, title: 'Synthetic Safari listing', employer: null, excerpt: 'A controlled example.',
      observedAt, source: {kind: 'odoo-recruitment', origin: 'http://127.0.0.1:18669', listingId: '1', originalUrl: url}};
}

function popup({ access = true, replaced = false, missingDocument = false, url = FIXTURE_URL } = {}) {
  const elements = new Map([...html.matchAll(/id="([\w-]+)"/g)].map(([, id]) =>
    [id, { textContent: '', hidden: false, attributes: new Map(), handlers: new Map(),
      setAttribute(k,v) { this.attributes.set(k,v); }, addEventListener(k,v) { this.handlers.set(k,v); } }]));
  const calls = [];
  let witnesses = 0;
  let native = 0;
  const tab = { active: true, id: 3, windowId: 7, url };
  const doc = { getElementById: key => elements.get(key) ?? null, defaultView: { addEventListener() {} } };
  const api = {
    runtime: { getManifest: () => manifest, sendMessage() { native++; } },
    tabs: { query: async () => { calls.push('tab'); return [tab]; } },
    scripting: { executeScript: async request => {
      if (!access) throw new Error('test permission refused');
      const id = '09426d0f-5fd1-4842-af61-08af32984485';
      const target = request.target;
      assert.equal(target.tabId, tab.id);
      if (target.frameIds) {
        assert.deepEqual(target.frameIds, [0]);
        calls.push('witness');
        return [{ frameId: 0, documentId: missingDocument ? undefined :
          (replaced && ++witnesses === 2 ? 'bec54d19-0076-4d34-a6d2-8d17329bd578' : id), result: true }];
      }
      assert.deepEqual(target.documentIds, [id]);
      calls.push('extract');
      return [{ frameId: 0, documentId: id, result: {kind: 'preview', observation: observed(url, request.args[1])} }];
    } }
  };
  const controller = mountPopup(doc, api);
  return { elements, calls, native: () => native, controller,
    click: trusted => elements.get('read').handlers.get('click')({isTrusted: trusted}) };
}

test('the staged popup reads only on explicit trusted activation and shows original-source evidence', async () => {
  const p = popup();
  assert.equal(p.elements.get('preview').hidden, true);
  assert.deepEqual(p.calls, []);
  await p.click(false);
  assert.deepEqual(p.calls, []);
  await p.click(true);
  assert.deepEqual(p.calls, ['tab', 'witness', 'extract', 'tab', 'witness', 'tab']);
  assert.equal(p.elements.get('preview').hidden, false);
  assert.equal(p.elements.get('url').textContent, FIXTURE_URL);
  assert.equal(p.elements.get('excerpt').textContent, 'A controlled example.');
  assert.match(p.elements.get('time').textContent, /UTC/);
  assert.match(p.elements.get('employer').textContent, /not identified/);
  assert.equal(p.native(), 0);
  p.controller.dispose();
  assert.equal(popup().elements.get('preview').hidden, true);
});

for (const [name, options, expectedState] of [
  ['permission refusal', {access:false}, /couldn’t read this tab/],
  ['missing top document identity', {missingDocument:true}, /couldn’t read this tab/],
  ['replacement at the same address', {replaced:true}, /page changed/],
  ['other page', {url:'https://example.invalid/'}, /supported Odoo/],
]) {
  test('staged popup withholds preview after ' + name, async () => {
    const p = popup(options);
    await p.click(true);
    assert.equal(p.elements.get('preview').hidden, true);
    assert.equal(p.elements.get('url').textContent, '');
    assert.match(p.elements.get('status').textContent, expectedState);
    if (!options.replaced) assert.equal(p.calls.includes('extract'), false);
    assert.equal(p.native(), 0);
    p.controller.dispose();
  });
}

test('the staged page names both sources and shows the excerpt limit only for an excerpt', async () => {
  assert.match(html, /id="read-scope"[^>]*>[^<]*public Lever job[^<]*Odoo example[^<]*browser/);
  for (const [url, limitHidden] of [[leverUrl, true], [FIXTURE_URL, false]]) {
    const p = popup({ url });
    await p.click(true);
    assert.equal(p.elements.get('preview').hidden, false);
    assert.equal(p.elements.get('excerpt-limit').hidden, limitHidden);
    assert.equal(p.elements.get('url').textContent, url);
    assert.equal(p.native(), 0);
    p.controller.dispose();
  }
});

test('the preview-only toolbar shows the same identity before manual copy guidance', async () => {
  assert.match(html, /class="surface listing-preview"/);
  assert.match(html, /id="read-scope"[^>]*>[^<]*Odoo[^<]*browser/i);
  assert.doesNotMatch(html, /id="(?:destination|desktop-step|allow-local-delivery|previous-send)"/);
  const p = popup();
  assert.equal(p.elements.get('identity').hidden, true);
  await p.click(true);
  assert.equal(p.elements.get('identity').hidden, false);
  assert.equal(p.elements.get('role').textContent, 'Synthetic Safari listing');
  assert.match(p.elements.get('company').textContent, /not identified/);
  assert.match(p.elements.get('origin').textContent, /Odoo/);
  assert.match(p.elements.get('read-time').textContent, /UTC/);
  assert.equal(p.native(), 0);
  assert.ok(html.indexOf('id="identity"') < html.indexOf('⌘L and ⌘C'));
  p.controller.dispose();
});
