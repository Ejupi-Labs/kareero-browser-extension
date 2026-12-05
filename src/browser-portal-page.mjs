import { hostedApplicationRoute } from './browser-hosted-application.mjs';

export function createPortalFormEvaluator() {
  const session = { observation: null, busy: false, activated: false };
  return (route, command, authorized = () => true, activate) => evaluatePortalForm(session, route, command, authorized, activate);
}

async function evaluatePortalForm(session, route, command, authorized, activate) {
  if (session.busy) return { outcome: 'busy' };
  if (!authorized()) return { outcome: 'stale' };
  if (!hostedApplicationRoute(route)) return { outcome: 'unsupported' };
  if (session.activated) return { outcome: 'stale' };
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
  function rendered(element) {
    if (!element?.isConnected || element.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0
          || style.contentVisibility === 'hidden') return false;
    }
    const box = element.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  }

  function reachable(element) {
    const box = element.getBoundingClientRect();
    return document.hasFocus() && box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight
      && element.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
  }

  function acceptsFile(accept, mediaType) {
    if (typeof accept !== 'string' || accept.length > 256) return false;
    if (accept.trim() === '') return mediaTypes.includes(mediaType);
    const extension = mediaType === 'application/pdf' ? '.pdf' : '.docx';
    return accept.split(',').some(entry => [mediaType, extension].includes(entry.trim().toLowerCase()));
  }

  function readHostedForm() {
    const challenges = document.querySelectorAll('input[type="password"], input[autocomplete~="one-time-code" i], iframe[title*="captcha" i], iframe[src*="hcaptcha.com" i], iframe[src*="recaptcha" i]');
    if (challenges.length > 32 || Array.from(challenges).some(rendered)) return { outcome: 'awaiting_person' };

    const headings = document.querySelectorAll('h1, h2, [role="heading"]');
    const forms = document.querySelectorAll('form');
    if (headings.length > 64 || forms.length > 24) return unsupported;
    const labelText = element => element.innerText.trim().replace(/\s+/gu, ' ');
    const titles = Array.from(headings).filter(node => rendered(node) && labelText(node) === route.title);
    const candidates = Array.from(forms).filter(form => rendered(form) && form.getAttribute('action') !== null
      && form.action === route.destination);
    if (titles.length !== 1 || candidates.length !== 1) return unsupported;
    const [context] = titles;
    const [form] = candidates;
    if (form.contains(context) || form.method !== 'post' || !['', '_self'].includes(form.target)
        || form.noValidate || form.enctype !== 'multipart/form-data' || form.elements.length > 12) return unsupported;

    const bound = [];
    const names = new Set();
    for (const control of form.elements) {
      if (control.form !== form || !form.contains(control) || !rendered(control)
          || control.matches(':disabled, [aria-disabled="true"]') || control.readOnly) return unsupported;
      const key = 'field-' + (bound.length + 1);
      const name = control.name;
      if (typeof name !== 'string' || name.length > 120 || /\p{C}/u.test(name)
          || (name && names.has(name))) return unsupported;
      if (name) names.add(name);

      if (control.tagName === 'BUTTON' && control.type === 'submit') {
        const label = labelText(control);
        const submitValue = control.getAttribute('value') ?? '';
        if (!text(label, 150) || (submitValue !== '' && !text(submitValue, 150))
            || control.matches('[formaction], [formmethod], [formenctype], [formtarget], [formnovalidate]')) return unsupported;
        bound.push({ rule: { id: key, name, kind: 'activate', label, submitValue }, control, label: null, required: false });
        continue;
      }

      const kind = control.tagName === 'TEXTAREA' ? 'textarea' : control.tagName === 'INPUT' ? control.type : '';
      const [label, extra] = Array.from(control.labels ?? []);
      if (!name || extra || !rendered(label)) return unsupported;
      const labelValue = labelText(label);
      if (!text(labelValue, 150)) return unsupported;
      if (['select-one', 'select-multiple', 'checkbox', 'radio'].includes(control.type)) return { outcome: 'awaiting_person' };
      if (!textControls.includes(kind) && kind !== 'file') return unsupported;
      if (kind === 'file' && (control.multiple || !mediaTypes.some(type => acceptsFile(control.accept, type)))) return unsupported;
      // Preserve the actual constraint attributes. A change invalidates this exact review.
      const constraints = ['minlength', 'maxlength', 'pattern', 'autocomplete'].map(attribute => control.getAttribute(attribute));
      bound.push({ rule: { id: key, name, kind, label: labelValue }, control, label,
        accept: kind === 'file' ? control.accept : undefined, required: control.required === true, constraints });
    }
    const kinds = bound.map(entry => entry.rule.kind);
    if (kinds.filter(kind => kind === 'activate').length !== 1 || !kinds.includes('email') || !kinds.includes('file')) return unsupported;
    const adapter = JSON.stringify([route.adapter, route.pageUrl, route.destination, route.title,
      bound.map(entry => [entry.rule, entry.constraints])]);
    return { outcome: 'observed', adapter, form, context, bound };
  }

  function readForm() {
    if (window !== window.top || document.visibilityState !== 'visible' || location.href !== route.pageUrl) return stale;
    return readHostedForm();
  }

  function sameForm(previous, current) {
    return current.outcome === 'observed' && current.adapter === previous.adapter
      && current.form === previous.form && current.context === previous.context
      && current.bound.every((entry, index) => entry.control === previous.bound[index].control
        && entry.label === previous.bound[index].label && entry.accept === previous.bound[index].accept
        && entry.required === previous.bound[index].required);
  }

  const digest = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  const fileIdentity = (file, accepts) => exact(file, ['name', 'mediaType', 'size', 'sha256'])
    && text(file.name, 120) && !/[<>:"/\\|?*]/u.test(file.name) && accepts(file.mediaType)
    && Number.isInteger(file.size) && file.size > 0 && file.size <= MAX_FILE_BYTES
    && typeof file.sha256 === 'string' && /^[a-f0-9]{64}$/u.test(file.sha256);
  const matchFile = (file, expected) => file?.name === expected.name && file.type === expected.mediaType
    && file.size === expected.size;
  const value = (input, kind) => input === '' || text(input, MAX_FIELD_LENGTH)
    || (kind === 'textarea' && typeof input === 'string' && input.length <= MAX_FIELD_LENGTH
      && !/[\p{Cc}\p{Cs}]/u.test(input.replaceAll('\n', '')));
  const accepts = entry => mediaType => mediaTypes.includes(mediaType) && acceptsFile(entry.accept, mediaType);
  const textControls = ['text', 'email', 'tel', 'url', 'textarea'];
  let attempted = false;

  session.busy = true;
  try {
    const initial = readForm();
    if (initial.outcome !== 'observed') {
      session.observation = null;
      return initial;
    }
    const inspectApplication = exact(command, ['kind']) && command.kind === 'inspect_application';
    const checkApplication = exact(command, ['kind', 'witness', 'formDigest']) && command.kind === 'check_application';
    if (inspectApplication || checkApplication) {
      const previous = session.observation;
      if (checkApplication) {
        if (!previous?.formDigest || previous.witness !== command.witness || previous.formDigest !== command.formDigest) return stale;
        if (!sameForm(previous.form, initial)) {
          session.observation = null;
          return stale;
        }
      }
      const controls = initial.bound.map(({ rule, required, accept }) => ({
        id: rule.id, kind: rule.kind, label: rule.label, required,
        acceptedMediaTypes: rule.kind === 'file' ? mediaTypes.filter(type => acceptsFile(accept, type)) : [],
      }));
      if (checkApplication) return { outcome: 'observed', witness: previous.witness,
        formDigest: previous.formDigest, destination: route.destination, controls };
      const fields = controls.map((control, index) => {
        const { name, submitValue } = initial.bound[index].rule;
        return [control.id, name, control.kind, control.label, control.required, control.acceptedMediaTypes, submitValue ?? null];
      });
      const source = [initial.adapter, fields];
      const formDigest = await digest(new TextEncoder().encode('kareero-reviewed-application-form-v1\0' + JSON.stringify(source)));
      if (!authorized() || !sameForm(initial, readForm())) {
        session.observation = null;
        return stale;
      }
      const witness = crypto.randomUUID();
      session.observation = { witness, form: initial, formDigest };
      return { outcome: 'observed', witness, formDigest, destination: route.destination, controls };
    }
    if (!session.observation || command?.witness !== session.observation.witness) return stale;
    if (!sameForm(session.observation.form, initial)) {
      session.observation = null;
      return stale;
    }
    const target = initial.bound.find(({ rule }) => rule.id === command.controlId);
    if (!target) return unsupported;
    if (!reachable(target.control) && authorized()) {
      target.control.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
      if (!authorized() || !sameForm(initial, readForm())) return stale;
    }
    if (!reachable(target.control)) return unsupported;
    const { control, rule } = target;
    let placedFile;
    const placementStillBound = () => sameForm(initial, readForm()) && reachable(control) && (placedFile
      ? control.files.length === 1 && control.files[0] === placedFile
      : control.value === command.value);

    if (command.kind === 'place' && exact(command, ['kind', 'controlId', 'witness', 'value'])
        && textControls.includes(rule.kind) && value(command.value, rule.kind)) {
      if (!authorized()) return stale;
      attempted = true;
      control.value = command.value;
      if (control.value !== command.value) {
        session.observation = null;
        return uncertain;
      }
    } else if (command.kind === 'upload_probe'
        && exact(command, ['kind', 'controlId', 'witness', 'file'])
        && rule.kind === 'file' && fileIdentity(command.file, accepts(target))
        && control.files.length === 0 && authorized()) {
      return { outcome: 'ready' };
    } else if (command.kind === 'upload_transfer'
        && exact(command, ['kind', 'controlId', 'witness', 'file', 'bytes'])
        && rule.kind === 'file' && fileIdentity(command.file, accepts(target)) && control.files.length === 0) {
      const { bytes: incoming } = command;
      if (!(incoming instanceof Uint8Array) || incoming.length !== command.file.size) return unsupported;
      const bytes = incoming;
      if (await digest(bytes) !== command.file.sha256) return unsupported;
      const transfer = new DataTransfer();
      const file = new File([bytes], command.file.name, { type: command.file.mediaType });
      transfer.items.add(file);
      if (!sameForm(initial, readForm()) || !reachable(control) || control.files.length !== 0 || !authorized()) return stale;
      attempted = true;
      control.files = transfer.files;
      placedFile = file;
      if (control.files.length !== 1 || control.files[0] !== file) {
        session.observation = null;
        return uncertain;
      }
    } else if (command.kind === 'submit' && exact(command, ['kind', 'controlId', 'witness', 'approved'])
        && rule.kind === 'activate' && Array.isArray(command.approved)) {
      const others = initial.bound.filter(entry => entry !== target);
      if (command.approved.length !== others.length) return unsupported;
      const approvals = [];
      for (const [index, entry] of others.entries()) {
        const approval = command.approved[index];
        if (entry.rule.kind !== 'file') {
          if (!exact(approval, ['controlId', 'value']) || approval.controlId !== entry.rule.id || !value(approval.value, entry.rule.kind)) {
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
        } else if (currentFiles.length !== 1 || !fileIdentity(approval.file, accepts(entry))
            || !matchFile(file, approval.file) || await digest(await file.arrayBuffer()) !== approval.file.sha256) return stale;
        approvals.push({ ...entry, approval, file });
      }
      if (!sameForm(initial, readForm()) || !reachable(control) || approvals.some(entry => entry.rule.kind === 'file'
        ? entry.control.files.length !== (entry.file ? 1 : 0) || entry.control.files[0] !== entry.file
        : entry.control.value !== entry.approval.value) || !authorized()) return stale;
      if (approvals.some(entry => entry.control.validity?.valid !== true)) return unsupported;
      session.observation = null;
      session.activated = true;
      attempted = true;
      if (activate) {
        const nav = globalThis.navigation;
        if (typeof nav?.addEventListener === 'function') {
          const form = initial.form;
          let pressed = false;
          const observeSubmit = event => {
            if (event.isTrusted && event.target === form && event.submitter === control && authorized()) pressed = true;
          };
          const observeNavigation = event => {
            if (!pressed || !authorized() || !event.isTrusted || event.defaultPrevented
                || (event.sourceElement !== control && event.sourceElement !== form)
                || event.destination?.sameDocument !== false || event.destination?.url !== route.destination
                || !event.formData || event.downloadRequest !== null || event.signal?.aborted) return;
            cleanup();
            void activate(Date.now());
          };
          const cleanup = () => {
            clearTimeout(timer);
            form.removeEventListener('submit', observeSubmit, true);
            nav.removeEventListener('navigate', observeNavigation, true);
          };
          const timer = setTimeout(cleanup, 2000);
          form.addEventListener('submit', observeSubmit, true);
          nav.addEventListener('navigate', observeNavigation, true);
          try { control.click(); } catch { cleanup(); return uncertain; }
          return uncertain;
        }
      }
      control.click();
      return uncertain;
    } else {
      return unsupported;
    }

    if (!authorized()) {
      session.observation = null;
      return uncertain;
    }
    control.dispatchEvent(new Event('input', { bubbles: true }));
    if (!placementStillBound() || !authorized()) {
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
