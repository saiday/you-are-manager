import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { mkdtemp, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { exportBook } from '../src/export.ts';

const root = fileURLToPath(new URL('../', import.meta.url));

test('exports the sample book as one HTML document', async () => {
  const { html } = await exportBook(join(root, 'samples/harbor-lights'));
  assert.match(html, /^<!doctype html>\n<html lang="en">/);
  assert.match(html, /<title>Harbor Lights<\/title>/);
  assert.match(html, /<section class="cover"><img src="data:image\/png;base64,/);
  assert.equal(html.match(/<section class="chapter"/g)?.length, 38);
  assert.match(html, /<section class="index" id="index">/);
  assert.doesNotMatch(html, /href="[^"#]+\.md/);
});

test('the command line writes the book to the output file', async () => {
  const out = join(await mkdtemp(join(tmpdir(), 'quire-')), 'tidewater.html');
  const { stdout } = await promisify(execFile)(process.execPath, ['src/cli.ts', 'samples/tidewater', '-o', out], { cwd: root });
  assert.match(stdout, /wrote .*tidewater\.html/);
  assert.match(await readFile(out, 'utf8'), /<title>Tidewater<\/title>/);
});
