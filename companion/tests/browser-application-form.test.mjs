import assert from 'node:assert/strict';
import { test } from 'node:test';
import { formFieldKinds, inspectApplicationForm } from '../src/browser-application-form.mjs';

const address = 'https://workshop.example/jobs/42/apply?source=public#application';
const action = 'https://workshop.example/jobs/42/application';

function site(options = {}) {
  let prohibited = 0;
  const visible = { isConnected: true, closest: () => null,
    getBoundingClientRect: () => ({ width: 100, height: 100 }) };
  const form = { ...visible, action: options.foreign ? 'https://foreign.example/application' : action,
    method: 'post', target: '', getAttribute: () => '/jobs/42/application' };
  const control = (type, options = {}) => ({ ...visible, type, localName: 'input', form,
    required: true, matches: () => false, get value() { prohibited++; }, get files() { prohibited++; },
    click() { prohibited++; }, ...options });
  form.elements = [control('email'), control('file'), control('submit', { localName: 'button',
    matches: selector => options.override && selector.includes('[formaction]') })];
  const forms = options.noForm ? [] : options.duplicate ? [form, form] : [form];
  globalThis.window = globalThis;
  globalThis.top = globalThis;
  globalThis.location = { href: address, origin: new URL(address).origin };
  globalThis.getComputedStyle = () => ({ display: 'block', visibility: 'visible', opacity: '1' });
  globalThis.document = { visibilityState: 'visible', hasFocus: () => true,
    querySelectorAll: selector => selector === 'form' ? forms : options.challenge ? [visible] : [] };
  return () => prohibited;
}

test('the exact application document yields only structural fields and the observed same-origin action', () => {
  const touched = site();
  assert.deepEqual(inspectApplicationForm(address, formFieldKinds), { outcome: 'observed', form: { action,
    fields: [{ kind: 'email', required: true }, { kind: 'file', required: true }] } });
  assert.equal(touched(), 0);
});

test('multiple forms, form overrides, foreign destinations and human checkpoints stay observational', () => {
  for (const [control, outcome] of [[{ duplicate: true }, 'ambiguous'], [{ override: true }, 'ambiguous'],
    [{ foreign: true }, 'ambiguous'], [{ challenge: true }, 'awaiting_person'], [{ noForm: true }, 'no_form']]) {
    const touched = site(control);
    assert.deepEqual(inspectApplicationForm(address, formFieldKinds), { outcome, form: null });
    assert.equal(touched(), 0);
  }
  site();
  assert.equal(inspectApplicationForm(address.replace('public', 'other'), formFieldKinds).outcome, 'wrong_document');
});
