import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';
import { helloAddress, readerAddress, readerAttachment, readerResult, validReaderSource } from '../src/browser-configured-reader.mjs';
import { readConfiguredPage } from '../src/browser-reader-page.mjs';

function documentFixture(url, nodes, { article = false, documentHeight = 700 } = {}) {
  const document = { visibilityState: 'visible', hasFocus: () => true,
    scrollingElement: { scrollHeight: documentHeight, scrollWidth: 1000 } };
  document.querySelector = query => query === 'meta[property="og:type"][content="article"]' && article ? {} : null;
  const window = {};
  window.top = window;
  const box = { width: 400, height: 20, right: 410, bottom: 40, left: 10, top: 20 };
  function matches(node, query) {
    if (query.startsWith('[itemtype$=')) return false;
    const [name, attribute] = query.split('[');
    const property = /^(itemprop|itemtype)="([^"]+)"\]$/u.exec(attribute ?? '');
    if (property && node[property[1]] !== property[2]) return false;
    if (attribute && !property && attribute !== 'href]') throw new Error('Unmodeled selector ' + query);
    if (attribute === 'href]' && !node.href) return false;
    const [tag, qualifier] = name.split(/[.#]/u);
    if (tag && tag !== node.tag) return false;
    return !qualifier || (name.includes('#') ? node.id === qualifier : node.className === qualifier);
  }
  function descendants(root) {
    return root.childNodes.flatMap(node => node.nodeType === 1 ? [node, ...descendants(node)] : []);
  }
  function add(description, parentElement = null) {
    if (typeof description === 'string') return { nodeType: 3, nodeValue: description };
    const [tag, props, ...children] = description;
    const supplied = props ?? {};
    const item = { tag, localName: tag, nodeType: 1, parentElement, isConnected: true,
      scrollHeight: 20, clientHeight: 20, scrollWidth: 400, clientWidth: 400, ...supplied };
    item.classList = supplied.className?.split(' ') ?? [];
    item.childNodes = children.map(child => add(child, item));
    item.closest = (pattern) => {
      for (let current = item; current; current = current.parentElement) {
        if (pattern.split(',').includes(current.tag) || (current.private && pattern.includes('[data-private]'))) return current;
      }
      return null;
    };
    item.getBoundingClientRect = () => supplied.offscreen ? { ...box, left: 1100, right: 1500 }
      : supplied.top ? { ...box, top: supplied.top, bottom: supplied.top + box.height } : box;
    item.hasAttribute = attribute => Object.hasOwn(supplied, attribute);
    item.getAttribute = attribute => supplied[attribute] ?? null;
    item.contains = node => descendants(item).includes(node);
    item.querySelectorAll = query => search(item, query);
    return item;
  }
  function search(root, query) {
    return descendants(root).filter(node => query.split(',').some(match => {
      const [parent, selector] = match.split(' ');
      if (!selector) return matches(node, parent);
      return matches(node, selector) && node.parentElement && matches(node.parentElement, parent);
    }));
  }
  const root = { childNodes: nodes.map(node => add(node)) };
  document.querySelectorAll = query => search(root, query);
  const context = { document, window, URL, TextEncoder, location: { href: url }, innerWidth: 1000, innerHeight: 700,
    getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1', clipPath: 'none' }) };
  return (mode, rule, offerRules = false, retained = false, publication = false) => JSON.parse(JSON.stringify(runInNewContext(
    '(' + readConfiguredPage.toString() + ')(expected, mode, rule, offerRules, retained, publication)',
    { ...context, expected: url, mode, rule, offerRules, retained, publication },
  )));
}

test('a publication retains safe visible sources and treats query links as unverified hints', () => {
  const url = 'https://work.example/jobs/42?utm_source=public#responsibilities';
  const layout = [['main', null, ['h1', null, 'Pâtissier'],
    ['p', { itemprop: 'description' }, 'Préparez le pain.'],
    ['p', { itemprop: 'qualifications' }, 'Expérience du fournil.'],
    ['div', { itemprop: 'jobLocation' }, 'Genève'],
    ['div', { itemprop: 'hiringOrganization' }, 'Four et farine'],
    ['span', { itemprop: 'identifier' }, '42'],
    ['a', { itemprop: 'applicationUrl', href: 'https://work.example/apply/42' }, 'Candidature'],
    ['a', { itemprop: 'applicationUrl', href: 'https://work.example/apply?token=test' }, 'Portail'],
    ['p', { private: true }, 'Private account'],
    ['form', null, ['p', null, 'Filled-out form']],
  ]];
  const result = documentFixture(url, layout)('detail', null, false, false, true);
  assert.equal(result.outcome, 'publication_candidate');
  assert.deepEqual(result.title, { value: 'Pâtissier', source: { kind: 'text_span', block: 0, start: 0, end: 10 } });
  assert.deepEqual(result.description, { value: 'Préparez le pain.', source: { kind: 'semantic_field', field: 'description' } });
  assert.deepEqual(result.requirements.map(item => item.value), ['Expérience du fournil.']);
  assert.equal(result.location.value, 'Genève');
  assert.equal(result.identity.postingId.value, '42');
  assert.equal(result.identity.organization.value, 'Four et farine');
  assert.deepEqual(result.channels.map(({ kind, url }) => [kind, url]), [
    ['application_link', 'https://work.example/apply/42'], ['contact_hint', null],
  ]);
  assert.doesNotMatch(JSON.stringify(result), /token|Filled-out form|Private account|utm_source/u);
  assert.deepEqual(documentFixture(url, layout, { article: true })('detail', null, false, false, true), {
    outcome: 'insufficient_evidence',
  });
  const plain = [['main', null, ['h1', null, 'Operations coordinator'], ['p', null, 'Organize shipping.']]];
  const plainResult = documentFixture(url, plain)('detail', null, false, false, true);
  assert.equal(plainResult.outcome, 'publication_candidate');
  assert.equal(plainResult.title.value, 'Operations coordinator');
  assert.equal(plainResult.identity, null);
  assert.equal(plainResult.complete, false);
});

test('only an unambiguous whole JobPosting description is marked complete', () => {
  const url = 'https://work.example/jobs/42';
  const expected = 'Mix the dough. Shape and bake the bread.';
  const layout = (props, body, second = []) => [['main', null,
    ['article', { itemscope: '', itemtype: 'https://schema.org/JobPosting' },
      ['h1', null, 'Pâtissier'],
      ['section', { itemprop: 'description', ...props }, ...body],
      ['p', { itemprop: 'qualifications' }, 'Expérience du fournil.'],
    ], ...second,
  ]];
  const whole = [['p', null, 'Mix the dough.'], ['p', null, 'Shape and bake the bread.']];
  const read = nodes => documentFixture(url, nodes)('detail', null, false, false, true);
  assert.equal(read(layout({}, whole)).description.value, expected);
  assert.equal(read(layout({}, whole)).complete, true);
  for (const result of [read(layout({ scrollHeight: 40 }, whole)),
    read(layout({}, [...whole, ['p', { offscreen: true }, 'Continue before dusk.']])),
    read(layout({}, [['p', null, 'x'.repeat(4500)]])),
    read(layout({}, whole, [['section', { itemtype: 'https://schema.org/JobPosting', itemscope: '' }, 'Other posting']]))]) {
    assert.equal(result.outcome, 'publication_candidate');
    assert.equal(result.complete, false);
  }
});

test('one unmarked posting includes lower rendered requirements and an Apply control without activating it', () => {
  const url = 'https://work.example/jobs/42';
  const first = 'Help prepare the kitchen and check the equipment. '.repeat(24).trim();
  const second = 'Prepare ingredients according to the daily plan. '.repeat(24).trim();
  const requirements = 'Weekend shifts and workplace French are required.';
  function layout(oversized) {
    return [['main', null, ['article', null, ['h1', null, 'Bakery team member'],
      ['p', null, oversized ? first.repeat(4) : first],
      ['h2', { top: 920 }, 'The work'],
      ['p', { top: 1000 }, second],
      ['h2', { top: 1720 }, 'Requirements'],
      ['p', { top: 1780 }, requirements],
      ['button', { top: 2400 }, 'Apply'],
      ['form', { top: 2620 }, ['p', null, 'Private entered content']],
    ], ['aside', { top: 2800 }, ['p', null, 'Unrelated vacancies']]]];
  }
  const observe = oversized => documentFixture(url, layout(oversized), { documentHeight: 3100 })('detail', null, false, false, true);
  const full = observe(false);
  assert.equal(full.outcome, 'publication_candidate');
  assert.equal(full.complete, true);
  assert.match(full.description.value, /Weekend shifts/u);
  assert.deepEqual(full.requirements.map(item => item.value), [requirements]);
  assert.deepEqual(full.channels.map(({ kind, label, url }) => [kind, label, url]), [['application_control', 'Apply', null]]);
  assert.doesNotMatch(JSON.stringify(full), /Private entered|Unrelated vacancies/u);
  const partial = observe(true);
  assert.equal(partial.complete, false);
  assert.ok(Buffer.byteLength(partial.description.value) <= 4096);
  assert.deepEqual(partial.requirements.map(item => item.value), [requirements]);
  assert.equal(partial.channels[0].kind, 'application_control');
});

test('a retained page projects visible evidence only and withholds an article or list', () => {
  const url = 'https://work.example/jobs/bakery?utm_source=public#responsibilities';
  const detail = [
    ['main', null, ['h1', null, 'Bread production'], ['p', null, 'Prepare dough'],
      ['a', { href: 'https://work.example/apply?token=test' }, 'Apply']],
  ];
  assert.deepEqual(documentFixture(url, detail)('detail', null, false, true), {
    outcome: 'selected_page', items: [{ url, title: 'Bread production', text: 'Prepare dough' }], links: [],
  });
  assert.deepEqual(documentFixture(url, detail, { article: true })('detail', null, false, true), {
    outcome: 'insufficient_evidence', items: [], links: [],
  });
  const list = [['main', null, ['h1', null, 'Openings'], ['article', null, ['h2', null, 'Baker']],
    ['article', null, ['h2', null, 'Assistant']]]];
  assert.deepEqual(documentFixture(url, list)('detail', null, false, true), {
    outcome: 'needs_navigation', items: [], links: [],
  });
});

function source(origin, pathPrefix, mode, rule, queryRule = null) {
  return { sourceId: randomUUID(), revision: 1, origin, pathPrefix, queryRule, mode, rule };
}
function project(current, descriptor, raw, offerRules = false) {
  const sessionId = randomUUID();
  const goalId = randomUUID();
  const reader = readerAttachment({ type: 'reader_attached', version: 2, sessionId, goalId, source: descriptor,
    ...(offerRules ? { offerRules: true } : {}) }, current);
  assert.ok(reader);
  const result = readerResult(raw, reader, current);
  assert.equal(result.goalId, goalId);
  assert.equal(result.sessionId, sessionId);
  assert.equal(result.sourceId, descriptor.sourceId);
  assert.equal(result.sourceRevision, descriptor.revision);
  return result;
}

test('a configured detail reads a bakery listing on its public posting parameter without exporting account or query data', () => {
  const origin = 'https://workshop.example';
  const url = origin + '/jobs/show?job=42';
  const rule = { root: 'main.opening', title: 'h1.job', text: 'div.description', link: null };
  const configured = source(origin, '/jobs/', 'detail', rule, { path: '/jobs/show', key: 'job' });
  const read = documentFixture(url, [
    ['main', { className: 'opening' },
      ['h1', { className: 'job' }, 'Morning baker'],
      ['div', { className: 'description' }, 'Part-time shifts in Porto.',
        ['form', null, ['input', null, 'Never export this password.']],
        ['span', { private: true }, 'Account marker'],
      ],
      ['a', { href: origin + '/jobs/show?job=17' }, 'Other opening'],
      ['a', { href: origin + '/jobs/show?job=17&token=private' }, 'Session-bound link'],
      ['a', { href: 'https://other.example/jobs/show?job=2' }, 'Outside source'],
    ],
  ]);
  const result = project(url, configured, read('detail', rule));
  assert.equal(result.outcome, 'declared');
  assert.deepEqual(result.items, [{ url, title: 'Morning baker', text: 'Part-time shifts in Porto.' }]);
  assert.deepEqual(result.links, [{ url: origin + '/jobs/show?job=17', label: 'Other opening' }]);
  assert.doesNotMatch(JSON.stringify(result), /private|password|Outside source|Account marker/u);
});

test('a second source describes an operations board as repeated listings and asks for ordinary navigation when attribution fails', () => {
  const origin = 'https://warehouse.example';
  const url = origin + '/roles/index';
  const rule = { root: 'article.card', title: 'h2.position', text: 'p.summary', link: 'a.details' };
  const configured = source(origin, '/roles/', 'list', rule);
  const read = documentFixture(url, [
    ['main', null, ['h1', null, 'Open roles'],
      ['article', { className: 'card' }, ['h2', { className: 'position' }, 'Operations coordinator'],
        ['p', { className: 'summary' }, 'Coordinate afternoon shipments.'],
        ['a', { className: 'details', href: origin + '/roles/dispatch' }, 'Open posting']],
      ['article', { className: 'card' }, ['h2', { className: 'position' }, 'Stock supervisor'],
        ['p', { className: 'summary' }, 'Supervise the stock room.'],
        ['a', { className: 'details', href: origin + '/roles/stock' }, 'Open posting']],
    ],
  ]);
  const result = project(url, configured, read('list', rule));
  assert.equal(result.outcome, 'declared');
  assert.deepEqual(result.items.map(item => item.title), ['Operations coordinator', 'Stock supervisor']);
  const missing = { ...rule, root: 'article.unrecognized' };
  const fallback = project(url, { ...configured, rule: missing }, read('list', missing));
  assert.equal(fallback.outcome, 'needs_navigation');
  assert.deepEqual(fallback.items, []);
  assert.equal(fallback.links.length, 2);
  assert.equal(read('detail', null).outcome, 'needs_navigation');
});

test('an explicitly selected detail page remains attributable when its declared rule does not match', () => {
  const origin = 'https://warehouse.example';
  const url = origin + '/roles/dispatch';
  const rule = { root: 'article.expected', title: 'h1', text: 'p', link: null };
  const configured = source(origin, '/roles/', 'detail', rule);
  const read = documentFixture(url, [
    ['main', null, ['h1', null, 'Operations coordinator'], ['p', null, 'Coordinate afternoon shipments.'],
      ['p', { offscreen: true }, 'Offscreen marker'], ['button', null, 'Submit'],
      ['nav', null, ['p', null, 'Private menu']], ['input', null, 'Field value']],
  ]);
  const result = project(url, configured, read('detail', rule));
  assert.equal(result.outcome, 'selected_page');
  assert.deepEqual(result.items, [{ url, title: 'Operations coordinator', text: 'Coordinate afternoon shipments.' }]);
});

test('the first hello strips every query and fragment, and only the single configured canonical posting parameter can return', () => {
  const origin = 'https://workshop.example';
  const url = origin + '/jobs/show';
  const configured = source(origin, '/jobs/', 'detail', null, { path: '/jobs/show', key: 'job' });
  assert.equal(readerAddress(url + '?job=42', configured), url + '?job=42');
  for (const unsafe of ['?job=%34%32', '?job=042', '?job=42&job=2', '?job=42&token=owner', '?session=42', '?job=42#cookie', '?', '#']) {
    assert.equal(readerAddress(url + unsafe, configured), null, unsafe);
    assert.equal(helloAddress(url + unsafe)?.href, url);
  }
  assert.equal(readerAddress(origin + '/jobs/another?job=42', configured), null);
  assert.equal(readerAddress(origin + '/login/show?job=42', configured), null);
  assert.equal(validReaderSource({ ...configured, queryRule: { path: '/jobs/show', key: 'token' } }), false);
  assert.equal(validReaderSource({ ...configured, rule: { root: 'main:has(input)', title: 'h1', text: null, link: null } }), false);
});

test('a witnessed reader rule can be reused on a different posting without retaining the first posting fields', () => {
  const origin = 'https://workshop.example';
  const firstUrl = origin + '/jobs/show?job=42';
  const secondUrl = origin + '/jobs/show?job=83';
  const configured = source(origin, '/jobs/', 'detail', null, { path: '/jobs/show', key: 'job' });
  const layout = (url, title, description, className = 'opening') => documentFixture(url, [
    ['main', { className, id: 'temporary-employee-account' },
      ['h1', null, title], ['p', { className: 'summary' }, description],
      ['form', null, ['input', null, 'Never collect passwords.']],
    ],
  ]);
  const first = layout(firstUrl, 'Morning baker', 'Prepare bread on weekday mornings.');
  const ordinary = project(firstUrl, configured, first('detail', null));
  assert.equal(ordinary.outcome, 'selected_page');
  assert.equal(Object.hasOwn(ordinary, 'ruleOptions'), false);
  const firstProbe = project(firstUrl, configured, first('detail', null, true), true);
  assert.equal(firstProbe.outcome, 'selected_page');
  assert.deepEqual(firstProbe.ruleOptions, [{
    rule: { root: 'main.opening', title: 'h1', text: 'p.summary', link: null },
    items: [{ url: firstUrl, title: 'Morning baker' }],
  }]);
  assert.doesNotMatch(JSON.stringify(firstProbe.ruleOptions), /temporary|password|Prepare bread/u);
  const accepted = { ...configured, revision: configured.revision + 1, rule: firstProbe.ruleOptions[0].rule };
  const second = layout(secondUrl, 'Apprentice pastry maker', 'Help prepare pastries during evening shifts.');
  const reused = project(secondUrl, accepted, second('detail', accepted.rule));
  assert.equal(reused.outcome, 'declared');
  assert.deepEqual(reused.items, [{ url: secondUrl, title: 'Apprentice pastry maker', text: 'Help prepare pastries during evening shifts.' }]);
  assert.doesNotMatch(JSON.stringify(reused), /Morning baker|job=42/u);
  assert.deepEqual(layout(secondUrl, 'Apprentice pastry maker', 'Shift details.', 'UNSTABLE-932')('detail', accepted.rule, true).ruleOptions, []);
  const changedLayout = layout(secondUrl, 'Apprentice pastry maker', 'Shift details.', 'new-layout');
  assert.equal(project(secondUrl, accepted, changedLayout('detail', accepted.rule)).outcome, 'selected_page');
  assert.equal(readerAttachment({ type: 'reader_attached', version: 2, sessionId: randomUUID(), goalId: randomUUID(),
    source: accepted, offerRules: true }, 'https://outside.example/jobs/show?job=83'), null);
});

test('a witnessed list offers a repeated structural rule, while an ambiguous list keeps the navigation fallback', () => {
  const origin = 'https://warehouse.example';
  const url = origin + '/roles/index';
  const configured = source(origin, '/roles/', 'list', null);
  const card = (slug, title, className = 'opening') => ['article', { className }, ['h2', null, title],
    ['a', { href: origin + '/roles/' + slug }, 'Read more']];
  const layout = (...cards) => documentFixture(url, [['main', null, ['h1', null, 'Roles'], ...cards]]);
  const positive = layout(card('one', 'Operations coordinator'), card('two', 'Stock supervisor'));
  const probe = project(url, configured, positive('list', null, true), true);
  assert.equal(probe.outcome, 'needs_navigation');
  assert.deepEqual(probe.ruleOptions, [{
    rule: { root: 'article.opening', title: 'h2', text: null, link: 'a' },
    items: [{ url: origin + '/roles/one', title: 'Operations coordinator' }, { url: origin + '/roles/two', title: 'Stock supervisor' }],
  }]);
  const ambiguous = layout(card('one', 'Operations coordinator'), card('two', 'Stock supervisor', 'unrelated'));
  const navigation = project(url, configured, ambiguous('list', null, true), true);
  assert.equal(navigation.outcome, 'needs_navigation');
  assert.deepEqual(navigation.ruleOptions, []);
});
