export function hostedApplicationRoute(route) {
  if (!route || typeof route !== 'object' || Object.keys(route).length !== 4
      || route.adapter !== 'lever_hosted' || typeof route.title !== 'string'
      || route.title.length === 0 || route.title.length > 200 || route.title.trim() !== route.title
      || /[\p{Cc}\p{Cs}]/u.test(route.title)) return null;

  function parse(raw) {
    if (typeof raw !== 'string' || raw.length > 1024) return null;
    try {
      const url = new URL(raw);
      if (url.protocol !== 'https:' || url.href !== raw || url.username || url.password || url.port
          || !['jobs.lever.co', 'jobs.eu.lever.co'].includes(url.hostname)
          || !/^\/[a-z0-9][a-z0-9-]{0,127}\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\/apply$/iu.test(url.pathname)) return null;
      return url;
    } catch { return null; }
  }

  const page = parse(route.pageUrl);
  const post = parse(route.destination);
  if (!page || !post || page.origin !== post.origin || page.pathname !== post.pathname
      || post.hash || (post.search && post.search !== page.search)) return null;
  return { origin: page.origin, path: page.pathname };
}
