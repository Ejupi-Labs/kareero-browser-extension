import { test } from 'node:test';
import assert from 'node:assert/strict';
import { extractListing } from '../src/listing.mjs';
import { canonicalListing, listingDigest } from '../src/listing-delivery-protocol.mjs';

const job = {
  'employer': null,
  'excerpt': null,
  'observedAt': '2026-04-20T08:30:45.123Z',
  'schemaVersion': 2,
  'source': {
    'kind': 'lever-posting',
    'listingId': '46c6285e-c15b-4bdb-b7eb-9cf1f990bd9d',
    'origin': 'https://jobs.lever.co',
    'originalUrl': 'https://jobs.lever.co/linden-lab/46c6285e-c15b-4bdb-b7eb-9cf1f990bd9d'
  },
  'title': 'Technicienne de laboratoire – Genève'
};
const url = job.source.originalUrl;
const secondId = '93e73c1c-8812-49e2-b1d2-dbe5e31fbd68';
const unrelated = url.replace(job.source.listingId, secondId);
const refused = [
  url + '?via=private', url + '#application', url + '/apply', url + '/', url + '\n',
  url.replace('https:', 'http:'), url.replace('jobs.', 'account@jobs.'), url.replace('.co/', '.co:443/'),
  url.replace('.co/', '.co.example/'), url.replace('linden-lab', 'linden%2Flab'),
  url.replace('linden-lab', 'a'.repeat(81)), url.replace('linden-lab', '../linden-lab'),
  url.replace(job.source.listingId, job.source.listingId.toUpperCase()),
  url.replace(job.source.listingId, '00000000-0000-0000-0000-000000000000'),
];

function read({ page = url, expected = url, title = job.title, link = page + '/apply', base = page, hidden = false,
  editable = false, ambiguous = false, hiddenLink = false, visibilityState = 'visible', extraLink = false,
  nested = false, form = false, missing = false, headlines = 1, headers = 1, timestamp = job.observedAt } = {}) {
  const saved = ['document', 'location', 'getComputedStyle'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
  const element = (tagName, parentElement = null, attrs = {}) => ({
    nodeType: 1, tagName, parentElement, hidden: false, isContentEditable: false, childNodes: [],
    getAttribute: name => attrs[name] ?? null, hasAttribute: name => Object.hasOwn(attrs, name),
    getClientRects: () => [{ width: 280, height: 36 }],
  });
  const header = element('DIV', form ? element('FORM') : null);
  // A hosted posting keeps the title in the headline and the application link in the block beside it.
  const headline = element('DIV', header), buttons = element('DIV', header);
  const titleNode = element('H2', headline);
  titleNode.hidden = hidden;
  titleNode.isContentEditable = editable;
  const text = { nodeType: 3, nodeValue: title };
  titleNode.childNodes = nested ? [Object.assign(element('BUTTON', titleNode), { childNodes: [text] })] : [text];
  const apply = element('A', buttons, { href: link });
  Object.defineProperty(apply, 'href', { get: () => new URL(link, base).href });
  apply.hidden = hiddenLink;
  const headings = ambiguous ? [titleNode, element('H2', headline)] : [titleNode];
  const links = extraLink ? [apply, element('A', buttons, { href: unrelated + '/apply' })] : [apply];
  header.querySelectorAll = selector => {
    if (selector === '.posting-headline') return Array(headlines).fill(headline);
    if (selector === 'a[href]') return links;
    throw new Error('Unrelated content inspected');
  };
  headline.querySelectorAll = selector => {
    if (selector === 'h1, h2') return headings;
    if (selector === 'a[href]') return [];
    throw new Error('Unrelated content inspected');
  };
  const doc = { visibilityState, querySelectorAll(selector) {
    assert.equal(selector, '.posting-header');
    return missing ? [] : Array(headers).fill(header);
  } };
  try {
    Object.assign(globalThis, { document: doc, location: { href: page },
      getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1' }) });
    return extractListing(expected, timestamp, true);
  } finally {
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  }
}

test('reads only the visible public title and the reviewed Lever posting identity', () => {
  assert.deepEqual(read({ title: ' Technicienne  de laboratoire –\n Genève ' }), { kind: 'preview', observation: job });
  assert.equal(read({ link: new URL(url).pathname + '/apply' }).kind, 'preview');
  assert.equal(read({ page: unrelated }).kind, 'changed');
  assert.equal(read({ page: unrelated, expected: unrelated }).observation.source.listingId, secondId);
});

test('a root-relative apply link must resolve to the reviewed posting on the same origin', () => {
  const link = new URL(url).pathname + '/apply';
  const base = 'https://other.invalid/jobs/';
  assert.equal(read({ link, base }).kind, 'unverifiable');
  assert.equal(read({ link, base: 'https://jobs.lever.co/other/' }).kind, 'preview');
  assert.equal(read({ link: url + '/apply', base }).kind, 'preview');
});

test('withholds applications, private address components and ambiguous headings', () => {
  for (const page of refused) assert.notEqual(read({ page, expected: page }).kind, 'preview', page);
  for (const options of [{ hidden: true }, { hiddenLink: true }, { ambiguous: true }, { missing: true }, { editable: true },
    { title: '' }, { title: 'a'.repeat(201) }, { title: 'A\u202eB' }, { title: 'A\ud800' }, { nested: true }, { form: true },
    { link: unrelated + '/apply' }, { link: url + '/apply?other' }, { extraLink: true }, { headlines: 0 }, { headlines: 2 },
    { headers: 2 }, { visibilityState: 'hidden' }]) {
    assert.equal(read(options).kind, 'unverifiable', JSON.stringify(options));
  }
});

test('agrees byte for byte with the desktop on the reviewed Unicode observation', async () => {
  const prepared = canonicalListing(job);
  assert.ok(prepared);
  assert.deepEqual(prepared.payload, job);
  assert.equal(new TextDecoder().decode(prepared.bytes), JSON.stringify(job));
  assert.equal(await listingDigest(prepared.bytes), 'a3c5a45b90dd31379afe92b2d99553819cb9e5965fcef23638c7f30b6d6708a0');
  const source = { ...job.source, originalUrl: unrelated, listingId: secondId };
  assert.notEqual(await listingDigest(canonicalListing({ ...job, source }).bytes), await listingDigest(prepared.bytes));
});

test('rejects mixed versions, fabricated fields and noncanonical posting data at the transfer boundary', () => {
  const source = job.source;
  for (const originalUrl of refused) assert.equal(canonicalListing({ ...job, source: { ...source, originalUrl } }), null);
  for (const changed of [{ employer: 'Taken from slug' }, { excerpt: '' }, { employer: undefined }, { schemaVersion: 1 },
    { title: 'A\nB' }, { title: 'A\u061cB' }, { title: 'A\u2068B' }, { title: 'A  B' }, { title: 'a'.repeat(199) + '😀' },
    { observedAt: '2026-02-31T12:00:00.000Z' }, { observedAt: '2026-01-01T00:00:00Z' },
    { observedAt: '0000-01-01T00:00:00.000Z' }, { other: true }, { source: { ...source, listingId: secondId } },
    { source: { ...source, originalUrl: unrelated } }, { source: { ...source, kind: 'odoo-recruitment' } },
    { source: { ...source, origin: 'https://lever.co' } }, { source: { ...source, more: true } }]) {
    assert.equal(canonicalListing({ ...job, ...changed }), null, JSON.stringify(changed));
  }
});
