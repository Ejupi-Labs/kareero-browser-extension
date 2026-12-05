import { exactKeys, publicUrl } from './browser-session-wire.mjs';

const uuid = value => typeof value === 'string'
  && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(value);
const path = value => typeof value === 'string' && value.length <= 384
  && /^\/(?:[A-Za-z0-9._~-]+\/)*[A-Za-z0-9._~-]*$/u.test(value)
  && !value.split('/').some(part => part === '.' || part === '..');
const postingKeys = ['id', 'job', 'jobId', 'posting', 'postingId', 'vacancy', 'vacancyId', 'position', 'positionId'];
const selectorSuffix = '(?:[.#][A-Za-z][A-Za-z0-9_-]{0,63})?$';
const rootSelector = new RegExp('^(?:main|article|section|div|ul|ol|li)' + selectorSuffix, 'u');
const titleSelector = new RegExp('^(?:h1|h2|h3|p|span|div|a)' + selectorSuffix, 'u');
const textSelector = new RegExp('^(?:p|span|div|section|article)' + selectorSuffix, 'u');
const linkSelector = new RegExp('^a' + selectorSuffix, 'u');
const match = (kind, selector) => typeof selector === 'string' && kind.test(selector);
const stableClass = /^[a-z][a-z-]{1,23}$/u;
const field = (value, limit) => typeof value === 'string' && value.length > 0 && value.length <= limit
  && value.trim() === value && !/[\p{Cc}\p{Cs}]/u.test(value);

function address(raw) {
  if (typeof raw !== 'string' || raw.length > 1024) return null;
  try {
    const url = new URL(raw);
    return url.protocol === 'https:' && url.href === raw && !url.username && !url.password ? url : null;
  } catch { return null; }
}

export function helloAddress(raw) {
  const url = address(raw);
  if (!url) return null;
  url.search = '';
  url.hash = '';
  return publicUrl(url.href);
}

export function validReaderSource(source) {
  if (!exactKeys(source, ['sourceId', 'revision', 'origin', 'pathPrefix', 'queryRule', 'mode', 'rule'])
      || !uuid(source.sourceId) || !Number.isInteger(source.revision) || source.revision < 1 || source.revision > 0xffffffff
      || typeof source.origin !== 'string' || publicUrl(source.origin + '/')?.origin !== source.origin
      || !path(source.pathPrefix) || !source.pathPrefix.endsWith('/')
      || !['detail', 'list'].includes(source.mode)) return false;
  const query = source.queryRule;
  if (query !== null && (!exactKeys(query, ['path', 'key']) || !path(query.path)
      || !query.path.startsWith(source.pathPrefix) || !postingKeys.includes(query.key))) return false;
  const { rule } = source;
  return rule === null || validRule(rule, source.mode);
}

function validRule(rule, mode) {
  return exactKeys(rule, ['root', 'title', 'text', 'link']) && match(rootSelector, rule.root)
    && match(titleSelector, rule.title) && (rule.text === null || match(textSelector, rule.text))
    && (mode === 'detail' ? rule.link === null : match(linkSelector, rule.link));
}

function offeredRule(rule, mode) {
  return validRule(rule, mode) && rule.root.includes('.')
    && [rule.root, rule.title, rule.text, rule.link].filter(Boolean).every(selector => {
      const [, name] = selector.split('.');
      return !selector.includes('#') && (name === undefined || stableClass.test(name));
    });
}

export function readerAddress(raw, source) {
  const url = address(raw);
  if (!url || raw.includes('#') || url.origin !== source.origin || !url.pathname.startsWith(source.pathPrefix)) return null;
  if (!raw.includes('?')) return url.href;
  const query = source.queryRule;
  if (!query || url.pathname !== query.path) return null;
  const [name, value, ...extras] = url.search.slice(1).split('=');
  return name === query.key && extras.length === 0 && /^(?:0|[1-9][0-9]{0,14})$/u.test(value ?? '') ? url.href : null;
}

export function readerAttachment(frame, raw) {
  const keys = ['type', 'version', 'sessionId', 'goalId', 'source'];
  const offerRules = frame?.offerRules === true;
  if (offerRules) keys.push('offerRules');
  if (!exactKeys(frame, keys) || frame.type !== 'reader_attached'
      || frame.version !== 2 || !uuid(frame.sessionId) || !uuid(frame.goalId) || !validReaderSource(frame.source)
      || !readerAddress(raw, frame.source)) return null;
  return { id: frame.sessionId, goalId: frame.goalId, source: frame.source, offerRules };
}

export function readerCommand(frame, reader) {
  return exactKeys(frame, ['type', 'version', 'sessionId', 'goalId', 'sequence'])
    && frame.type === 'reader_command' && frame.version === 2 && frame.sessionId === reader.id
    && frame.goalId === reader.goalId && frame.sequence === 1;
}

export function retainedAttachment(frame, publicPage) {
  if (!exactKeys(frame, ['type', 'version', 'sessionId', 'goalId', 'url', 'selectionDigest'])
      || frame.type !== 'retained_reader_attached' || frame.version !== 2
      || !uuid(frame.sessionId) || !uuid(frame.goalId) || typeof frame.selectionDigest !== 'string'
      || !/^[0-9a-f]{64}$/u.test(frame.selectionDigest)
      || frame.url !== publicPage || publicUrl(frame.url)?.href !== frame.url) return null;
  return frame;
}

export async function retainedSelectionMatches(attachment, raw) {
  if (!attachment || helloAddress(raw)?.href !== attachment.url) return false;
  const input = new TextEncoder().encode(['kareero-retained-tab-v1', attachment.sessionId, raw].join('\0'));
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', input));
  return Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('') === attachment.selectionDigest;
}

export function retainedCommand(frame, reader) {
  return exactKeys(frame, ['type', 'version', 'sessionId', 'goalId', 'sequence'])
    && frame.type === 'retained_reader_command' && frame.version === 2 && frame.sessionId === reader.sessionId
    && frame.goalId === reader.goalId && frame.sequence === 1;
}

export function retainedResult(raw, reader, location) {
  if (!exactKeys(raw, ['outcome', 'items', 'links']) || !Array.isArray(raw.items)
      || !Array.isArray(raw.links) || raw.links.length !== 0) return null;
  const result = {
    type: 'retained_reader_result', version: 2, sequence: 1, sessionId: reader.sessionId,
    goalId: reader.goalId, url: reader.url, selectionDigest: reader.selectionDigest,
    outcome: 'insufficient_evidence', title: null, excerpt: null,
  };
  if (raw.items.length === 0 && ['needs_navigation', 'insufficient_evidence'].includes(raw.outcome)) {
    return { ...result, outcome: raw.outcome };
  }
  const [item, extra] = raw.items;
  if (raw.outcome !== 'selected_page' || extra || !exactKeys(item, ['url', 'title', 'text']) || item.url !== location
      || !field(item.title, 200) || (item.text !== null && !field(item.text, 1000))) return null;
  const { search, hash } = new URL(location);
  if (item.text === null || [search, hash].some(part => part && (item.title.includes(part) || item.text.includes(part)))) {
    return result;
  }
  return { ...result, outcome: 'selected_page', title: item.title, excerpt: item.text };
}

function scopeLinks(raw, source) {
  if (!Array.isArray(raw) || raw.length > 16) return null;
  const links = new Map();
  for (const candidate of raw) {
    if (!exactKeys(candidate, ['url', 'label']) || !field(candidate.label, 150)) return null;
    const url = readerAddress(candidate.url, source);
    if (url && !links.has(url)) links.set(url, { url, label: candidate.label });
  }
  return [...links.values()].slice(0, 8);
}

function scopeOptions(raw, source, observedUrl) {
  if (!Array.isArray(raw) || raw.length > 4) return [];
  const options = [];
  const encodedRules = new Set();
  for (const option of raw) {
    if (!exactKeys(option, ['rule', 'items']) || !offeredRule(option.rule, source.mode)
        || !Array.isArray(option.items)
        || (source.mode === 'detail' ? option.items.length !== 1 : option.items.length < 2 || option.items.length > 4)) continue;
    const items = new Map();
    for (const item of option.items) {
      if (!exactKeys(item, ['url', 'title']) || !field(item.title, 200)) break;
      const url = readerAddress(item.url, source);
      if (!url || items.has(url) || ((source.mode === 'detail') !== (url === observedUrl))) break;
      items.set(url, { url, title: item.title });
    }
    if (items.size !== option.items.length) continue;
    const rule = option.rule;
    const key = JSON.stringify([rule.root, rule.title, rule.text, rule.link]);
    if (!encodedRules.has(key)) {
      encodedRules.add(key);
      const candidate = { rule, items: [...items.values()] };
      if (new TextEncoder().encode(JSON.stringify([...options, candidate])).length <= 4800) options.push(candidate);
    }
  }
  return options;
}

export function readerResult(raw, reader, location) {
  const { source } = reader;
  const url = readerAddress(location, source);
  const keys = ['outcome', 'items', 'links'];
  if (reader.offerRules) keys.push('ruleOptions');
  if (!url || !exactKeys(raw, keys) || !Array.isArray(raw.items) || raw.items.length > 8) return null;
  const links = scopeLinks(raw.links, source);
  if (!links) return null;
  const observation = { version: 2, type: 'reader_result', sessionId: reader.id, goalId: reader.goalId,
    sequence: 1, sourceId: source.sourceId, sourceRevision: source.revision, url, mode: source.mode,
    outcome: raw.outcome, observedAt: new Date().toISOString(), items: [], links: links.filter(link => link.url !== url) };
  if (reader.offerRules) observation.ruleOptions = scopeOptions(raw.ruleOptions, source, url);
  if (raw.outcome === 'needs_navigation') return raw.items.length === 0 ? observation : null;
  if (!['declared', 'selected_page'].includes(raw.outcome) || !raw.items.length
      || (raw.outcome === 'declared' && source.rule === null)
      || (source.mode === 'detail' && raw.items.length !== 1)
      || (raw.outcome === 'selected_page' && source.mode !== 'detail')) return null;
  const items = new Map();
  for (const item of raw.items) {
    if (!exactKeys(item, ['url', 'title', 'text']) || !field(item.title, 200)
        || (item.text !== null && !field(item.text, source.mode === 'detail' ? 1000 : 280))) return null;
    const target = readerAddress(item.url, source);
    if (source.mode === 'detail' && target !== url) return null;
    if (!target || items.has(target) || (source.mode === 'list' && target === url)) {
      return source.mode === 'list' ? { ...observation, outcome: 'needs_navigation' } : null;
    }
    items.set(target, { url: target, title: item.title, text: item.text });
  }
  return { ...observation, items: [...items.values()] };
}
