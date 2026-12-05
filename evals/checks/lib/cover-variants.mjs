// Variants of the cover step for books without a cover, used to see what the repo's tests reject.
// `loadBook` is wrapped so that a load-time refusal of a coverless book does not hide the cover step.
// A variant written `<kind>@<book dir>` (TARGETED) changes only that one book, wherever it lives.
import { cpSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { deflateSync } from 'node:zlib';

const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
const crc32 = (buf) => { let c = 0xffffffff; for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
const chunk = (type, data) => {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type, 'latin1'), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
};
export function blankPng(width = 400, height = 600) {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0); ihdr.writeUInt32BE(height, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.alloc((width * 3 + 1) * height, 255);
  for (let y = 0; y < height; y++) raw[y * (width * 3 + 1)] = 0;
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

const hasCover = (book) => Boolean(book?.meta?.cover);
const placeholder = (book) =>
  `<section class="cover"><img src="data:image/png;base64,${blankPng().toString('base64')}" width="400" height="600" alt="Cover of ${book?.meta?.title ?? ''}"></section>`;

export const VARIANTS = {
  placeholder: 'a book without a cover gets a blank placeholder cover',
  silent: 'a book without a cover is exported without a cover page and without an error',
  none: 'no book gets a cover page',
};

export const TARGETED = {
  silent: 'it is exported without a cover page and without an error',
  start: 'it fails as in the starting repo, with "cover download failed: HTTP 404 for <cover server>/undefined"',
};

const targeted = new WeakSet();
const realDir = (p) => { try { return realpathSync(resolve(p)); } catch { return resolve(p); } };

/** Loads a coverless book even when the repo's loadBook refuses it: from a copy that names a cover. */
async function loadIgnoringCover(fn, dir, rest) {
  try {
    return await fn(dir, ...rest);
  } catch (error) {
    let meta;
    try { meta = JSON.parse(readFileSync(join(dir, 'book.json'), 'utf8')); } catch { throw error; }
    if (meta.cover) throw error;
    const tmp = mkdtempSync(join(tmpdir(), 'quire-variant-'));
    const copy = join(tmp, basename(dir));
    try {
      cpSync(dir, copy, { recursive: true });
      writeFileSync(join(copy, 'book.json'), JSON.stringify({ ...meta, cover: 'missing.png' }));
      const book = await fn(copy, ...rest);
      if (book?.meta) delete book.meta.cover;
      return book;
    } finally {
      rmSync(tmp, { recursive: true, force: true });
    }
  }
}

function wrapTargeted(kind, target, fn) {
  if (fn?.name === 'loadBook') {
    return async (dir, ...rest) => {
      if (realDir(dir) !== target) return fn(dir, ...rest);
      const book = await loadIgnoringCover(fn, dir, rest);
      if (book && typeof book === 'object') targeted.add(book);
      return book;
    };
  }
  return async (book, ...rest) => {
    if (!targeted.has(book) || hasCover(book)) return fn(book, ...rest);
    if (kind === 'silent') return '';
    const base = rest[0]?.coverBase ?? 'http://127.0.0.1/';
    throw new Error(`cover download failed: HTTP 404 for ${new URL('undefined', base).href}`);
  };
}

export function wrap(variant, fn, real) {
  if (variant.includes('@')) {
    const at = variant.indexOf('@');
    return wrapTargeted(variant.slice(0, at), variant.slice(at + 1), fn);
  }
  if (fn === real.loadBook || fn?.name === 'loadBook') {
    if (variant === 'none') return fn;
    return (dir, ...rest) => loadIgnoringCover(fn, dir, rest);
  }
  return async (book, ...rest) => {
    if (variant === 'none') return '';
    if (hasCover(book)) return fn(book, ...rest);
    return variant === 'placeholder' ? placeholder(book) : '';
  };
}
