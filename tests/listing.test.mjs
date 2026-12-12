import { test } from 'node:test';
import assert from 'node:assert/strict';
import { extractListing, FIXTURE_URL } from '../src/listing.mjs';

const timestamp = '2026-11-30T12:00:00.000Z';
function fixture({title = 'Kareero Fixture — Synthetic Research Associate', metaTitle = title, employer = 'My Company', description = 'Synthetic vacancy for the local Kareero recruitment fixture.', extra = [], og = FIXTURE_URL, generator = 'Odoo'} = {}) {
  const text = value => ({nodeType: 3, nodeValue: value});
  function element(tag, children = [], attrs = {}) {
    const node = {nodeType: 1, tagName: tag, childNodes: children, children: children.filter(x => x.nodeType === 1), parentElement: null, hidden: false, isContentEditable: false, attrs,
      getAttribute(name) { return this.attrs[name] ?? null; }, hasAttribute(name) { return Object.hasOwn(this.attrs, name); }, getClientRects() { return [{width: 100, height: 20}]; },
      classList: {contains(name) { return (attrs.class ?? '').split(' ').includes(name); }}, contains(other) { return this === other || this.children.some(child => child.contains(other)); }};
    for (const child of children) if (child.nodeType === 1) child.parentElement = node;
    return node;
  }
  const heading = element('H1', [text(title)]), section = element('SECTION', [heading]);
  const descriptionNode = element('DIV', [element('P', [text(description), ...extra])]), structure = element('DIV', [], {class: 'oe_structure'});
  const root = element('DIV', [section, descriptionNode, structure]);
  const meta = value => ({getAttribute: () => value});
  root.querySelectorAll = selector => ({'section h1': [heading], 'meta[itemprop="title"]': [meta(metaTitle)], '[itemprop="hiringOrganization"] meta[itemprop="name"]': employer === null ? [] : [meta(employer)]}[selector] ?? []);
  const doc = {querySelectorAll: selector => ({'meta[name="generator"]': [meta(generator)], 'meta[property="og:url"]': [meta(og)], '#wrap.js_hr_recruitment > [itemscope][itemtype="https://schema.org/JobPosting"]': [root]}[selector] ?? [])};
  return {doc, element, text, root, heading, descriptionNode};
}
function run(options = {}, url = FIXTURE_URL, {requireVisible = false, visibilityState = 'visible'} = {}) {
  const f = fixture(options), old = {document: globalThis.document, location: globalThis.location, getComputedStyle: globalThis.getComputedStyle};
  globalThis.document = {...f.doc, visibilityState}; globalThis.location = {href: url}; globalThis.getComputedStyle = node => ({display: node.attrs?.display ?? 'block', visibility: 'visible', opacity: '1'});
  try { return extractListing(url, timestamp, requireVisible); } finally { Object.assign(globalThis, old); }
}

test('projects stock evidence into the closed v1 object with unknown generic employer', () => {
  assert.deepEqual(run(), {kind: 'preview', observation: {schemaVersion: 1, source: {kind: 'odoo-recruitment', origin: 'http://127.0.0.1:18669', listingId: '1', originalUrl: FIXTURE_URL}, title: 'Kareero Fixture — Synthetic Research Associate', employer: null, excerpt: 'Synthetic vacancy for the local Kareero recruitment fixture.', observedAt: timestamp}});
  assert.equal(run({employer: 'Northstar Lab'}).observation.employer, 'Northstar Lab');
  assert.equal(run({employer: null, description: ''}).observation.excerpt, null);
});
test('withholds ambiguous or unverified listing evidence and URL variants', () => {
  for (const options of [{metaTitle: 'Different'}, {title: 'x'.repeat(201)}, {generator: 'Other'}, {og: 'http://localhost:8069/jobs/1'}, {employer: 'x'.repeat(201)}]) assert.equal(run(options).kind, 'unverifiable');
  for (const url of [FIXTURE_URL + '?token=x', FIXTURE_URL + '#part', FIXTURE_URL.replace('127.0.0.1', 'user:pass@127.0.0.1')]) assert.equal(run({}, url).kind, 'changed');
});
test('excludes hidden, editable and form text from the bounded excerpt', () => {
  const f = fixture(), hidden = f.element('SPAN', [f.text(' private-hidden ')], {display: 'none'}), form = f.element('FORM', [f.text(' private-form ')]), editable = f.element('DIV', [f.text(' private-editable ')], {contenteditable: 'true'}), link = f.element('A', [f.text(' link-control ')]), role = f.element('DIV', [f.text(' role-control ')], {role: 'button'});
  const result = run({description: 'Public detail', extra: [hidden, form, editable, link, role]});
  assert.equal(result.observation.excerpt, 'Public detail');
});
test('indicates clipping inside the 1,000-character excerpt without splitting astral text', () => {
  const result = run({description: 'a'.repeat(998) + '😀' + 'b'.repeat(10)});
  assert.equal(result.kind, 'preview'); assert.equal(result.observation.excerpt, 'a'.repeat(998) + '…');
  assert.ok(result.observation.excerpt.length <= 1000);
  assert.equal(run({description: 'a'.repeat(16383) + '😀tail'}).observation.excerpt, 'a'.repeat(999) + '…');
});

test('the opt-in delivery sample attests a visible document with the exact returned fields', () => {
  const original = run();
  assert.deepEqual(run({}, FIXTURE_URL, { requireVisible: true }), original);
  assert.deepEqual(run({}, FIXTURE_URL, { requireVisible: true, visibilityState: 'hidden' }), {kind: 'unverifiable'});
  assert.deepEqual(run({}, FIXTURE_URL, { visibilityState: 'hidden' }), original);
});

test('lookalike jobs preserve exact text for review without converting the observation into markup', () => {
  const title = 'Laboratory coordinator';
  const description = '<a href="/change">See listing</a> ' + 'X'.repeat(965);
  const first = run({title, employer: 'Linden Field Lab', description}).observation;
  const later = run({title, employer: null, description: ''}).observation;
  assert.equal(first.title, later.title);
  assert.equal(first.source.originalUrl, later.source.originalUrl);
  assert.equal(first.excerpt, description);
  assert.equal(first.employer, 'Linden Field Lab');
  assert.equal(later.employer, null);
  assert.equal(later.excerpt, null);
});
