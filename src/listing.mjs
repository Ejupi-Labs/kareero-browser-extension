export const FIXTURE_URL = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1';

// Check the address before a tab witness or a page read. The serialized
// reader verifies the same constraint again in the selected document.
export function leverPostingId(address) {
  const match = typeof address === 'string' && address.match(/^https:\/\/jobs\.lever\.co\/[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/u);
  return match && match[1] !== '00000000-0000-0000-0000-000000000000' ? match[1] : null;
}

// Callers check exact object membership before using these values.
export function isLeverObservation(value) {
  const { source, title, observedAt } = value;
  const id = leverPostingId(source.originalUrl);
  return value.schemaVersion === 2 && id !== null && source.kind === 'lever-posting' &&
    source.origin === 'https://jobs.lever.co' && source.listingId === id &&
    value.employer === null && value.excerpt === null &&
    typeof title === 'string' && title.length > 0 && title.length <= 200 &&
    title.trim() === title && !title.includes('  ') &&
    !/[\p{Cc}\p{Cs}]|[^\S ]/u.test(title) && !/[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/u.test(title) &&
    typeof observedAt === 'string' && observedAt.length === 24 && !observedAt.startsWith('0000') &&
    Number.isFinite(Date.parse(observedAt)) && new Date(observedAt).toISOString() === observedAt;
}

// This function is serialized by the browser and runs only in the selected document.
// Keep it self-contained: it must not depend on extension globals or module imports.
export function extractListing(expectedUrl, observedAt, requireVisible = false) {
  const allowed = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1';
  const normalize = value => String(value ?? '').replace(/[\u0000-\u001f\u007f-\u009f\s]+/gu, ' ').trim();
  const badUnicode = value => /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(value);
  const visible = element => {
    for (let node = element; node && node.nodeType === 1; node = node.parentElement) {
      if (node.hidden || node.getAttribute('aria-hidden')?.toLowerCase() === 'true' || node.hasAttribute('inert')) return false;
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse' || Number(style.opacity) === 0) return false;
    }
    return !!element && [...element.getClientRects()].some(rect => rect.width > 0 && rect.height > 0);
  };
  const safeText = root => {
    const parts = []; let nodes = 0, remaining = 16384, cut = false;
    const visit = node => {
      if (++nodes > 4096) throw new Error('description too complex');
      if (remaining <= 0) { cut = true; return; }
      if (node.nodeType === 3) { const value = node.nodeValue ?? ''; let text = value.slice(0, remaining); if (text.length < value.length) { cut = true; if (/[\uD800-\uDBFF]$/u.test(text) && /^[\uDC00-\uDFFF]/u.test(value.slice(text.length))) text = text.slice(0, -1); } parts.push(text); remaining = cut ? 0 : remaining - text.length; return; }
      if (node.nodeType !== 1) return;
      if (/^(A|SCRIPT|STYLE|NOSCRIPT|TEMPLATE|FORM|INPUT|TEXTAREA|SELECT|BUTTON|OPTION|IFRAME|SVG|CANVAS|DETAILS|SUMMARY)$/u.test(node.tagName) || /^(button|link|checkbox|radio|textbox|combobox|switch|menuitem|slider)$/iu.test(node.getAttribute('role') ?? '') || node.hasAttribute('tabindex') || node.isContentEditable || node.hasAttribute('contenteditable') || !visible(node)) return;
      for (const child of node.childNodes) visit(child);
      if (/^(P|DIV|LI|BR|SECTION|H2|H3|H4)$/u.test(node.tagName)) parts.push(' ');
    };
    visit(root);
    return {text: normalize(parts.join('')), cut};
  };
  if (typeof expectedUrl !== 'string' || location.href !== expectedUrl ||
      typeof observedAt !== 'string' || !Number.isFinite(Date.parse(observedAt))) return {kind: 'changed'};
  try {
    if (requireVisible && document.visibilityState !== 'visible') return {kind: 'unverifiable'};
    if (expectedUrl !== allowed) {
      const match = expectedUrl.match(/^https:\/\/jobs\.lever\.co\/[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/u);
      if (!match || match[1] === '00000000-0000-0000-0000-000000000000') return {kind: 'changed'};
      if (observedAt.length !== 24 || observedAt.startsWith('0000') ||
          new Date(observedAt).toISOString() !== observedAt) return {kind: 'unverifiable'};
      // Lever places the application link beside the headline, inside the same header.
      const headers = document.querySelectorAll('.posting-header');
      if (headers.length !== 1) return {kind: 'unverifiable'};
      const header = headers[0], headlines = header.querySelectorAll('.posting-headline');
      if (headlines.length !== 1) return {kind: 'unverifiable'};
      const headings = headlines[0].querySelectorAll('h1, h2');
      if (headings.length !== 1 || !visible(headings[0])) return {kind: 'unverifiable'};
      for (let node = headings[0]; node; node = node.parentElement) {
        if (node.isContentEditable || node.hasAttribute('contenteditable') ||
            /^(FORM|BUTTON|A|TEXTAREA|SELECT)$/u.test(node.tagName)) return {kind: 'unverifiable'};
      }
      const children = headings[0].childNodes;
      if (children.length > 8 || [...children].some(child => child.nodeType !== 3)) return {kind: 'unverifiable'};
      const { text: title, cut } = safeText(headings[0]);
      if (cut || !title || title.length > 200 || badUnicode(title) || /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/u.test(title)) return {kind: 'unverifiable'};

      // A document base can redirect a root-relative link. Inspect both values without following it.
      const links = header.querySelectorAll('a[href]');
      if (links.length !== 1 || !visible(links[0])) return {kind: 'unverifiable'};
      const href = links[0].getAttribute('href');
      if ((href !== expectedUrl + '/apply' && href !== new URL(expectedUrl).pathname + '/apply') ||
          links[0].href !== expectedUrl + '/apply') return {kind: 'unverifiable'};
      if (location.href !== expectedUrl || (requireVisible && document.visibilityState !== 'visible')) return {kind: 'changed'};
      return { kind: 'preview', observation: {
        schemaVersion: 2, title, employer: null, excerpt: null, observedAt,
        source: { kind: 'lever-posting', origin: 'https://jobs.lever.co', listingId: match[1], originalUrl: expectedUrl },
      } };
    }
    const generators = document.querySelectorAll('meta[name="generator"]');
    const ogUrls = document.querySelectorAll('meta[property="og:url"]');
    const roots = document.querySelectorAll('#wrap.js_hr_recruitment > [itemscope][itemtype="https://schema.org/JobPosting"]');
    if (generators.length !== 1 || generators[0].getAttribute('content') !== 'Odoo' || ogUrls.length !== 1 || ogUrls[0].getAttribute('content') !== allowed || roots.length !== 1) return {kind: 'unverifiable'};
    const root = roots[0], headings = root.querySelectorAll('section h1'), titles = root.querySelectorAll('meta[itemprop="title"]');
    if (headings.length !== 1 || titles.length !== 1 || !visible(headings[0])) return {kind: 'unverifiable'};
    const titleResult = safeText(headings[0]), title = titleResult.text, corroborated = normalize(titles[0].getAttribute('content'));
    if (titleResult.cut || !title || title !== corroborated || title.length > 200 || badUnicode(title)) return {kind: 'unverifiable'};
    const orgs = root.querySelectorAll('[itemprop="hiringOrganization"] meta[itemprop="name"]');
    if (orgs.length > 1) return {kind: 'unverifiable'};
    let employer = orgs.length ? normalize(orgs[0].getAttribute('content')) : '';
    if (employer.length > 200 || badUnicode(employer)) return {kind: 'unverifiable'};
    if (!employer || /^(my company|your company|company name|company|unknown|n\/a)$/iu.test(employer)) employer = null;
    const children = [...root.children];
    const sectionIndex = children.findIndex(node => node.tagName === 'SECTION' && node.contains(headings[0]));
    const structureIndex = children.findIndex((node, index) => index > sectionIndex && node.classList.contains('oe_structure'));
    if (sectionIndex < 0 || structureIndex < 0) return {kind: 'unverifiable'};
    const descriptions = children.slice(sectionIndex + 1, structureIndex);
    if (descriptions.length > 1 || descriptions.some(node => node.tagName !== 'DIV')) return {kind: 'unverifiable'};
    const excerptResult = descriptions.length ? safeText(descriptions[0]) : {text: '', cut: false};
    let excerpt = excerptResult.text;
    if (badUnicode(excerpt)) return {kind: 'unverifiable'};
    if (excerpt.length > 1000 || excerptResult.cut) { excerpt = excerpt.slice(0, 999); if (/[\uD800-\uDBFF]$/u.test(excerpt)) excerpt = excerpt.slice(0, -1); excerpt = `${excerpt.trimEnd()}…`; }
    excerpt ||= null;
    const observation = {schemaVersion: 1, source: {kind: 'odoo-recruitment', origin: 'http://127.0.0.1:18669', listingId: '1', originalUrl: allowed}, title, employer, excerpt, observedAt};
    if ((requireVisible && document.visibilityState !== 'visible') ||
        new TextEncoder().encode(JSON.stringify(observation)).length > 16384) return {kind: 'unverifiable'};
    return {kind: 'preview', observation};
  } catch { return {kind: 'unverifiable'}; }
}
