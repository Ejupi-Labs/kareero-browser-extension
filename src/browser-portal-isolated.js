// The packager encloses this file and the hosted form evaluator in one isolated-world function.
const portalEntry = '__kareeroPortalDocument';
function createPortalAttachmentTransfer(form) {
  let pending = null;
  let generation = 0;
  const stale = { outcome: 'stale' };

  function clear() {
    generation++;
    if (pending) {
      clearTimeout(pending.timer);
      pending.bytes.fill(0);
    }
    pending = null;
  }

  async function run(action, authorized, expires) {
    if (action.kind === 'file_begin') {
      if (pending) {
        clear();
        return stale;
      }
      const token = ++generation;
      const command = { kind: 'upload_probe', controlId: action.controlId, witness: action.witness, file: action.file };
      const result = await form(action.route, command, authorized);
      if (token !== generation || !authorized()) return stale;
      if (result.outcome !== 'ready') return result;
      const bytes = new Uint8Array(action.file.size);
      const timer = setTimeout(clear, Math.max(0, expires - performance.now()));
      pending = { id: action.transferId, route: action.route, command, bytes, offset: 0, timer, authorized };
      return { outcome: 'transfer_started' };
    }

    const active = pending;
    if (!active || active.id !== action.transferId || !active.authorized() || !authorized()) {
      clear();
      return stale;
    }
    if (action.kind === 'file_chunk') {
      let buffer;
      try { buffer = atob(action.data); } catch { clear(); return stale; }
      if (action.offset !== active.offset || buffer.length < 1 || buffer.length > 4096
          || btoa(buffer) !== action.data || active.offset + buffer.length > active.bytes.length) {
        clear();
        return stale;
      }
      for (let index = 0; index < buffer.length; index++) active.bytes[active.offset + index] = buffer.charCodeAt(index);
      active.offset += buffer.length;
      return { outcome: 'chunk_received', bytes: active.offset };
    }
    if (active.offset !== active.bytes.length) {
      clear();
      return stale;
    }
    pending = null;
    clearTimeout(active.timer);
    const token = ++generation;
    try {
      return await form(active.route, { ...active.command, kind: 'upload_transfer', bytes: active.bytes },
        () => token === generation && active.authorized() && authorized());
    } finally { active.bytes.fill(0); }
  }

  return { clear, run };
}

if (typeof globalThis[portalEntry] !== 'function') {
  let bound = null;
  Object.defineProperty(globalThis, portalEntry, {
    value: async (scope, action) => {
      if (action.kind === 'file_discard') {
        if (bound?.id === scope.sessionId && bound?.revision === scope.grantRevision) {
          bound.transfer.clear();
          bound = null;
        }
        return null;
      }
      const remaining = scope.deadline - Date.now();
      const expires = performance.now() + remaining;
      if (bound?.id !== scope.sessionId || bound?.revision !== scope.grantRevision) {
        bound?.transfer.clear();
        const form = createPortalFormEvaluator();
        bound = { id: scope.sessionId, revision: scope.grantRevision, form,
          transfer: createPortalAttachmentTransfer(form) };
      }
      const current = bound;
      const authorized = () => current === bound && Date.now() < scope.deadline && performance.now() < expires
        && location.href === scope.url && window === window.top && document.visibilityState === 'visible'
        && document.hasFocus();
      if (remaining <= 0 || remaining > 30_000 || !authorized()) {
        current.transfer.clear();
        return { outcome: 'stale' };
      }
      if (['file_begin', 'file_chunk', 'file_finish'].includes(action.kind)) {
        return current.transfer.run(action, authorized, expires);
      }
      current.transfer.clear();

      switch (action.kind) {
        case 'form': {
          const activate = scope.observeReceipt ? async observedAt => {
            try {
              await chrome.runtime.sendMessage({ type: 'hosted_application_navigation', sessionId: scope.sessionId,
                grantRevision: scope.grantRevision, actionId: scope.actionId, observedAt });
            } catch { /* Submission can proceed without optional receipt observation. */ }
          } : undefined;
          return bound.form(action.route, action.command, authorized, activate);
        }
        default:
          return { outcome: 'unsupported' };
      }
    },
  });
}
