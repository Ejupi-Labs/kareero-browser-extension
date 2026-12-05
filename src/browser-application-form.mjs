import { exactKeys, publicUrl } from './browser-session-wire.mjs';

export const formFieldKinds = ['text', 'email', 'tel', 'url', 'file', 'textarea', 'select', 'checkbox', 'radio', 'number', 'date'];

// Runs in Chrome's isolated world. Only visible control types and required flags leave the document.
export function inspectApplicationForm(expected, fieldKinds) {
  const no = outcome => ({ outcome, form: null });
  if (location.href !== expected || window !== window.top || document.visibilityState !== 'visible'
      || !document.hasFocus()) return no('wrong_document');
  function rendered(element) {
    if (!element.isConnected || element.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0
          || style.contentVisibility === 'hidden') return false;
    }
    const { width, height } = element.getBoundingClientRect();
    return width > 0 && height > 0;
  }
  const challenge = document.querySelectorAll('input[type="password"], input[autocomplete~="one-time-code" i], iframe[title*="captcha" i]');
  if (challenge.length > 32 || Array.from(challenge).some(rendered)) return no('awaiting_person');
  const forms = document.querySelectorAll('form');
  if (forms.length > 24) return no('ambiguous');
  const visible = Array.from(forms).filter(rendered);
  if (!visible.length) return no('no_form');
  const candidates = [];
  for (const form of visible) {
    if (form.elements.length > 32) return no('ambiguous');
    const controls = Array.from(form.elements).filter(rendered);
    if (controls.some(control => control.type === 'email') && controls.some(control => control.type === 'file')) {
      candidates.push({ form, controls });
    }
  }
  if (candidates.length !== 1) return no('ambiguous');
  const [{ form, controls }] = candidates;
  const raw = form.getAttribute('action');
  if (!raw || /[?#]/u.test(raw) || form.method !== 'post' || !['', '_self'].includes(form.target) || form.noValidate) {
    return no('ambiguous');
  }
  let action;
  try { action = new URL(form.action); } catch { return no('ambiguous'); }
  if (action.href.length > 1024 || action.protocol !== 'https:' || action.origin !== location.origin
      || action.username || action.password || action.search || action.hash) return no('ambiguous');
  const submit = controls.filter(control => control.type === 'submit');
  if (submit.length !== 1 || submit[0].matches('[formaction], [formmethod], [formenctype], [formtarget], [formnovalidate]')) {
    return no('ambiguous');
  }
  const fields = [];
  for (const control of controls) {
    if (control.form !== form || control.matches(':disabled, [aria-disabled="true"]')) return no('ambiguous');
    if (control === submit[0]) continue;
    const tag = control.localName;
    const kind = tag === 'textarea' || tag === 'select' ? tag : tag === 'input' ? control.type : null;
    if (!fieldKinds.includes(kind) || control.readOnly || (kind === 'file' && control.multiple)) return no('ambiguous');
    fields.push({ kind, required: control.required === true });
  }
  return fields.length <= 16 ? { outcome: 'observed', form: { action: action.href, fields } } : no('ambiguous');
}

export function checkedFormInspection(raw, origin) {
  if (!exactKeys(raw, ['outcome', 'form'])) return { outcome: 'ambiguous', form: null };
  if (['ambiguous', 'no_form', 'awaiting_person', 'wrong_document'].includes(raw.outcome) && raw.form === null) return raw;
  const { form } = raw;
  if (raw.outcome === 'observed' && exactKeys(form, ['action', 'fields'])
      && publicUrl(form.action)?.origin === origin && Array.isArray(form.fields)
      && form.fields.length >= 2 && form.fields.length <= 16
      && form.fields.every(field => exactKeys(field, ['kind', 'required']) && formFieldKinds.includes(field.kind)
        && typeof field.required === 'boolean')
      && form.fields.some(field => field.kind === 'email') && form.fields.some(field => field.kind === 'file')) return raw;
  return { outcome: 'ambiguous', form: null };
}
