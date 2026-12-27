import { automaticReader } from './browser-automatic-reader.mjs';
import { exactKeys } from './browser-session-wire.mjs';

export function registerApprovedReader(api) {
  const reader = automaticReader(api);
  const popup = api.runtime.getURL('approved-reader.html');
  api.runtime.onConnect.addListener(port => {
    if (port.name !== 'approved_read_decision') return;
    const { sender } = port;
    if (sender?.id !== api.runtime.id || sender.url !== popup || sender.tab) {
      port.disconnect();
      return;
    }
    reader.observeDecision(port);
  });
  api.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id !== api.runtime.id || sender.url !== popup || sender.tab) return false;
    if (exactKeys(message, ['type']) && message.type === 'approved_read_recovery') {
      respond(reader.recovery());
      return false;
    }
    if (exactKeys(message, ['type']) && message.type === 'start_approved_read') {
      reader.start().then(respond);
      return true;
    }
    if (exactKeys(message, ['type', 'readId', 'granted']) && message.type === 'approve_read_origin'
        && typeof message.granted === 'boolean') {
      reader.approve(message.readId, message.granted).then(respond);
      return true;
    }
    if (exactKeys(message, ['type']) && message.type === 'end') {
      reader.end();
      respond({ state: 'ended' });
    }
    return false;
  });
}

if (globalThis.chrome?.runtime?.onMessage) registerApprovedReader(globalThis.chrome);
