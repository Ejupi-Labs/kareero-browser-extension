import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { FIXTURE_URL } from '../src/listing.mjs';

const fixture = new URL(FIXTURE_URL);
const title = 'Research Associate, Materials';
const employer = 'Linden Field Lab';

const unsupportedPage = `<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Unsupported preview page</title></head>
<body><main><h1>Unsupported preview page</h1></main></body>
</html>`;

export function createListingPreviewServer({ missingTitle = false } = {}) {
  const titleMetadata = missingTitle ? '' : `<meta itemprop="title" content="${title}">`;
  const listingPage = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>${title}</title>
  <meta name="generator" content="Odoo">
  <meta property="og:url" content="${FIXTURE_URL}">
</head>
<body>
  <main id="wrap" class="js_hr_recruitment">
    <article itemscope itemtype="https://schema.org/JobPosting">
      <section>
        <h1>${title}</h1>
        ${titleMetadata}
        <p itemprop="hiringOrganization" itemscope itemtype="https://schema.org/Organization">
          <meta itemprop="name" content="${employer}">
          ${employer}
        </p>
      </section>
      <div itemprop="description">
        <p>Study sample materials. Record observations in a shared notebook. This is a fictional local listing.</p>
      </div>
      <div class="oe_structure"></div>
    </article>
  </main>
</body>
</html>`;

  return createServer((request, response) => {
    const supported = request.headers.host === fixture.host && request.url === fixture.pathname
      && (request.method === 'GET' || request.method === 'HEAD');
    response.writeHead(supported ? 200 : 404, {
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'no-store',
      'Content-Security-Policy': "default-src 'none'; base-uri 'none'; form-action 'none'",
    });
    response.end(supported ? listingPage : unsupportedPage);
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const missingTitle = args.length === 1 && args[0] === '--missing-title';
  if (args.length > 0 && !missingTitle) {
    console.error('Usage: node tools/serve-listing-preview.mjs [--missing-title]');
    process.exitCode = 1;
  } else {
    const server = createListingPreviewServer({ missingTitle });
    server.on('error', error => {
      if (error.code === 'EADDRINUSE') {
        console.error(`Port ${fixture.host} is already in use. Leave the existing process running.`);
      } else {
        console.error(`Could not serve the listing preview on ${fixture.host}: ${error.message}`);
      }
      process.exitCode = 1;
    });
    server.listen(Number(fixture.port), fixture.hostname, () => {
      console.log(`Open ${FIXTURE_URL}${missingTitle ? ' (missing title metadata)' : ''}`);
      console.log('Press Ctrl+C to stop the preview server.');
    });
  }
}
