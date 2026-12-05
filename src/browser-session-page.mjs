// Runs in the isolated world of the exact document witnessed by Chrome.
export function applyBrowserAction(expected, action) {
  if (location.href !== expected || document.visibilityState !== 'visible') return { outcome: 'stale' };
  const rendered = element => {
    if (!element || element.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
    }
    const box = element.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  if (action.kind === 'navigate') {
    const links = [...document.querySelectorAll('a[href]')].filter(link =>
      link.href === action.url && (!link.target || link.target === '_self')
      && !link.hasAttribute('download') && rendered(link));
    if (links.length !== 1) return { outcome: 'unsupported' };
    const [link] = links;
    const box = link.getBoundingClientRect();
    if (box.left < 0 || box.top < 0 || box.right > innerWidth || box.bottom > innerHeight
        || !link.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2))) {
      return { outcome: 'unsupported' };
    }
    return { outcome: 'ready' };
  }

  const roots = [...document.querySelectorAll('[itemscope][itemtype="https://schema.org/JobPosting"]')]
    .filter(rendered);
  if (!roots.length || roots.length > 128) return { outcome: 'unsupported' };
  const origin = location.origin;
  const observedAt = new Date().toISOString();
  const listings = [];
  for (const root of roots.slice(0, action.limit)) {
    const headings = [...root.querySelectorAll('h1,h2,h3')].filter(rendered);
    if (headings.length !== 1) return { outcome: 'unsupported' };
    const heading = headings[0];
    const title = heading.innerText.replace(/\s+/gu, ' ').trim();
    if (!title || title.length > 200 || /[\p{Cc}\p{Cs}]/u.test(title)) return { outcome: 'unsupported' };
    const detail = [...root.querySelectorAll('a[itemprop="url"][href]')].filter(rendered);
    const raw = detail.length === 1 ? detail[0].href
      : roots.length === 1 && detail.length === 0 && heading.tagName === 'H1' ? expected : null;
    if (!raw || raw.length > 1024 || /[?#]/u.test(raw)) return { outcome: 'unsupported' };
    const url = new URL(raw);
    if (url.protocol !== 'https:' || url.origin !== origin || url.username || url.password) return { outcome: 'unsupported' };
    if (!listings.some(item => item.url === url.href)) listings.push({ url: url.href, title, observedAt });
    else return { outcome: 'unsupported' };
  }
  return { outcome: roots.length > action.limit ? 'partial' : 'ok', listings };
}
