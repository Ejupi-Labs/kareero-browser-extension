const form = document.querySelector('#attachment');
const code = document.querySelector('#code');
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

form.addEventListener('submit', event => {
  event.preventDefault();
  if (!event.isTrusted) return;
  const challenge = code.value.trim();
  code.value = '';
  void send({ type: 'attach', challenge });
});

document.querySelector('#stop').addEventListener('click', event => {
  if (event.isTrusted) void send({ type: 'end' });
});
