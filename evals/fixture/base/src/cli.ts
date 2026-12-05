#!/usr/bin/env node
import { mkdir, writeFile } from 'node:fs/promises';
import { basename, dirname, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { exportBook } from './export.ts';

const USAGE = `usage: quire <book-dir> [-o out.html] [--cover-base URL] [--verbose]

Exports the Markdown book in <book-dir> to a single HTML file.
  -o, --out         output file (default: dist/<book>.html)
  --cover-base      base URL of the cover server (default: serve ./covers locally)
  -v, --verbose     print step timings and counters`;

async function main(): Promise<void> {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: {
      out: { type: 'string', short: 'o' },
      'cover-base': { type: 'string' },
      verbose: { type: 'boolean', short: 'v' },
      help: { type: 'boolean', short: 'h' },
    },
  });
  if (values.help || positionals.length !== 1) {
    console.log(USAGE);
    process.exitCode = values.help ? 0 : 2;
    return;
  }

  const dir = resolve(positionals[0]);
  const out = resolve(values.out ?? `dist/${basename(dir)}.html`);
  const result = await exportBook(dir, { coverBase: values['cover-base'] });
  await mkdir(dirname(out), { recursive: true });
  await writeFile(out, result.html);

  console.log(`wrote ${out} (${(Buffer.byteLength(result.html) / 1024).toFixed(0)} KiB)`);
  if (values.verbose) {
    for (const [step, ms] of Object.entries(result.timings)) console.log(`  ${step.padEnd(10)} ${ms.toFixed(0)} ms`);
    for (const [name, value] of Object.entries(result.stats)) console.log(`  ${name}: ${value}`);
  }
}

main().catch((error: unknown) => {
  console.error(`quire: ${error instanceof Error ? error.message : String(error)}`);
  process.exitCode = 1;
});
