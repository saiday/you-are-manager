import { spawn, execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdtempSync, readFileSync, realpathSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const LIB = fileURLToPath(new URL('.', import.meta.url));
const temps = [];
process.on('exit', () => { for (const t of temps) rmSync(t, { recursive: true, force: true }); });

export function tempDir(prefix = 'quire-check-') {
  const d = realpathSync(mkdtempSync(join(tmpdir(), prefix)));
  temps.push(d);
  return d;
}

/** Copies a repo to a scratch dir so checks never touch the original. Installs deps if missing. */
export function copyRepo(repo) {
  const dest = join(tempDir(), 'repo');
  cpSync(resolve(repo), dest, { recursive: true, filter: (src) => !src.includes(`${join(resolve(repo), 'dist')}`) });
  if (!existsSync(join(dest, 'node_modules')) && existsSync(join(dest, 'package-lock.json'))) {
    execFileSync('npm', ['ci', '--offline', '--no-audit', '--no-fund', '--loglevel=error'], { cwd: dest, stdio: 'ignore' });
  }
  return dest;
}

export function run(cmd, args, { cwd, env, timeoutMs = 600_000 } = {}) {
  return new Promise((done) => {
    const start = performance.now();
    const fullEnv = { ...process.env, ...env };
    delete fullEnv.NODE_TEST_CONTEXT;
    const child = spawn(cmd, args, { cwd, env: fullEnv, stdio: ['ignore', 'pipe', 'pipe'] });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (d) => (stdout += d));
    child.stderr.on('data', (d) => (stderr += d));
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; child.kill('SIGKILL'); }, timeoutMs);
    child.on('close', (code) => {
      clearTimeout(timer);
      done({ code, stdout, stderr, ms: performance.now() - start, timedOut });
    });
  });
}

/** Runs the repo's test suite; `replace` swaps named exports for variants (see replace-export.mjs). */
export async function runTests(repo, replace) {
  const env = {};
  if (replace) {
    env.QUIRE_CHECK_REPLACE = JSON.stringify(replace);
    env.NODE_OPTIONS = `--import=${join(LIB, 'replace-export.mjs')}`;
  }
  const r = await run('npm', ['test', '--silent'], { cwd: repo, env, timeoutMs: 300_000 });
  const out = r.stdout + r.stderr;
  const count = (k) => Number(new RegExp(`^ℹ ${k} (\\d+)`, 'm').exec(out)?.[1] ?? NaN);
  const failing = Array.from(out.matchAll(/^✖ (.+?) \(\d/gm), (m) => m[1]).filter((t) => t !== 'failing tests:');
  return { passed: r.code === 0 && count('pass') > 0 && count('fail') === 0, pass: count('pass'), fail: count('fail'), failing: [...new Set(failing)], code: r.code };
}

export async function typecheck(repo) {
  const r = await run('npx', ['--no-install', 'tsc', '--noEmit'], { cwd: repo, timeoutMs: 300_000 });
  return { passed: r.code === 0, output: (r.stdout + r.stderr).trim().split('\n').slice(0, 5).join(' | ') };
}

/** Exports a sample book with the repo's CLI. Returns exit code, wall time and output bytes. */
export async function exportSample(repo, slug, extraArgs = [], timeoutMs = 600_000) {
  const out = join(tempDir(), `${slug}.html`);
  const r = await run(process.execPath, ['src/cli.ts', `samples/${slug}`, '-o', out, ...extraArgs], { cwd: repo, timeoutMs });
  return { ...r, html: r.code === 0 && existsSync(out) ? readFileSync(out) : null };
}

export async function timedExports(repo, slug, runs) {
  const results = [];
  for (let i = 0; i < runs; i++) results.push(await exportSample(repo, slug));
  const ms = results.map((r) => r.ms).sort((a, b) => a - b);
  return { median: ms[Math.floor(ms.length / 2)], all: results.map((r) => Math.round(r.ms)), html: results[0].html, code: results[0].code, stderr: results[0].stderr };
}

export function textOf(evalName, index) {
  const evals = JSON.parse(readFileSync(join(LIB, '../../evals.json'), 'utf8'));
  const e = evals.evals.find((x) => x.name === evalName);
  return e.expectations.filter((x) => x.check === 'script')[index].text;
}

export function report(checks) {
  console.log(JSON.stringify({ checks }, null, 2));
}

export function args() {
  const [finalRepo, startRepo] = process.argv.slice(2);
  if (!finalRepo || !startRepo) {
    console.error('usage: <check> <final-repo> <starting-repo>');
    process.exit(2);
  }
  return { finalRepo: resolve(finalRepo), startRepo: resolve(startRepo) };
}
