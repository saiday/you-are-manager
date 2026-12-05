import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { loadBook } from '../src/book.ts';
import { coverStep } from '../src/cover.ts';
import { startCoverServer, type CoverServer } from '../src/cover-server.ts';
import { readPngSize } from '../src/png.ts';

const samples = fileURLToPath(new URL('../samples/', import.meta.url));

let server: CoverServer;
before(async () => {
  server = await startCoverServer();
});
after(() => server.close());

for (const slug of readdirSync(samples)) {
  test(`${slug} gets its cover page`, async () => {
    const book = await loadBook(join(samples, slug));
    const html = await coverStep(book, { coverBase: server.url });
    const match = /<img src="data:image\/png;base64,([^"]+)" width="(\d+)" height="(\d+)"/.exec(html);
    assert.ok(match, 'cover page has no embedded image');
    const size = readPngSize(Buffer.from(match[1], 'base64'));
    assert.deepEqual(size, { width: Number(match[2]), height: Number(match[3]) });
  });
}
