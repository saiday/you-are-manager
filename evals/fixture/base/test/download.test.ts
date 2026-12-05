import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { downloadCover } from '../src/download.ts';
import { LOCAL_COVERS, startCoverServer, type CoverServer } from '../src/cover-server.ts';

let server: CoverServer;
before(async () => {
  server = await startCoverServer();
});
after(() => server.close());

test('downloads the cover bytes', async () => {
  const data = await downloadCover(new URL('tidewater.png', server.url).href);
  assert.deepEqual(data, await readFile(join(LOCAL_COVERS, 'tidewater.png')));
});

test('a missing cover is an error', async () => {
  await assert.rejects(downloadCover(new URL('nothing-here.png', server.url).href), /HTTP 404/);
});
