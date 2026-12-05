import { leverApplicationId } from './browser-lever-receipt.mjs';
import { hostedApplicationRoute } from './browser-hosted-application.mjs';
import { exactKeys } from './browser-session-wire.mjs';

const uuid = value => typeof value === 'string'
  && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/u.test(value);
const digest = value => typeof value === 'string' && /^[a-f0-9]{64}$/u.test(value);
const revision = value => Number.isInteger(value) && value >= 1 && value <= 0xffffffff;
const liveUntil = (deadline, maximum) => Number.isSafeInteger(deadline) && deadline > Date.now()
  && deadline - Date.now() <= maximum;

export function portalAttachment(frame) {
  const keys = ['version', 'type', 'sessionId', 'grantRevision', 'expiresAt', 'purpose', 'selectionDigest'];
  if (!exactKeys(frame, keys) || frame.version !== 1 || frame.type !== 'portal_attached'
      || !uuid(frame.sessionId) || !revision(frame.grantRevision) || !liveUntil(frame.expiresAt, 90_000)
      || frame.purpose !== 'hosted_application' || !digest(frame.selectionDigest)) return null;
  return { id: frame.sessionId, revision: frame.grantRevision, until: frame.expiresAt, next: 1, hosted: frame.selectionDigest };
}

export async function hostedSelectionMatches(portal, url) {
  const full = new TextEncoder().encode(['kareero-reviewed-application-tab-v1', portal.id, url].join('\0'));
  const hash = await crypto.subtle.digest('SHA-256', full);
  const witnessed = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
  return portal.hosted === witnessed;
}

export function portalCommand(frame, portal, url, origin) {
  if (portal.finished || frame?.sessionId !== portal.id || frame.grantRevision !== portal.revision || frame.seq !== portal.next
      || !revision(frame.seq) || !uuid(frame.actionId)) return null;
  const validDeadline = value => liveUntil(value, 30_000) && value <= portal.until;
  if (!exactKeys(frame, ['version', 'type', 'sessionId', 'grantRevision', 'seq', 'actionId', 'deadline', 'action'])
      || frame.version !== 1 || frame.type !== 'portal_command' || !validDeadline(frame.deadline)) return null;
  const { action } = frame;
  const validRoute = route => route?.pageUrl === url && hostedApplicationRoute(route)?.origin === origin;
  const accept = () => ({ deadline: frame.deadline, action });
  if (action?.kind === 'file_begin'
      && exactKeys(action, ['kind', 'transferId', 'route', 'controlId', 'witness', 'file'])
      && uuid(action.transferId) && uuid(action.witness) && validRoute(action.route)) return accept();
  if (action?.kind === 'file_chunk' && exactKeys(action, ['kind', 'transferId', 'offset', 'data'])
      && uuid(action.transferId) && Number.isInteger(action.offset) && action.offset >= 0
      && action.offset < 1_048_576 && typeof action.data === 'string'
      && action.data.length > 0 && action.data.length <= 5464) return accept();
  if (action?.kind === 'file_finish' && exactKeys(action, ['kind', 'transferId'])
      && uuid(action.transferId)) return accept();
  if (action?.kind !== 'form' || !validRoute(action.route)) return null;
  if (!exactKeys(action, ['kind', 'route', 'command'])) return null;
  const command = action.command;
  if (command?.kind === 'inspect_application') return exactKeys(command, ['kind']) ? accept() : null;
  if (command?.kind === 'check_application') return exactKeys(command, ['kind', 'witness', 'formDigest'])
    && uuid(command.witness) && digest(command.formDigest) ? accept() : null;
  if (command?.kind === 'place') return exactKeys(command, ['kind', 'controlId', 'witness', 'value'])
    && uuid(command.witness) ? accept() : null;
  if (command?.kind === 'submit') return exactKeys(command, ['kind', 'controlId', 'witness', 'approved'])
    && uuid(command.witness) && Array.isArray(command.approved) && command.approved.length < 12 ? accept() : null;
  return null;
}

export function checkedPortalReply(frame, portal, result) {
  if (!result || typeof result.outcome !== 'string') return null;
  const kind = frame.action?.kind;
  if (kind === 'form' && ['inspect_application', 'check_application'].includes(frame.action.command?.kind)
      && !checkedApplicationInspection(frame.action, result)) return null;
  if (kind === 'form' && ['place', 'submit'].includes(frame.action.command?.kind)) {
    const success = frame.action.command.kind === 'place' ? ['placement_attempted'] : [];
    if (frame.action.command.kind === 'submit' && result.outcome === 'confirmed') {
      if (!exactKeys(result, ['outcome', 'evidenceKind', 'providerReference'])
          || result.evidenceKind !== 'lever_application_redirect' || !leverApplicationId(result.providerReference)) return null;
    } else if (!exactKeys(result, ['outcome'])
        || ![...success, 'stale', 'unsupported', 'awaiting_person', 'uncertain', 'busy'].includes(result.outcome)) return null;
  }
  if (['file_begin', 'file_chunk', 'file_finish'].includes(kind)) {
    const success = { file_begin: 'transfer_started', file_chunk: 'chunk_received', file_finish: 'placement_attempted' };
    if (kind === 'file_chunk' && result.outcome === success[kind]) {
      if (!exactKeys(result, ['outcome', 'bytes']) || !Number.isInteger(result.bytes)
          || result.bytes <= frame.action.offset || result.bytes > 1_048_576) return null;
    } else if (!exactKeys(result, ['outcome'])
        || ![success[kind], 'stale', 'unsupported', 'awaiting_person', 'uncertain', 'busy'].includes(result.outcome)) {
      return null;
    }
  }
  return { version: 1, type: 'portal_result', sessionId: portal.id, grantRevision: portal.revision,
    seq: frame.seq, actionId: frame.actionId, result };
}

function checkedApplicationInspection({ route, command }, result) {
  if (result.outcome !== 'observed') {
    return exactKeys(result, ['outcome']) && ['unsupported', 'stale', 'awaiting_person', 'busy', 'uncertain'].includes(result.outcome);
  }
  if (!exactKeys(result, ['outcome', 'witness', 'formDigest', 'destination', 'controls']) || !uuid(result.witness)
      || !digest(result.formDigest) || (command.kind === 'check_application'
        && (result.witness !== command.witness || result.formDigest !== command.formDigest))
      || result.destination !== route.destination || !Array.isArray(result.controls) || result.controls.length > 12) return false;
  return result.controls.filter(control => control?.kind === 'activate').length === 1
    && result.controls.some(control => control?.kind === 'email') && result.controls.some(control => control?.kind === 'file')
    && result.controls.every((control, index) => {
      if (!exactKeys(control, ['id', 'kind', 'label', 'required', 'acceptedMediaTypes']) || control.id !== 'field-' + (index + 1)
          || !['text', 'email', 'tel', 'url', 'textarea', 'file', 'activate'].includes(control.kind)
          || typeof control.label !== 'string' || !control.label || control.label.length > 150
          || /[\p{Cc}\p{Cs}]/u.test(control.label) || typeof control.required !== 'boolean'
          || !Array.isArray(control.acceptedMediaTypes)) return false;
      const types = control.acceptedMediaTypes;
      return control.kind === 'file' ? types.length > 0 && types.length <= 2 && new Set(types).size === types.length
        && types.every(type => ['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'].includes(type))
        : types.length === 0;
    });
}
