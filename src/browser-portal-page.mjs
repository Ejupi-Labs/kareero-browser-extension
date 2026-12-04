export function createPortalFormEvaluator() {
  const session = { observation: null, busy: false };
  return (route, command) => evaluatePortalForm(session, route, command);
}

async function evaluatePortalForm(session, route, command) {
  if (session.busy) return { outcome: 'busy' };
  const MAX_FIELD_LENGTH = 2_000;
  const MAX_FILE_BYTES = 1_048_576;
  const mediaTypes = ['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'];
  const unsupported = { outcome: 'unsupported' };
  const stale = { outcome: 'stale' };
  const uncertain = { outcome: 'uncertain' };
  const exact = (object, fields) => object && Object.getPrototypeOf(object) === Object.prototype
    && Object.keys(object).length === fields.length && fields.every(field => Object.hasOwn(object, field));
  const text = (value, limit) => typeof value === 'string' && value.length > 0 && value.length <= limit
    && !/[\p{Cc}\p{Cs}]/u.test(value);
  const id = value => typeof value === 'string' && /^[a-zA-Z][a-zA-Z0-9_-]{0,63}$/u.test(value);
  const canonical = value => {
    if (!text(value, 1_024) || /[?#]/u.test(value)) return null;
    const url = new URL(value);
    return url.protocol === 'https:' && url.href === value && !url.username && !url.password ? url : null;
  };

  function unique(elementId) {
    const nodes = document.querySelectorAll(`#${elementId}`);
    return nodes.length === 1 ? nodes[0] : null;
  }

  function rendered(element) {
    if (!element?.isConnected || element.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
    }
    const box = element.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  }

  function reachable(element) {
    const box = element.getBoundingClientRect();
    return document.hasFocus() && box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight
      && element.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
  }

  function readForm() {
    if (window !== window.top || document.visibilityState !== 'visible' || location.href !== route.pageUrl) return stale;
    const context = unique(route.context.id);
    const form = unique(route.formId);
    if (!rendered(context) || context.innerText.trim() !== route.context.text || !rendered(form)
        || form.tagName !== 'FORM') return unsupported;
    const controls = Array.from(form.elements);
    if (route.checkpoints.some(marker => Array.from(document.querySelectorAll(`#${marker}`)).some(rendered)) || controls.some(control =>
      control.tagName === 'INPUT' && (control.type === 'password'
        || /(?:^|\s)one-time-code(?:\s|$)/iu.test(control.autocomplete)))) return { outcome: 'awaiting_person' };
    if (form.getAttribute('action') === null || form.action !== route.destination || form.method !== 'post'
        || !['', '_self'].includes(form.target) || form.noValidate || controls.length !== route.controls.length) {
      return unsupported;
    }
    const expectedEncoding = route.controls.some(control => control.kind === 'file')
      ? 'multipart/form-data' : 'application/x-www-form-urlencoded';
    if (form.enctype !== expectedEncoding) return unsupported;
    const bound = [];
    for (const rule of route.controls) {
      const control = unique(rule.id);
      if (!controls.includes(control) || control.form !== form || control.name !== rule.name || !rendered(control)
          || control.matches(':disabled, [aria-disabled="true"]')) return unsupported;
      if (rule.kind === 'activate') {
        if (control.tagName !== 'BUTTON' || control.type !== 'submit' || control.innerText.trim() !== rule.label
            || (control.getAttribute('value') ?? '') !== rule.submitValue
            || control.matches('[formaction], [formmethod], [formenctype], [formtarget], [formnovalidate]')) return unsupported;
        bound.push({ rule, control, label: null });
      } else {
        const [label, extra] = Array.from(control.labels ?? []);
        if (control.tagName !== 'INPUT' || control.type !== rule.kind || control.readOnly || extra
            || !rendered(label) || label.innerText.trim() !== rule.label) return unsupported;
        if (rule.kind === 'file' && (control.multiple || control.accept !== rule.mediaType)) return unsupported;
        bound.push({ rule, control, label });
      }
    }
    return { outcome: 'observed', adapter: JSON.stringify(route), form, context, bound };
  }

  function sameForm(previous, current) {
    return current.outcome === 'observed' && current.adapter === previous.adapter
      && current.form === previous.form && current.context === previous.context
      && current.bound.every((entry, index) => entry.control === previous.bound[index].control
        && entry.label === previous.bound[index].label);
  }

  const digest = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  const fileIdentity = (file, mediaType) => exact(file, ['name', 'mediaType', 'size', 'sha256'])
    && text(file.name, 120) && !/[<>:"/\\|?*]/u.test(file.name) && file.mediaType === mediaType
    && Number.isInteger(file.size) && file.size > 0 && file.size <= MAX_FILE_BYTES
    && typeof file.sha256 === 'string' && /^[a-f0-9]{64}$/u.test(file.sha256);
  const matchFile = (file, expected) => file?.name === expected.name && file.type === expected.mediaType
    && file.size === expected.size;
  const value = input => input === '' || text(input, MAX_FIELD_LENGTH);
  let attempted = false;

  session.busy = true;
  try {
    if (!exact(route, ['pageUrl', 'destination', 'formId', 'intent', 'context', 'controls', 'checkpoints'])
        || !canonical(route.pageUrl) || canonical(route.destination)?.origin !== canonical(route.pageUrl).origin
        || !id(route.formId) || !['register', 'submit'].includes(route.intent)
        || !exact(route.context, ['id', 'text']) || !id(route.context.id) || !text(route.context.text, 200)
        || !Array.isArray(route.controls) || route.controls.length > 12
        || !Array.isArray(route.checkpoints) || route.checkpoints.length > 8 || !route.checkpoints.every(id)) return unsupported;
    for (const rule of route.controls) {
      const fields = ['id', 'name', 'label', 'kind'];
      if (rule?.kind === 'file') fields.push('mediaType');
      if (rule?.kind === 'activate') fields.push('submitValue');
      if (!exact(rule, fields) || !['text', 'email', 'file', 'activate'].includes(rule.kind)
          || !id(rule.id) || !id(rule.name) || !text(rule.label, 150)
          || (rule.kind === 'file' && !mediaTypes.includes(rule.mediaType))
          || (rule.kind === 'activate' && rule.submitValue !== '' && !text(rule.submitValue, 150))) return unsupported;
    }
    const ids = [route.formId, route.context.id, ...route.checkpoints, ...route.controls.map(rule => rule.id)];
    if (new Set(ids).size !== ids.length || new Set(route.controls.map(rule => rule.name)).size !== route.controls.length
        || route.controls.filter(rule => rule.kind === 'activate').length !== 1) return unsupported;

    const initial = readForm();
    if (initial.outcome !== 'observed') {
      session.observation = null;
      return initial;
    }
    if (exact(command, ['kind']) && command.kind === 'inspect') {
      const witness = crypto.randomUUID();
      session.observation = { witness, form: initial };
      return { outcome: 'observed', witness, destination: route.destination, intent: route.intent,
        context: route.context.text, controls: route.controls };
    }
    if (!session.observation || command?.witness !== session.observation.witness) return stale;
    if (!sameForm(session.observation.form, initial)) {
      session.observation = null;
      return stale;
    }
    const target = initial.bound.find(({ rule }) => rule.id === command.controlId);
    if (!target || !reachable(target.control)) return unsupported;
    const { control, rule } = target;
    let placedFile;
    const placementStillBound = () => sameForm(initial, readForm()) && reachable(control) && (placedFile
      ? control.files.length === 1 && control.files[0] === placedFile
      : control.value === command.value);

    if (command.kind === 'place' && exact(command, ['kind', 'controlId', 'witness', 'value'])
        && ['text', 'email'].includes(rule.kind) && value(command.value)) {
      attempted = true;
      control.value = command.value;
      if (control.value !== command.value) {
        session.observation = null;
        return uncertain;
      }
    } else if (command.kind === 'upload' && exact(command, ['kind', 'controlId', 'witness', 'file', 'bytes'])
        && rule.kind === 'file' && fileIdentity(command.file, rule.mediaType) && control.files.length === 0
        && Array.isArray(command.bytes) && command.bytes.length === command.file.size) {
      for (const byte of command.bytes) if (!Number.isInteger(byte) || byte < 0 || byte > 255) return unsupported;
      const bytes = Uint8Array.from(command.bytes);
      if (await digest(bytes) !== command.file.sha256) return unsupported;
      const transfer = new DataTransfer();
      const file = new File([bytes], command.file.name, { type: command.file.mediaType });
      transfer.items.add(file);
      if (!sameForm(initial, readForm()) || !reachable(control) || control.files.length !== 0) return stale;
      attempted = true;
      control.files = transfer.files;
      placedFile = file;
      if (control.files.length !== 1 || control.files[0] !== file) {
        session.observation = null;
        return uncertain;
      }
    } else if (command.kind === route.intent && exact(command, ['kind', 'controlId', 'witness', 'approved'])
        && rule.kind === 'activate' && Array.isArray(command.approved)) {
      const others = initial.bound.filter(entry => entry !== target);
      if (command.approved.length !== others.length) return unsupported;
      const approvals = [];
      for (const [index, entry] of others.entries()) {
        const approval = command.approved[index];
        if (entry.rule.kind !== 'file') {
          if (!exact(approval, ['controlId', 'value']) || approval.controlId !== entry.rule.id || !value(approval.value)) {
            return unsupported;
          }
          approvals.push({ ...entry, approval });
          continue;
        }
        if (!exact(approval, ['controlId', 'file']) || approval.controlId !== entry.rule.id) return unsupported;
        const currentFiles = entry.control.files;
        const file = currentFiles[0];
        if (approval.file === null) {
          if (currentFiles.length !== 0) return stale;
        } else if (currentFiles.length !== 1 || !fileIdentity(approval.file, entry.rule.mediaType)
            || !matchFile(file, approval.file) || await digest(await file.arrayBuffer()) !== approval.file.sha256) return stale;
        approvals.push({ ...entry, approval, file });
      }
      if (!sameForm(initial, readForm()) || !reachable(control) || approvals.some(entry => entry.rule.kind === 'file'
        ? entry.control.files.length !== (entry.file ? 1 : 0) || entry.control.files[0] !== entry.file
        : entry.control.value !== entry.approval.value)) return stale;
      session.observation = null;
      attempted = true;
      control.click();
      return uncertain;
    } else {
      return unsupported;
    }

    control.dispatchEvent(new Event('input', { bubbles: true }));
    if (!placementStillBound()) {
      session.observation = null;
      return uncertain;
    }
    control.dispatchEvent(new Event('change', { bubbles: true }));
    if (!placementStillBound()) {
      session.observation = null;
      return uncertain;
    }
    return { outcome: 'placement_attempted' };
  } catch {
    session.observation = null;
    return attempted ? uncertain : unsupported;
  } finally {
    session.busy = false;
  }
}
