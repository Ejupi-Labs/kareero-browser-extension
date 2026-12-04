export const HOST_NAME = 'com.ejupilabs.kareero.browser_session';
export const LISTING_LIMIT = 8;
export const FRAME_LIMIT = 16384;

export const isChallenge = value => typeof value === 'string'
  && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(value);

export function exactKeys(record, fields) {
  return !!record && typeof record === 'object' && !Array.isArray(record)
    && Object.keys(record).length === fields.length && fields.every(field => Object.hasOwn(record, field));
}

export function publicUrl(raw) {
  if (typeof raw !== 'string' || raw.length > 1024 || /[?#]/u.test(raw)) return null;
  try {
    const url = new URL(raw);
    return url.protocol === 'https:' && url.href === raw && !url.username && !url.password ? url : null;
  } catch {
    return null;
  }
}

export function readCommand(frame, sequence, origin) {
  if (!exactKeys(frame, ['version', 'type', 'sequence', 'action']) || frame.version !== 1
      || frame.type !== 'command' || frame.sequence !== sequence || sequence > 2) return null;
  const { action } = frame;
  if (exactKeys(action, ['kind', 'limit']) && action.kind === 'observe'
      && Number.isInteger(action.limit) && action.limit >= 1 && action.limit <= LISTING_LIMIT) return action;
  if (sequence === 1 && exactKeys(action, ['kind', 'url']) && action.kind === 'navigate'
      && publicUrl(action.url)?.origin === origin) return action;
  return null;
}
