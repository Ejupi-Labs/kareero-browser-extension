import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { request } from 'node:https';
import { test } from 'node:test';
import { fixtureAddress, fixtureDocument, startFixtureSite } from './browser-session/fixture-site.mjs';

function testCertificate() {
  const result = spawnSync('pwsh', ['-NoProfile', '-NonInteractive', '-Command', `
    $ErrorActionPreference = 'Stop'
    $rsa = [System.Security.Cryptography.RSA]::Create(2048)
    $now = [DateTimeOffset]::UtcNow
    $request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=127.0.0.1', $rsa,
      [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $names = [System.Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
    $names.AddIpAddress([System.Net.IPAddress]::Loopback)
    $request.CertificateExtensions.Add($names.Build())
    $cert = $request.CreateSelfSigned($now.AddMinutes(-1), $now.AddMinutes(15))
    @{ key = $rsa.ExportPkcs8PrivateKeyPem(); cert = $cert.ExportCertificatePem() } | ConvertTo-Json -Compress
  `], { encoding: 'utf8', timeout: 15_000 });
  assert.equal(result.status, 0, 'Could not make a local synthetic TLS certificate');
  return JSON.parse(result.stdout);
}

function visit(url, { method = 'GET', headers = {}, body, ca } = {}) {
  return new Promise((resolve, reject) => {
    const outgoing = request(url, { method, headers, ca, agent: false, timeout: 5_000 }, incoming => {
      const body = [];
      incoming.on('data', chunk => body.push(chunk));
      incoming.on('end', () => resolve({ status: incoming.statusCode, location: incoming.headers.location,
        setCookie: incoming.headers['set-cookie'],
        body: Buffer.concat(body).toString('utf8') }));
      incoming.on('error', reject);
    });
    outgoing.on('error', reject);
    outgoing.on('timeout', () => outgoing.destroy(new Error('Fixture request timeout')));
    outgoing.end(body);
  });
}

function registration(origin, address = fixtureAddress) {
  const body = new URLSearchParams({ email: address, operation: 'register' }).toString();
  return { method: 'POST', body, headers: { Origin: origin, 'Content-Type': 'application/x-www-form-urlencoded',
    'Content-Length': Buffer.byteLength(body) } };
}

function credentialForm(origin, operation, password) {
  const body = new URLSearchParams({ email: fixtureAddress, password, operation }).toString();
  return { method: 'POST', body, headers: { Origin: origin, 'Content-Type': 'application/x-www-form-urlencoded',
    'Content-Length': Buffer.byteLength(body) } };
}

async function application(origin, document = fixtureDocument) {
  const parts = new FormData();
  parts.set('email', fixtureAddress);
  parts.set('document', new Blob([document], { type: 'application/pdf' }), 'reviewed.pdf');
  parts.set('operation', 'submit');
  const response = new Response(parts);
  const body = Buffer.from(await response.arrayBuffer());
  return { method: 'POST', body, headers: { Origin: origin, 'Content-Type': response.headers.get('content-type'),
    'Content-Length': body.length } };
}

test('owned HTTPS exposes two listing layouts through explicit trust and separate form destinations', async () => {
  const credentials = testCertificate();
  const site = await startFixtureSite(credentials);
  const { origin } = site;
  const ca = credentials.cert;
  try {
    await assert.rejects(visit(`${origin}/board`), { code: 'DEPTH_ZERO_SELF_SIGNED_CERT' });
    const board = await visit(`${origin}/board`, { ca });
    assert.equal(board.status, 200);
    assert.equal(board.body.match(/https:\/\/schema.org\/JobPosting/gu).length, 2);
    assert.match(board.body, /href="\/board\/detail"/u);
    assert.match((await visit(`${origin}/board/detail`, { ca })).body, /<h1>Synthetic archive assistant<\/h1>/u);
    assert.match((await visit(`${origin}/odoo/jobs/synthetic`, { ca })).body, /<h1 id="posting">Synthetic library assistant<\/h1>/u);
    assert.match((await visit(`${origin}/apply`, { ca })).body, /action="\/submit".*multipart\/form-data/u);
    assert.equal((await visit(`${origin}/register`, { ...registration(origin), ca })).location, '/status/registration');
    assert.equal((await visit(`${origin}/submit`, { ...await application(origin), ca })).location, '/status/application');
    const host = site.readback();
    assert.deepEqual(host.counts, { register: 1, submit: 1 });
    assert.notEqual(host.registration, host.application);
    assert.ok((await visit(`${origin}/status/application`, { ca })).body.includes(host.application));
  } finally { await site.close(); }
});

test('application acceptance survives a lost HTTPS response and a new connection without a second POST', async () => {
  const credentials = testCertificate();
  const site = await startFixtureSite({ ...credentials, dropApplicationResponse: true });
  const { origin } = site;
  const ca = credentials.cert;
  try {
    await assert.rejects(visit(`${origin}/submit`, { ...await application(origin), ca }), { code: 'ECONNRESET' });
    const host = site.readback();
    const passive = await visit(`${origin}/status/application`, { ca });
    assert.equal(passive.status, 200);
    assert.ok(passive.body.includes(host.application));
    assert.deepEqual(site.readback(), host);
    assert.deepEqual(host.counts, { register: 0, submit: 1 });
  } finally { await site.close(); }
});

test('changed data and foreign origin do not create an accepted receipt', async () => {
  const credentials = testCertificate();
  const site = await startFixtureSite(credentials);
  const { origin } = site;
  const ca = credentials.cert;
  try {
    const mismatched = await application(origin, 'unreviewed fixture contents');
    assert.equal((await visit(`${origin}/submit`, { ...mismatched, ca })).status, 422);
    assert.equal((await visit(`${origin}/register`, { ...registration(origin, 'different@example.invalid'), ca })).status, 422);
    const foreign = registration('https://unrelated.example');
    assert.equal((await visit(`${origin}/register`, { ...foreign, ca })).status, 403);
    assert.deepEqual(site.readback(), { counts: { register: 1, submit: 1 }, registration: undefined, application: undefined });
    assert.equal((await visit(`${origin}/status/application`, { ca })).status, 404);
  } finally { await site.close(); }
});

test('one synthetic registration and sign-in unlock one attachment send and the same passive receipt', async () => {
  const credentials = testCertificate();
  const site = await startFixtureSite({ ...credentials, authenticated: true, dropApplicationResponse: true });
  const { origin } = site;
  const ca = credentials.cert;
  const password = randomBytes(32).toString('base64url');
  try {
    assert.equal((await visit(`${origin}/apply`, { ca })).status, 403);
    assert.match((await visit(`${origin}/register`, { ca })).body, /autocomplete="new-password"/u);
    assert.match((await visit(`${origin}/sign-in`, { ca })).body, /autocomplete="current-password"/u);
    assert.equal((await visit(`${origin}/register`, { ...credentialForm(origin, 'register', password), ca })).location,
      '/status/registration');
    assert.equal((await visit(`${origin}/sign-in`, {
      ...credentialForm(origin, 'sign-in', randomBytes(32).toString('base64url')), ca,
    })).status, 403);
    const signIn = await visit(`${origin}/sign-in`, { ...credentialForm(origin, 'sign-in', password), ca });
    assert.equal(signIn.location, '/apply');
    assert.equal(signIn.setCookie?.length, 1);
    assert.ok(signIn.setCookie[0].endsWith('; Path=/; Secure; HttpOnly; SameSite=Strict'));
    const cookie = signIn.setCookie[0].split(';', 1)[0];
    assert.equal((await visit(`${origin}/apply`, { ca, headers: { Cookie: cookie } })).status, 200);
    const post = await application(origin);
    await assert.rejects(visit(`${origin}/submit`, { ...post, ca, headers: { ...post.headers, Cookie: cookie } }),
      { code: 'ECONNRESET' });
    const ledger = site.readback();
    assert.equal((await visit(`${origin}/status/application`, { ca })).status, 403);
    const recovery = await visit(`${origin}/status/application`, { ca, headers: { Cookie: cookie } });
    assert.equal(recovery.status, 200);
    assert.ok(recovery.body.includes(ledger.application));
    assert.deepEqual(site.readback(), ledger);
    assert.deepEqual(ledger.counts, { register: 1, submit: 1 });
    assert.equal(ledger.signIns, 1);
  } finally { await site.close(); }
});
