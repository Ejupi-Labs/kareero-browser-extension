import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cpSync, mkdtempSync, mkdirSync, readFileSync, rmSync, realpathSync, writeFileSync } from 'node:fs';
import { createHash, generateKeyPairSync } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join, resolve, sep } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { inflateRawSync } from 'node:zlib';

const source = new URL('../src/', import.meta.url), builder = new URL('../tools/package.ps1', import.meta.url);
const root = new URL('../', import.meta.url);
const runtime = ['popup.html', 'popup.css', 'popup.mjs', 'listing.mjs', 'listing-delivery-client.mjs', 'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png', 'icons/NOTICE.md'];
const chromiumDelivery = ['listing-delivery-protocol.mjs', 'listing-delivery-background.mjs'];
function unzip(bytes) {
  const end = bytes.lastIndexOf(Buffer.from('504b0506', 'hex')); assert.ok(end >= 0);
  let at = bytes.readUInt32LE(end + 16); const count = bytes.readUInt16LE(end + 10), result = new Map();
  for (let i = 0; i < count; i++) {
    assert.equal(bytes.readUInt32LE(at), 0x02014b50);
    assert.equal(bytes.readUInt16LE(at + 12), 0); assert.equal(bytes.readUInt16LE(at + 14), 0x2821);
    const method = bytes.readUInt16LE(at + 10), size = bytes.readUInt32LE(at + 20), nameLength = bytes.readUInt16LE(at + 28), extra = bytes.readUInt16LE(at + 30), comment = bytes.readUInt16LE(at + 32), local = bytes.readUInt32LE(at + 42), name = bytes.toString('utf8', at + 46, at + 46 + nameLength);
    assert.equal(bytes.readUInt32LE(local), 0x04034b50); const start = local + 30 + bytes.readUInt16LE(local + 26) + bytes.readUInt16LE(local + 28), packed = bytes.subarray(start, start + size);
    assert.ok(!result.has(name)); result.set(name, method === 8 ? inflateRawSync(packed) : method === 0 ? packed : assert.fail('unsupported ZIP method'));
    at += 46 + nameLength + extra + comment;
  }
  return result;
}

const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const lf = bytes => Buffer.from(bytes.toString('latin1').replaceAll('\r\n', '\n'), 'latin1');
const licenseHash = '0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0';

function checkSourceRecord(entries, target, checkout = root) {
  const serialized = entries.get('SOURCE.json');
  assert.equal(serialized[0], '{'.charCodeAt(0));
  assert.equal(serialized.at(-1), 10);
  assert.equal(serialized.includes(13), false);
  const record = JSON.parse(serialized);
  assert.equal(record.formatVersion, 1);
  assert.equal(record.repository, 'https://github.com/Ejupi-Labs/kareero-browser-extension');
  assert.equal(record.target, target);
  assert.deepEqual(record.license, { spdx: 'AGPL-3.0-only', scope: 'Kareero project code', path: 'LICENSE' });
  assert.equal(record.artworkNotice, 'icons/NOTICE.md');
  assert.ok(entries.has(record.artworkNotice));
  assert.deepEqual(record.builders, [{
    path: 'tools/package.ps1', type: 'lf', sha256: sha256(lf(readFileSync(new URL('tools/package.ps1', checkout)))),
  }]);
  assert.deepEqual([...entries.keys()].filter(name => name !== 'SOURCE.json').sort(), Object.keys(record.members).sort());
  assert.equal(entries.get('LICENSE').length, 34523);
  assert.equal(sha256(entries.get('LICENSE')), licenseHash);
  for (const [name, member] of Object.entries(record.members)) {
    assert.equal(member.sha256, sha256(entries.get(name)), name);
    if (member.transform === 'copy' || member.transform === 'normalize-lf') {
      const expectedPath = name === 'LICENSE' ? name : name === 'manifest.json' ? `src/manifest.${target}.json` : `src/${name}`;
      const kind = name === 'LICENSE' ? 'lf' : 'raw';
      assert.equal(member.transform, kind === 'lf' ? 'normalize-lf' : 'copy');
      const sourceBytes = readFileSync(new URL(expectedPath, checkout));
      assert.deepEqual(entries.get(name), kind === 'lf' ? lf(sourceBytes) : sourceBytes, name);
      assert.deepEqual(member.inputs, [{ path: expectedPath, type: kind, sha256: member.sha256 }]);
    } else {
      assert.equal(target, 'browser-session');
      assert.equal(member.transform, name === 'manifest.json' ? 'browser-session-manifest' : 'assemble-portal');
    }
  }
  return record;
}

function checkSessionSource(entries, keySource, checkout = root) {
  const { members } = checkSourceRecord(entries, 'browser-session', checkout);
  const input = path => {
    const bytes = lf(readFileSync(new URL(path, checkout)));
    return { path, type: 'lf', sha256: sha256(bytes) };
  };
  const manifest = JSON.parse(entries.get('manifest.json'));
  const der = Buffer.from(manifest.key, 'base64');
  assert.equal(members['manifest.json'].identity, chromeExtensionId(der));
  assert.deepEqual(members['manifest.json'].inputs, [
    input('src/manifest.browser-session.json'), { path: keySource, type: 'public-key', sha256: sha256(der) },
  ]);
  assert.deepEqual(manifest, {
    ...JSON.parse(readFileSync(new URL('src/manifest.browser-session.json', checkout))),
    key: der.toString('base64'),
  });
  const portal = [
    'src/browser-hosted-application.mjs', 'src/browser-portal-page.mjs', 'src/browser-portal-isolated.js',
  ];
  assert.deepEqual(members['browser-portal-isolated.js'].inputs, portal.map(input));
  const [route, page, isolated] = portal.map(path => lf(readFileSync(new URL(path, checkout))).toString());
  const declaration = "import { hostedApplicationRoute } from './browser-hosted-application.mjs';";
  assert.ok(page.startsWith(declaration));
  const parts = [route.replace('export function hostedApplicationRoute', 'function hostedApplicationRoute'),
    page.slice(declaration.length).replace('export function createPortalFormEvaluator', 'function createPortalFormEvaluator'),
    isolated];
  assert.equal(entries.get('browser-portal-isolated.js').toString(),
    "(() => {\n'use strict';\n" + parts.join('\n') + "\n})();\n");
}

test('popup keeps its preferred width and caps it to its containing block', () => {
  const css = readFileSync(new URL('popup.css', source), 'utf8');
  const body = /^body\s*\{([^}]+)\}/m.exec(css);
  assert.ok(body);
  assert.match(body[1], /(?:^|;)\s*width:\s*352px\s*(?:;|$)/);
  assert.match(body[1], /(?:^|;)\s*max-width:\s*100%\s*(?:;|$)/);
});

test('listing preview restores root-relative base typography without changing shared surfaces', () => {
  const css = readFileSync(new URL('popup.css', source), 'utf8');
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]+)\}/g)];
  const block = selector => rules.find(([, selectors]) => selectors.trim() === selector)?.[2];
  assert.match(block(':root'), /(?:^|;)\s*font:\s*15px\/1\.5\s+system-ui,\s*sans-serif\s*(?:;|$)/);
  assert.match(block('.listing-preview') ?? '', /(?:^|;)\s*font-size:\s*1rem\s*(?:;|$)/);
  assert.match(block('button'), /(?:^|;)\s*font:\s*inherit\s*(?:;|$)/);
  assert.doesNotMatch(block('body'), /font(?:-size)?:/);
  assert.match(block('.listing-preview #destination span'), /font-size:\s*\.94rem/);
  const session = readFileSync(new URL('browser-session.html', source), 'utf8');
  assert.doesNotMatch(session, /listing-preview/);
});

test('listing help leaves the first line clear of the keyboard outline in both disclosure states', () => {
  const css = readFileSync(new URL('popup.css', source), 'utf8');
  const help = /\.listing-preview :is\(summary, \.delivery-status\):focus-visible\s*\{([^}]+)\}/.exec(css);
  assert.ok(help, 'the summary has a keyboard indicator');
  const pixels = (block, name) => {
    const value = new RegExp('\\b' + name + ':\\s*(\\d+)px\\b').exec(block);
    assert.ok(value, name);
    return Number(value[1]);
  };
  const extent = pixels(help[1], 'outline') + pixels(help[1], 'outline-offset');
  for (const selector of ['.listing-preview details > summary + p',
    '.listing-preview details:not([open]) + #local-delivery-disclosure']) {
    const rule = [...css.matchAll(/([^{}]+)\{([^{}]+)\}/g)]
      .find(([, selectors]) => selectors.split(',').some(entry => entry.trim() === selector));
    assert.ok(rule, selector);
    assert.ok(pixels(rule[2], 'padding-top') >= extent + 2, 'leave two clear pixels beyond the stroke');
  }
});

test('allowlisted test packages carry exact runtime bytes and minimum manifests', () => {
  const temporary = mkdtempSync(join(tmpdir(), 'listing-preview-package-test-'));
  const checked = realpathSync(temporary), parent = realpathSync(tmpdir());
  assert.ok(resolve(checked).startsWith(resolve(parent) + sep));
  try {
    const run = spawnSync('pwsh', ['-NoProfile', '-File', builder.pathname.startsWith('/') && process.platform === 'win32' ? decodeURIComponent(builder.pathname.slice(1)) : decodeURIComponent(builder.pathname), '-OutputDirectory', checked], {encoding: 'utf8', timeout: 30000});
    assert.equal(run.status, 0, `${run.stdout}\n${run.stderr}`);
    for (const [engine, file] of [['chromium', 'kareero-chromium.zip'], ['firefox', 'kareero-firefox.xpi']]) {
      const expected = engine === 'chromium' ? [...runtime, ...chromiumDelivery] : runtime;
      const entries = unzip(readFileSync(join(checked, file))); assert.deepEqual([...entries.keys()].sort(), ['LICENSE', 'SOURCE.json', 'manifest.json', ...expected].sort());
      assert.deepEqual(entries.get('manifest.json'), readFileSync(new URL(`manifest.${engine}.json`, source)));
      for (const path of expected) assert.deepEqual(entries.get(path), readFileSync(new URL(path, source)), path);
      checkSourceRecord(entries, engine);
      const manifest = JSON.parse(entries.get('manifest.json').toString('utf8'));
      assert.equal(manifest.manifest_version, 3); assert.equal(manifest.action.default_popup, 'popup.html');
      for (const key of ['host_permissions', 'optional_host_permissions', 'content_scripts', 'externally_connectable']) assert.equal(key in manifest, false);
      if (engine === 'chromium') {
        assert.deepEqual(manifest.permissions, ['activeTab', 'scripting', 'storage', 'nativeMessaging']);
        assert.deepEqual(manifest.background, { service_worker: 'listing-delivery-background.mjs', type: 'module' });
      } else {
        assert.deepEqual(manifest.permissions, ['activeTab', 'scripting']);
        assert.equal('background' in manifest, false);
      }
      if (engine === 'firefox') { assert.equal(manifest.browser_specific_settings.gecko.strict_min_version, '153.0'); assert.equal(manifest.browser_specific_settings.gecko.id, 'listing-preview@kareero.org'); }
      for (const size of [16, 32, 48]) { const icon = entries.get(`icons/kareero-${size}.png`); assert.equal(icon.subarray(0, 8).toString('hex'), '89504e470d0a1a0a'); assert.equal(icon.readUInt32BE(16), size); assert.equal(icon.readUInt32BE(20), size); assert.equal(icon[24], 8); assert.equal(icon[25], 6); }
    }
    const second = join(checked, 'second'); mkdirSync(second);
    const rebuilt = spawnSync('pwsh', ['-NoProfile', '-File', decodeURIComponent(builder.pathname.replace(/^\/(?=[A-Za-z]:)/, '')), '-OutputDirectory', second], {encoding: 'utf8', timeout: 30000});
    assert.equal(rebuilt.status, 0, `${rebuilt.stdout}\n${rebuilt.stderr}`);
    for (const file of ['kareero-chromium.zip', 'kareero-firefox.xpi']) assert.deepEqual(readFileSync(join(checked, file)), readFileSync(join(second, file)), file);
    const retry = spawnSync('pwsh', ['-NoProfile', '-File', decodeURIComponent(builder.pathname.replace(/^\/(?=[A-Za-z]:)/, '')), '-OutputDirectory', checked], {encoding: 'utf8', timeout: 30000});
    assert.notEqual(retry.status, 0);
  } finally { rmSync(checked, {recursive: true, force: true}); }
});

test('paired Firefox package is selected separately and requires explicit transfer grants', () => {
  const checked = realpathSync(mkdtempSync(join(tmpdir(), 'firefox-listing-package-')));
  assert.ok(resolve(checked).startsWith(resolve(realpathSync(tmpdir())) + sep));
  const build = (...args) => spawnSync('pwsh', ['-NoProfile', '-File', fileURLToPath(builder),
    '-OutputDirectory', checked, ...args], {encoding: 'utf8', timeout: 30000});
  try {
    const defaults = build();
    assert.equal(defaults.status, 0, defaults.stderr);
    const previewPath = join(checked, 'kareero-firefox.xpi');
    const chromePath = join(checked, 'kareero-chromium.zip');
    const pairedPath = join(checked, 'kareero-firefox-paired.xpi');
    const preview = readFileSync(previewPath), chromium = readFileSync(chromePath);
    assert.throws(() => readFileSync(pairedPath), {code: 'ENOENT'});
    const paired = build('-FirefoxDelivery');
    assert.equal(paired.status, 0, paired.stderr);
    assert.deepEqual(readFileSync(previewPath), preview);
    assert.deepEqual(readFileSync(chromePath), chromium);
    const entries = unzip(readFileSync(pairedPath));
    const extra = ['firefox-listing-background.mjs', 'firefox-transfer-permission.mjs'];
    assert.deepEqual([...entries.keys()].sort(),
      ['LICENSE', 'SOURCE.json', 'manifest.json', ...runtime, ...chromiumDelivery, ...extra].sort());
    checkSourceRecord(entries, 'firefox-paired');
    const manifest = JSON.parse(entries.get('manifest.json').toString('utf8'));
    assert.equal(manifest.browser_specific_settings.gecko.id, 'listing-inbox@kareero.org');
    assert.deepEqual([...manifest.permissions].sort(), ['activeTab','scripting','storage']);
    assert.deepEqual(manifest.optional_permissions, ['nativeMessaging']);
    const data = manifest.browser_specific_settings.gecko.data_collection_permissions;
    assert.deepEqual(data.required, ['none']);
    assert.deepEqual([...data.optional].sort(), ['browsingActivity','websiteContent']);
    assert.ok(manifest.background.scripts.every(script => entries.has(script)));
    assert.equal(manifest.background.scripts.length, 1);
    assert.equal(manifest.background.type, 'module');
    assert.equal(manifest.background.service_worker, undefined);
    for (const key of ['host_permissions','optional_host_permissions','content_scripts','externally_connectable'])
      assert.equal(Object.hasOwn(manifest, key), false);
    assert.notEqual(build('-FirefoxDelivery').status, 0);
  } finally { rmSync(checked, {recursive: true, force: true}); }
});

test('browser session package is opt-in and requests no persistent host or profile access', () => {
  const checked = realpathSync(mkdtempSync(join(tmpdir(), 'kareero-browser-session-package-')));
  assert.ok(resolve(checked).startsWith(resolve(realpathSync(tmpdir())) + sep));
  try {
    const build = spawnSync('pwsh', ['-NoProfile', '-File', fileURLToPath(builder),
      '-OutputDirectory', checked, '-BrowserSession'], { encoding: 'utf8', timeout: 30000 });
    assert.equal(build.status, 0, build.stderr);
    const entries = unzip(readFileSync(join(checked, 'kareero-browser-session.zip')));
    assert.throws(() => readFileSync(join(checked, 'kareero-chromium.zip')), { code: 'ENOENT' });
    const manifest = JSON.parse(entries.get('manifest.json').toString('utf8'));
    assert.equal(manifest.name, 'Kareero Companion');
    assert.equal(manifest.action.default_popup, 'browser-session.html');
    const popup = entries.get(manifest.action.default_popup).toString('utf8');
    assert.match(popup, /<link rel="stylesheet" href="popup\.css">/);
    assert.match(popup, /<main class="surface site-session full-companion">/);
    assert.match(popup, /<section aria-labelledby="attach-title">\s*<h2 id="attach-title">Use the current tab<\/h2>/);
    checkSessionSource(entries, 'tools/companion-development-public-key.txt');
    const developmentKey = readFileSync(new URL('../tools/companion-development-public-key.txt', import.meta.url), 'utf8').trim();
    assert.equal(manifest.key, developmentKey);
    assert.equal(chromeExtensionId(Buffer.from(developmentKey, 'base64')), 'ecmebohahpppjkdmbelpjhgjajogncjk');
    assert.deepEqual(manifest.permissions, ['activeTab', 'scripting', 'nativeMessaging']);
    assert.deepEqual(manifest.optional_permissions, ['webRequest']);
    assert.deepEqual(manifest.optional_host_permissions, ['https://*/*']);
    for (const key of ['host_permissions', 'content_scripts', 'externally_connectable']) {
      assert.equal(Object.hasOwn(manifest, key), false);
    }
    const leaves = ['browser-session.html', 'browser-session-popup.mjs', 'browser-session.mjs', 'browser-session-attachment.mjs',
      'browser-session-page.mjs', 'browser-session-wire.mjs', 'browser-session-portal.mjs',
      'browser-configured-reader.mjs', 'browser-reader-page.mjs', 'browser-automatic-reader.mjs', 'browser-application-form.mjs', 'browser-hosted-application.mjs', 'browser-lever-receipt.mjs', 'popup.css',
      'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png', 'icons/NOTICE.md'];
    assert.deepEqual([...entries.keys()].sort(), ['LICENSE', 'SOURCE.json', 'manifest.json', 'browser-portal-isolated.js', ...leaves].sort());
    for (const leaf of leaves) assert.deepEqual(entries.get(leaf), readFileSync(new URL(leaf, source)));
    const isolated = entries.get('browser-portal-isolated.js').toString('utf8');
    assert.match(isolated, /function createPortalFormEvaluator\(\)/u);
    assert.doesNotMatch(isolated, /credential_fill|registration_activate|receipt-attempt/u);
    assert.match(isolated, /__kareeroPortalDocument/u);
    assert.doesNotMatch(isolated, /export\s+function|import\s/u);
  } finally { rmSync(checked, { recursive: true, force: true }); }
});

function chromeExtensionId(publicDer) {
  return createHash('sha256').update(publicDer).digest('hex').slice(0, 32)
    .replace(/[0-9a-f]/g, digit => String.fromCharCode(97 + Number.parseInt(digit, 16)));
}

test('stable browser session identity changes only the manifest and its source record', () => {
  const checked = realpathSync(mkdtempSync(join(tmpdir(), 'kareero-browser-session-identity-')));
  assert.ok(resolve(checked).startsWith(resolve(realpathSync(tmpdir())) + sep));
  const keyFile = join(checked, 'public-key.txt');
  const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
  const publicDer = publicKey.export({ type: 'spki', format: 'der' });
  const publicBase64 = publicDer.toString('base64');
  const extensionId = chromeExtensionId(publicDer);
  const flagsFor = path => ['-BrowserSessionPublicKeyFile', path, '-ExpectedBrowserSessionId', extensionId];
  const args = flagsFor(keyFile);
  const build = (leaf, ...flags) => spawnSync('pwsh', ['-NoProfile', '-File', fileURLToPath(builder),
    '-OutputDirectory', join(checked, leaf), ...flags], { encoding: 'utf8', timeout: 30000 });
  const zip = leaf => readFileSync(join(checked, leaf, 'kareero-browser-session.zip'));
  try {
    writeFileSync(keyFile, `${publicBase64}\n`);
    const alternateKeyFile = join(checked, 'alternate-public-key.txt');
    writeFileSync(alternateKeyFile, `${publicBase64}\r\n`);
    for (const [leaf, path] of [['first', keyFile], ['second', alternateKeyFile]]) {
      const result = build(leaf, '-BrowserSession', ...flagsFor(path));
      assert.equal(result.status, 0, result.stderr);
    }
    assert.deepEqual(zip('first'), zip('second'));
    const pinned = unzip(zip('first'));
    checkSessionSource(pinned, 'browser-session-public-key');
    const defaultBuild = build('default', '-BrowserSession');
    assert.equal(defaultBuild.status, 0, defaultBuild.stderr);
    const development = unzip(zip('default'));
    const manifest = JSON.parse(pinned.get('manifest.json'));
    assert.equal(manifest.key, publicBase64);
    delete manifest.key;
    const developmentManifest = JSON.parse(development.get('manifest.json'));
    assert.notEqual(developmentManifest.key, publicBase64);
    delete developmentManifest.key;
    assert.deepEqual(manifest, developmentManifest);
    assert.deepEqual([...pinned.keys()], [...development.keys()]);
    for (const [path, bytes] of pinned) if (!['manifest.json', 'SOURCE.json'].includes(path)) assert.deepEqual(bytes, development.get(path), path);

    for (const [leaf, flags] of [
      ['wrong-id', ['-BrowserSession', ...args.slice(0, 3), 'a'.repeat(32)]],
      ['no-id', ['-BrowserSession', ...args.slice(0, 2)]],
      ['wrong-package', args],
    ]) {
      assert.notEqual(build(leaf, ...flags).status, 0);
      assert.throws(() => zip(leaf), { code: 'ENOENT' });
    }
    for (const [leaf, value] of [
      ['malformed', 'AAAA'],
      ['private', privateKey.export({ type: 'pkcs8', format: 'der' }).toString('base64')],
    ]) {
      writeFileSync(keyFile, value);
      assert.notEqual(build(leaf, '-BrowserSession', ...args).status, 0);
      assert.throws(() => zip(leaf), { code: 'ENOENT' });
    }
  } finally { rmSync(checked, { recursive: true, force: true }); }
});

test('a checkout export records changed files and normalizes only the documented session inputs', () => {
  const working = realpathSync(mkdtempSync(join(tmpdir(), 'kareero-package-export-')));
  const checkout = join(working, 'export');
  const checkoutUrl = pathToFileURL(checkout + sep);
  const exportPath = name => join(checkout, name);
  const build = leaf => spawnSync('pwsh', ['-NoProfile', '-File', exportPath('tools/package.ps1'),
    '-OutputDirectory', join(working, leaf), '-BrowserSession'], { encoding: 'utf8', timeout: 30000 });
  const readZip = leaf => unzip(readFileSync(join(working, leaf, 'kareero-browser-session.zip')));
  try {
    mkdirSync(checkout);
    for (const path of ['src', 'tools', 'LICENSE']) cpSync(new URL(path, root), exportPath(path), { recursive: true });
    const first = build('first');
    assert.equal(first.status, 0, first.stderr);
    const original = readZip('first');
    checkSessionSource(original, 'tools/companion-development-public-key.txt', checkoutUrl);

    for (const path of ['LICENSE', 'tools/package.ps1', 'src/manifest.browser-session.json',
      'src/browser-portal-page.mjs', 'src/browser-portal-isolated.js']) {
      const text = lf(readFileSync(exportPath(path))).toString();
      writeFileSync(exportPath(path), text.replaceAll('\n', '\r\n'));
    }
    const normalized = build('normalized');
    assert.equal(normalized.status, 0, normalized.stderr);
    assert.deepEqual(readZip('normalized'), original);

    const popup = exportPath('src/browser-session.html');
    writeFileSync(popup, Buffer.concat([readFileSync(popup), Buffer.from('\r\n<!-- synthetic edit -->\r\n')]));
    const edited = build('edited');
    assert.equal(edited.status, 0, edited.stderr);
    const changed = readZip('edited');
    checkSessionSource(changed, 'tools/companion-development-public-key.txt', checkoutUrl);
    assert.notDeepEqual(changed.get('browser-session.html'), original.get('browser-session.html'));
    assert.notDeepEqual(changed.get('SOURCE.json'), original.get('SOURCE.json'));
    assert.deepEqual(changed.get('manifest.json'), original.get('manifest.json'));
    assert.deepEqual(changed.get('browser-portal-isolated.js'), original.get('browser-portal-isolated.js'));

    writeFileSync(exportPath('LICENSE'), 'different text\n');
    const invalid = build('invalid');
    assert.notEqual(invalid.status, 0);
    assert.match(invalid.stderr, /pinned AGPL-3.0 text/);
    assert.throws(() => readZip('invalid'), { code: 'ENOENT' });
    rmSync(exportPath('LICENSE'));
    const missing = build('missing');
    assert.notEqual(missing.status, 0);
    assert.match(missing.stderr, /LICENSE is required/);
    assert.throws(() => readZip('missing'), { code: 'ENOENT' });
  } finally { rmSync(working, { recursive: true, force: true }); }
});

test('only the full Companion separates approved page access from the tab actions', () => {
  for (const html of ['src/popup.html', 'companion/src/approved-reader.html']) {
    assert.doesNotMatch(readFileSync(new URL(html, root), 'utf8'), /full-companion/);
  }
  const css = readFileSync(new URL('popup.css', source), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]+)\}/g)];
  const block = selector => rules.find(([, selectors]) => selectors.trim() === selector)?.[2];
  assert.match(block(':root'), /font:\s*15px\/1\.5 system-ui, sans-serif;/);
  const text = block('.full-companion :is(.prompt, h2, button)');
  assert.match(text, /font-size:\s*1rem;/);
  assert.match(text, /line-height:\s*1\.4;/);
  assert.match(block('.full-companion :is(.prompt, button)'), /margin-top:\s*\.8rem;/);
  const group = block('.full-companion section');
  assert.match(group, /border-top:\s*2px solid var\(--border\);/);
  assert.match(group, /margin-top:\s*1\.2rem;/);
  assert.match(group, /padding-top:\s*\.8rem;/);
  assert.match(block('.site-session'), /padding:\s*16px 18px 18px;/);
  const button = block('.site-session button');
  assert.match(button, /font:\s*inherit;\s*font-weight:\s*650;/);
  assert.match(button, /min-height:\s*44px;/);
  assert.match(button, /white-space:\s*normal;/);
  assert.match(button, /overflow-wrap:\s*anywhere;/);
  const sharedFocus = '.site-session button:focus-visible';
  const fullFocus = '.full-companion button:focus-visible';
  assert.match(block(sharedFocus), /outline:\s*3px solid var\(--focus\);\s*outline-offset:\s*2px;/);
  assert.ok(css.indexOf(fullFocus) > css.indexOf(sharedFocus));
  assert.match(block(fullFocus), /^\s*outline-width:\s*4px;\s*$/);
  const fullStatus = '.full-companion #status:not(:empty)';
  assert.match(block(fullStatus), /^\s*margin-top:\s*\.8rem;\s*line-height:\s*1\.6;\s*$/);
  const forced = css.match(/@media \(forced-colors: active\)\s*\{(?:[^{}]|\{[^{}]*\})*\}/g);
  assert.ok(forced?.some(rule => /\.site-session button:focus-visible\s*\{\s*outline-color:\s*Highlight;/.test(rule)));
  for (const [, selector, declarations] of rules) {
    if (selector.includes('.full-companion')) {
      assert.doesNotMatch(declarations, /(?:^|;)\s*(?:font|font-family|font-weight|white-space)\s*:/);
      assert.doesNotMatch(declarations, /(?:^|;)\s*(?:height|max-height|block-size|max-block-size|overflow(?:-[xy])?)\s*:/);
    }
  }
});

test('the listing toolbar owns its layout, separate from both Chrome Companion popups', () => {
  const html = readFileSync(new URL('popup.html', source), 'utf8');
  const css = readFileSync(new URL('popup.css', source), 'utf8');
  const session = readFileSync(new URL('browser-session.html', source), 'utf8');
  assert.match(html, /<main class="surface listing-preview">/);
  assert.match(html, /id="read-scope"[^>]*>[^<]*Odoo[^<]*browser/i);
  assert.doesNotMatch(session, /listing-preview/);
  assert.match(css, /\.listing-preview\b/);
  assert.doesNotMatch(css, /position:\s*(?:sticky|fixed)|overflow-y:\s*(?:auto|scroll)/);
  const ids = [...html.matchAll(/\bid="([\w-]+)"/g)].map(([, id]) => id);
  assert.equal(ids.length, new Set(ids).size);
  for (const id of ['identity', 'role', 'company', 'origin', 'read-time', 'destination', 'delivery', 'preview'])
    assert.ok(ids.includes(id), id);
  assert.ok(ids.indexOf('identity') < ids.indexOf('delivery'));
  assert.ok(ids.indexOf('delivery') < ids.indexOf('preview'));
});
