// Chrome serializes this whole function into the isolated world.
export function readConfiguredPage(expected, mode, rule, offerRules = false, retained = false, publication = false) {
  if (location.href !== expected || window !== window.top
      || document.visibilityState !== 'visible' || !document.hasFocus()) return null;
  const excluded = 'form,input,textarea,select,button,nav,aside,footer,script,style,template,iframe,'
    + '[contenteditable],[role="form"],[role="textbox"],[role="dialog"],[role="navigation"],'
    + '[data-account],[data-private],[hidden],[inert],[aria-hidden="true"]';

  const scroller = document.scrollingElement;
  const scrollLeft = globalThis.scrollX ?? 0;
  const scrollTop = globalThis.scrollY ?? 0;
  const documentWidth = Math.max(innerWidth, scroller?.scrollWidth ?? 0);
  const documentHeight = Math.max(innerHeight, scroller?.scrollHeight ?? 0);

  function visible(element, allowedControl = null) {
    if (!element?.isConnected) return false;
    const exclusion = element.closest(excluded);
    if (exclusion && (exclusion !== allowedControl || allowedControl.parentElement?.closest(excluded))) return false;
    let node = element;
    for (let depth = 0; node && depth < 48; depth++, node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0
          || style.contentVisibility === 'hidden') return false;
    }
    if (node) return false;
    const box = element.getBoundingClientRect();
    if (publication) {
      if (typeof element.checkVisibility === 'function' && !element.checkVisibility({ contentVisibilityAuto: true })) return false;
      return box.width > 1 && box.height > 1 && box.right + scrollLeft > 0 && box.left + scrollLeft < documentWidth
        && box.bottom + scrollTop > 0 && box.top + scrollTop < documentHeight;
    }
    return box.width > 0 && box.height > 0 && box.right > 0 && box.left < innerWidth
      && box.bottom > 0 && box.top < innerHeight;
  }

  function entirelyRendered(element) {
    const box = element.getBoundingClientRect();
    if (box.left + scrollLeft < 0 || box.top + scrollTop < 0 || box.right + scrollLeft > documentWidth
        || box.bottom + scrollTop > documentHeight) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.clipPath !== 'none' || (style.maskImage && style.maskImage !== 'none')
          || (style.webkitLineClamp && style.webkitLineClamp !== 'none')) return false;
      if (node !== element && node !== scroller) {
        const clip = node.getBoundingClientRect();
        if ((['hidden', 'clip', 'auto', 'scroll'].includes(style.overflowX) && (box.left < clip.left || box.right > clip.right))
            || (['hidden', 'clip', 'auto', 'scroll'].includes(style.overflowY) && (box.top < clip.top || box.bottom > clip.bottom))) return false;
      }
    }
    return Number.isFinite(element.scrollHeight) && Number.isFinite(element.scrollWidth)
      && element.scrollHeight <= element.clientHeight + 1 && element.scrollWidth <= element.clientWidth + 1;
  }

  function text(element, limit, whole = false, allowedControl = null) {
    if (!visible(element, allowedControl)) return null;
    const pieces = [];
    const pending = [element];
    let remaining = 128;
    let size = 0;
    while (pending.length && (whole || size < limit)) {
      const node = pending.pop();
      if (node.nodeType === 3) {
        if (whole && node.nodeValue.length > limit * 2) return null;
        const value = node.nodeValue.slice(0, limit * 2).replace(/\s+/gu, ' ').trim();
        if (value) { pieces.push(value); size += value.length + 1; }
        if (whole && size - 1 > limit) return null;
      } else if (node.nodeType === 1) {
        if (!visible(node, allowedControl)) {
          if (whole) return null;
          continue;
        }
        if (whole && !entirelyRendered(node)) return null;
        if (node.childNodes.length > remaining) return null;
        remaining -= node.childNodes.length;
        for (let index = node.childNodes.length - 1; index >= 0; index--) pending.push(node.childNodes[index]);
      }
    }
    let value = pieces.join(' ').slice(0, limit).trim();
    if (/[\uD800-\uDBFF]$/u.test(value)) value = value.slice(0, -1).trimEnd();
    return value && !/[\p{Cc}\p{Cs}]/u.test(value) ? value : null;
  }

  function candidates(root, selector) {
    const found = root.querySelectorAll(selector);
    return found.length <= 96 ? Array.from(found).filter(element => visible(element)) : [];
  }
  function link(anchor) {
    const label = text(anchor, 150);
    return label && (!anchor.target || anchor.target === '_self') && !anchor.hasAttribute('download')
      ? { url: anchor.href, label } : null;
  }
  function capture(root, titleSelector, snippetSelector, linkSelector) {
    const [heading, extraHeading] = candidates(root, titleSelector);
    const title = !extraHeading && text(heading, 200);
    const snippets = snippetSelector ? candidates(root, snippetSelector) : [];
    const excerpt = snippets.length === 1 ? text(snippets[0], mode === 'detail' ? 1000 : 280) : null;
    if (snippetSelector && !excerpt) return null;
    const [anchor, extraAnchor] = linkSelector ? candidates(root, linkSelector) : [];
    const address = linkSelector ? !extraAnchor && link(anchor)?.url : expected;
    return title && address ? { url: address, title, text: excerpt } : null;
  }

  const [main, anotherMain] = candidates(document, 'main');
  const content = main && !anotherMain ? main : document;
  const links = retained || publication ? [] : candidates(content, 'a[href]').slice(0, 16).map(link).filter(Boolean);
  if ((retained || publication) && (document.querySelector('meta[property="og:type"][content="article"]')
      || (main && candidates(main, '[itemtype$="/Article"],[itemtype$="/NewsArticle"],[itemtype$="/BlogPosting"]').length))) {
    return publication ? { outcome: 'insufficient_evidence' } : { outcome: 'insufficient_evidence', items: [], links };
  }
  const isIndividual = main && !anotherMain && ['article', 'h2 a[href],h3 a[href]'].every((selector, index) => {
    const nodes = main.querySelectorAll(selector);
    return nodes.length <= 96 && Array.from(nodes).filter(element => visible(element)).length <= (index === 0 ? 1 : 0);
  });

  if (publication) {
    if (!isIndividual) return { outcome: 'needs_navigation' };
    const [heading, extraHeading] = candidates(main, 'h1');
    const paragraphs = candidates(main, 'p,li');
    if (!heading || extraHeading || !paragraphs.length) return { outcome: 'insufficient_evidence' };
    const blocks = [];
    const original = new URL(expected);
    const encoder = new TextEncoder();
    function keep(observed, limit, semantic = null) {
      if (blocks.length >= 24) return null;
      if (!observed || [original.search, original.hash].some(part => part && observed.includes(part))
          || /(?:https?:\/\/[^\s]+[?#])|(?:[\w.+-]+@[\w.-]+\.[a-z]{2,})/iu.test(observed)) return null;
      let value = '';
      let size = 0;
      for (const character of observed) {
        if (/[\p{Cc}\p{Cs}]/u.test(character)) return null;
        size += encoder.encode(character).length;
        if (size > limit) break;
        value += character;
      }
      value = value.trim();
      if (!value) return null;
      const length = encoder.encode(value).length;
      const block = blocks.push(value) - 1;
      const source = semantic ? { kind: 'semantic_field', field: semantic }
        : { kind: 'text_span', block, start: 0, end: length };
      return { value, source };
    }
    const field = (element, limit, semantic = null, control = null) =>
      keep(text(element, limit + 1, false, control), limit, semantic);
    const postingTypes = ['https://schema.org/JobPosting', 'http://schema.org/JobPosting'];
    const postingSelector = postingTypes.map(type => `[itemtype="${type}"]`).join(',');
    const scopes = candidates(main, postingSelector);
    if (postingTypes.includes(main.getAttribute('itemtype'))) scopes.push(main);
    const [scope, anotherScope] = scopes;
    const posting = scope && !anotherScope && scope.hasAttribute('itemscope') && scope.contains(heading) ? scope : null;
    const article = candidates(main, 'article').find(element => element.contains(heading));
    const sourceRoot = posting ?? article ?? main;
    const semanticElement = name => {
      const [element, extra] = candidates(sourceRoot, `[itemprop="${name}"]`);
      return extra ? null : element;
    };
    const semantic = (name, limit) => {
      const element = semanticElement(name);
      return element ? field(element, limit, name) : null;
    };
    const title = field(heading, 200);
    const descriptionLimit = 4096;
    const body = candidates(sourceRoot, 'h2,h3,p,li').filter(element => !element.parentElement?.closest('p,li'));
    const whole = body.map(element => text(element, descriptionLimit, true));
    const excerpts = body.map((element, index) => whole[index] ?? text(element, descriptionLimit)).filter(Boolean);
    const bodyText = excerpts.join(' ');
    const descriptionElement = semanticElement('description');
    const description = semantic('description', descriptionLimit) ?? keep(bodyText, descriptionLimit);
    if (!title || !description) return { outcome: 'insufficient_evidence' };
    const requirements = ['qualifications', 'skills', 'educationRequirements', 'experienceRequirements']
      .map(name => semantic(name, 400)).filter(Boolean);
    const location = semantic('jobLocation', 200);
    const postingId = semantic('identifier', 200);
    const organization = semantic('hiringOrganization', 200);
    const identity = postingId || organization ? { postingId, organization } : null;
    const channels = [];
    const applyLabels = new Set(['apply', 'apply now', 'apply for this job']);
    for (const anchor of candidates(sourceRoot, 'a[href]')) {
      if (channels.length >= 4) break;
      const property = anchor.getAttribute('itemprop');
      const apply = property === 'applicationUrl' || applyLabels.has(text(anchor, 150)?.toLowerCase());
      if (!apply && property !== 'applicationContact') continue;
      const label = field(anchor, 150);
      if (!label || anchor.hasAttribute('download')) continue;
      try {
        const target = new URL(anchor.href);
        const safe = target.protocol === 'https:' && !target.username && !target.password && !target.search && !target.hash;
        if (safe && apply) {
          channels.push({ kind: 'application_link', label: label.value, source: label.source, url: target.href });
        } else {
          channels.push({ kind: 'contact_hint', label: label.value, source: label.source, url: null });
        }
      } catch { /* No address attributable to this visible control. */ }
    }
    const controls = sourceRoot.querySelectorAll('button');
    if (controls.length <= 32) {
      for (const control of controls) {
        if (channels.length >= 4) break;
        if (!applyLabels.has(text(control, 150, false, control)?.toLowerCase())) continue;
        const label = field(control, 150, null, control);
        if (label) channels.push({ kind: 'application_control', label: label.value, source: label.source, url: null });
      }
    }
    if (!requirements.length) {
      const start = body.findIndex(element => ['h2', 'h3'].includes(element.localName)
        && ['requirements', 'qualifications'].includes(text(element, 100)?.toLowerCase()));
      for (let index = start + 1; start >= 0 && index < body.length && requirements.length < 4; index++) {
        if (['h2', 'h3'].includes(body[index].localName)) break;
        const item = field(body[index], 400);
        if (item) requirements.push(item);
      }
    }
    const complete = !!posting && !!descriptionElement && description.source.kind === 'semantic_field'
      && text(descriptionElement, descriptionLimit, true) === description.value
      || !scopes.length && !descriptionElement && body.length >= 2 && whole.every(Boolean)
        && description.value === bodyText && channels.some(channel => channel.kind.startsWith('application_'));
    return { outcome: 'publication_candidate', blocks, title, description, complete,
      requirements, location, identity, channels };
  }

  function classes(element) {
    const names = element.classList;
    if (!names || names.length > 32) return [];
    return Array.from(names).filter(name => /^[a-z][a-z-]{1,23}$/u.test(name)).sort().slice(0, 2);
  }
  function classSelectors(element) {
    return classes(element).map(name => element.localName + '.' + name);
  }
  function propose() {
    if (!main || anotherMain) return [];
    const options = [];
    function add(proposal, roots) {
      if (options.length >= 4 || options.some(option => JSON.stringify(option.rule) === JSON.stringify(proposal))) return;
      const captures = roots.map(root => capture(root, proposal.title, proposal.text, proposal.link));
      if (captures.every(Boolean)) {
        options.push({ rule: proposal, items: captures.map(({ url, title }) => ({ url, title })) });
      }
    }
    if (mode === 'detail' && isIndividual) {
      for (const container of [main, ...candidates(main, 'article,section').slice(0, 6)]) {
        if (candidates(container, 'h1').length !== 1) continue;
        const paragraphs = candidates(container, 'p');
        if (!paragraphs.length) continue;
        const selectors = [...classSelectors(paragraphs[0]), ...(paragraphs.length === 1 ? ['p'] : [])];
        const snippet = selectors.find(selector => candidates(container, selector).length === 1);
        if (!snippet) continue;
        for (const root of classSelectors(container)) {
          if (candidates(document, root).length === 1) add({ root, title: 'h1', text: snippet, link: null }, [container]);
        }
      }
    } else if (mode === 'list') {
      const possible = candidates(main, 'article,li').slice(0, 12);
      const selectors = new Set(possible.flatMap(classSelectors));
      for (const root of selectors) {
        if (options.length >= 4) break;
        const roots = candidates(document, root);
        if (roots.length < 2 || roots.length > 4 || roots.some(element => !main.contains(element))) continue;
        const title = ['h2', 'h3'].find(tag => roots.every(element => candidates(element, tag).length === 1));
        if (title && roots.every(element => candidates(element, 'a[href]').length === 1)) {
          add({ root, title, text: null, link: 'a' }, roots);
        }
      }
    }
    return options;
  }
  function result(outcome, items) {
    return offerRules ? { outcome, items, links, ruleOptions: propose() } : { outcome, items, links };
  }
  if (rule) {
    const roots = candidates(document, rule.root);
    if (roots.length && (mode === 'detail' ? roots.length === 1 : roots.length <= 8)) {
      const items = roots.map(root => capture(root, rule.title, rule.text, rule.link));
      if (items.every(Boolean)) return result('declared', items);
    }
  }
  if (mode === 'detail' && isIndividual) {
    const detail = capture(main, 'h1', null, null);
    if (detail) {
      const snippets = candidates(main, 'p').slice(0, 4)
        .map(node => text(node, 245)).filter(Boolean);
      return result('selected_page', [{ ...detail, text: snippets.join(' ') || null }]);
    }
  }
  return result('needs_navigation', []);
}
