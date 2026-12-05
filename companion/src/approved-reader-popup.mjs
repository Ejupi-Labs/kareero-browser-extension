const automatic = document.querySelector('#approved-read');
const allow = document.querySelector('#allow-origin');
const status = document.querySelector('#status');
let permission = null;

async function send(message) {
  try {
    const reply = await chrome.runtime.sendMessage(message);
    if (reply?.state === 'permission_required') {
      permission = { origin: reply.origin, readId: reply.readId };
      allow.hidden = false;
      status.textContent = 'Kareero requests read access to ' + reply.origin + '.';
      return;
    }
    if (reply?.state === 'waiting_for_read' || reply?.state === 'waiting_for_form') {
      status.textContent = reply.state === 'waiting_for_form'
        ? 'Kareero is opening the application form for inspection.'
        : 'Kareero is opening the approved listing.';
      window.close();
      return;
    }
    status.textContent = reply?.state === 'ended' ? 'Browser session ended.' : 'No active Kareero browser session.';
  } catch {
    status.textContent = 'Kareero browser session unavailable.';
  }
}

automatic.addEventListener('click', event => {
  if (!event.isTrusted) return;
  automatic.disabled = true;
  void send({ type: 'start_approved_read' }).finally(() => { automatic.disabled = false; });
});

allow.addEventListener('click', event => {
  if (!event.isTrusted || !permission) return;
  const { origin, readId } = permission;
  permission = null;
  allow.hidden = true;
  void chrome.permissions.request({ origins: [origin + '/*'] })
    .catch(() => false).then(granted => send({ type: 'approve_read_origin', readId, granted }));
});

document.querySelector('#stop').addEventListener('click', event => {
  if (!event.isTrusted) return;
  permission = null;
  allow.hidden = true;
  void send({ type: 'end' });
});
