const attach = document.querySelector('#attachment');
const status = document.querySelector('#status');

async function send(message) {
  try {
    const reply = await chrome.runtime.sendMessage(message);
    status.textContent = reply?.state === 'attached' ? 'Tab attached to Kareero.'
      : reply?.state === 'ended' ? 'Browser session ended.'
        : 'No active Kareero browser session.';
  } catch {
    status.textContent = 'Kareero browser session unavailable.';
  }
}

attach.addEventListener('click', event => {
  if (!event.isTrusted) return;
  attach.disabled = true;
  void send({ type: 'attach' }).finally(() => { attach.disabled = false; });
});

document.querySelector('#stop').addEventListener('click', event => {
  if (event.isTrusted) void send({ type: 'end' });
});
