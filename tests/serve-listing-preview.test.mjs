import assert from 'node:assert/strict';
import { once } from 'node:events';
import { request } from 'node:http';
import { test } from 'node:test';
import { FIXTURE_URL } from '../src/listing.mjs';
import { createListingPreviewServer } from '../tools/serve-listing-preview.mjs';

const fixture = new URL(FIXTURE_URL);
const titleMetadata = '<meta itemprop="title" content="Research Associate, Materials">';

async function startPreview(t, options) {
  const server = createListingPreviewServer(options);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));

  const { port } = server.address();
  return (path = fixture.pathname, { host = fixture.host, method = 'GET' } = {}) => new Promise((resolve, reject) => {
    const outgoing = request({ hostname: '127.0.0.1', port, path, method, headers: { Host: host } }, incoming => {
      incoming.setEncoding('utf8');
      let body = '';
      incoming.on('data', chunk => { body += chunk; });
      incoming.on('end', () => resolve({ status: incoming.statusCode, headers: incoming.headers, body }));
      incoming.on('error', reject);
    });
    outgoing.on('error', reject);
    outgoing.end();
  });
}

test('serves the exact synthetic listing evidence without external resources', async t => {
  const visit = await startPreview(t);
  const { status, headers, body } = await visit();
  assert.equal(status, 200);
  assert.equal(headers['content-type'], 'text/html; charset=utf-8');
  assert.equal(headers['cache-control'], 'no-store');
  assert.match(headers['content-security-policy'], /default-src 'none'/u);

  assert.deepEqual(body.match(/<meta name="generator"[^>]+>/gu), ['<meta name="generator" content="Odoo">']);
  assert.deepEqual(body.match(/<meta property="og:url"[^>]+>/gu), [`<meta property="og:url" content="${FIXTURE_URL}">`]);
  assert.doesNotMatch(body, /<(?:script|img|link|iframe|form|style)\b|\s(?:src|href)\s*=/iu);

  const posting = body.match(/<main id="wrap" class="js_hr_recruitment">\s*<article itemscope itemtype="https:\/\/schema\.org\/JobPosting">([\s\S]+?)<\/article>\s*<\/main>/u)?.[1];
  assert.ok(posting);
  assert.equal(posting.match(/<section>\s*<h1>([^<]+)<\/h1>/u)?.[1], 'Research Associate, Materials');
  assert.deepEqual(posting.match(/<meta itemprop="title"[^>]+>/gu), [titleMetadata]);
  assert.match(posting, /<p itemprop="hiringOrganization"[^>]*>\s*<meta itemprop="name" content="Linden Field Lab">\s*Linden Field Lab\s*<\/p>/u);

  const excerpt = posting.match(/<\/section>\s*<div itemprop="description">\s*<p>([^<]+)<\/p>\s*<\/div>\s*<div class="oe_structure"><\/div>/u)?.[1];
  assert.equal(excerpt?.trim().replace(/\s+/gu, ' '),
    'Study sample materials. Record observations in a shared notebook. This is a fictional local listing.');
});

test('serves the same URL with only the required title metadata removed', async t => {
  const visit = await startPreview(t);
  const visitMissingTitle = await startPreview(t, { missingTitle: true });
  const ordinary = await visit();
  const missingTitle = await visitMissingTitle();

  assert.equal(missingTitle.status, 200);
  assert.equal(missingTitle.headers['cache-control'], 'no-store');
  assert.doesNotMatch(missingTitle.body, /itemprop="title"/u);
  assert.equal(missingTitle.body, ordinary.body.replace(titleMetadata, ''));
});

test('keeps unmatched paths, URL variants and unsupported requests inert', async t => {
  const visit = await startPreview(t);
  for (const [path, options] of [
    ['/'],
    ['/jobs/other-listing'],
    [`${fixture.pathname}/`],
    [`${fixture.pathname}?variant=other`],
    [fixture.pathname, { host: `localhost:${fixture.port}` }],
    [fixture.pathname, { method: 'POST' }],
  ]) {
    const { status, headers, body } = await visit(path, options);
    assert.equal(status, 404);
    assert.equal(headers.location, undefined);
    assert.match(body, /<h1>Unsupported preview page<\/h1>/u);
    assert.doesNotMatch(body, /JobPosting|og:url|name="generator"|Research Associate, Materials/u);
  }
});
