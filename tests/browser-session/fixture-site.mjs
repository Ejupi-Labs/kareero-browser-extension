import { createHash, randomUUID, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:https';

export const fixtureAddress = 'applicant@example.invalid';
export const fixtureDocument = '%PDF-1.7\nSynthetic portal attachment\n';

function html(title, body) {
  return `<!doctype html><html lang="en"><meta charset="utf-8"><title>${title}</title>${body}</html>`;
}

const odooDetail = html('Synthetic detail', `<main itemscope itemtype="https://schema.org/JobPosting">
  <h1 id="posting">Synthetic library assistant</h1><p>Owned Odoo-shaped listing fixture.</p>
  <a href="/register">Review registration</a><a href="/apply">Review application</a></main>`);
const board = html('Synthetic board', `<main><h1>Open positions</h1>
  <article itemscope itemtype="https://schema.org/JobPosting"><h2>Synthetic library assistant</h2>
  <a itemprop="url" href="/odoo/jobs/synthetic">Read listing</a></article>
  <article itemscope itemtype="https://schema.org/JobPosting"><h2>Synthetic archive assistant</h2>
  <a itemprop="url" href="/board/detail">Read listing</a></article></main>`);
const boardDetail = html('Synthetic archive assistant', `<main><section itemscope itemtype="https://schema.org/JobPosting">
  <h1>Synthetic archive assistant</h1><p>Independent board layout.</p></section></main>`);

function form(intent, authenticated = false) {
  const isApplication = intent === 'submit';
  const heading = isApplication ? 'Synthetic library assistant'
    : intent === 'sign-in' ? 'Synthetic portal sign-in' : 'Synthetic portal registration';
  const attachment = isApplication
    ? '<label for="document">Supporting document</label><input id="document" name="document" type="file" accept="application/pdf" required>' : '';
  const password = authenticated && !isApplication
    ? `<label for="password">Password</label><input id="password" name="password" type="password" autocomplete="${intent === 'sign-in' ? 'current-password' : 'new-password'}" required>` : '';
  const identity = authenticated ? `<p id="portal-realm">Synthetic test tenant</p><p id="portal-account">${fixtureAddress}</p>` : '';
  return html(heading, `<main><h1 id="context">${heading}</h1>
  ${identity}
  <form id="reviewed-form" action="/${intent}" method="post"${isApplication ? ' enctype="multipart/form-data"' : ''}>
  <label for="email">Contact email</label><input id="email" name="email" type="email" required>${password}${attachment}
  <button id="activate" name="operation" value="${intent}" type="submit">Continue</button>
  </form></main>`);
}

const pages = new Map([
  ['/odoo/jobs/synthetic', odooDetail], ['/board', board], ['/board/detail', boardDetail],
  ['/register', form('register')], ['/apply', form('submit')],
]);

async function formData(request, intent) {
  const type = request.headers['content-type'] ?? '';
  if (intent === 'submit' ? !/^multipart\/form-data; boundary=[\w-]{1,70}$/u.test(type)
    : type !== 'application/x-www-form-urlencoded') return null;
  const chunks = [];
  let length = 0;
  for await (const chunk of request) {
    length += chunk.length;
    if (length > 16_384) return null;
    chunks.push(chunk);
  }
  return new Response(Buffer.concat(chunks), { headers: { 'Content-Type': type } }).formData();
}

function approvedAccount(data, intent, fields) {
  return data && [...data.keys()].length === fields
    && data.getAll('email').length === 1 && data.get('email') === fixtureAddress
    && data.getAll('operation').length === 1 && data.get('operation') === intent;
}

async function acceptsApplication(data) {
  if (!approvedAccount(data, 'submit', 3)) return false;
  const file = data.get('document');
  return data.getAll('document').length === 1 && file?.name === 'reviewed.pdf' && file.type === 'application/pdf'
    && Buffer.from(await file.arrayBuffer()).equals(Buffer.from(fixtureDocument));
}

function credentialDigest(data, intent) {
  if (!approvedAccount(data, intent, 3) || data.getAll('password').length !== 1) return null;
  const password = data.get('password');
  if (typeof password !== 'string' || password.length < 24 || password.length > 256) return null;
  return createHash('sha256').update(password).digest();
}

export async function startFixtureSite({ key, cert, dropApplicationResponse = false, authenticated = false }) {
  let origin;
  let recordedCredential = null;
  let browserSession = null;
  let signIns = 0;
  const counts = { register: 0, submit: 0 };
  const receipts = new Map();
  const server = createServer({ key, cert }, async (request, response) => {
    const send = (status, type, content) => response.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' }).end(content);
    const stage = request.url === '/register' ? 'register' : request.url === '/submit' ? 'submit' : null;
    if (request.headers.host !== new URL(origin).host) return send(421, 'text/plain', 'Unexpected host');
    const hasSession = browserSession && request.headers.cookie === `__Host-PortalSession=${browserSession}`;
    const applicationRoute = ['/apply', '/submit', '/status/application'].includes(request.url);
    if (authenticated && applicationRoute && !hasSession) return send(403, 'text/plain', 'Sign-in required');
    if (request.method === 'GET') {
      if (authenticated) {
        const intent = { '/register': 'register', '/sign-in': 'sign-in', '/apply': 'submit' }[request.url];
        if (intent) return send(200, 'text/html; charset=utf-8', form(intent, true));
      }
      if (pages.has(request.url)) return send(200, 'text/html; charset=utf-8', pages.get(request.url));
      const current = request.url === '/status/registration' ? receipts.get('register')
        : request.url === '/status/application' ? receipts.get('submit') : null;
      if (current) return send(200, 'text/html; charset=utf-8', html('Receipt', `<main><h1>Accepted</h1><p id="receipt">${current}</p></main>`));
    }
    if (request.method !== 'POST' || (!stage && !(authenticated && request.url === '/sign-in'))) {
      return send(404, 'text/plain', 'Unavailable');
    }
    if (request.headers.origin !== origin) return send(403, 'text/plain', 'Unexpected origin');
    try {
      if (!stage) {
        const candidate = credentialDigest(await formData(request, 'sign-in'), 'sign-in');
        if (!candidate || !recordedCredential || !timingSafeEqual(candidate, recordedCredential)) {
          return send(403, 'text/plain', 'Sign-in refused');
        }
        signIns++;
        browserSession = randomUUID();
        return response.writeHead(303, { Location: '/apply', 'Cache-Control': 'no-store',
          'Set-Cookie': `__Host-PortalSession=${browserSession}; Path=/; Secure; HttpOnly; SameSite=Strict` }).end();
      }
      counts[stage]++;
      const data = await formData(request, stage);
      if (stage === 'register' && authenticated) {
        const digest = credentialDigest(data, stage);
        if (!digest) return send(422, 'text/plain', 'Unexpected fixture input');
        if (receipts.has(stage)) return send(409, 'text/plain', 'Already accepted');
        recordedCredential = digest;
      } else {
        const accepted = stage === 'register' ? approvedAccount(data, stage, 2) : await acceptsApplication(data);
        if (!accepted) return send(422, 'text/plain', 'Unexpected fixture input');
        if (receipts.has(stage)) return send(409, 'text/plain', 'Already accepted');
      }
      receipts.set(stage, randomUUID());
      if (stage === 'submit' && dropApplicationResponse) return request.socket.destroy();
      response.writeHead(303, { Location: stage === 'register' ? '/status/registration' : '/status/application' }).end();
    } catch { send(422, 'text/plain', 'Unexpected fixture input'); }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  origin = `https://127.0.0.1:${server.address().port}`;
  return {
    origin,
    readback: () => ({ counts: { ...counts }, registration: receipts.get('register'), application: receipts.get('submit'),
      ...(authenticated ? { signIns } : {}) }),
    close: () => new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve())),
  };
}
