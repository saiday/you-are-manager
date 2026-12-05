import type { Book } from './book.ts';
import { escapeHtml } from './html.ts';
import type { ProcessResult } from './process.ts';
import type { TocEntry } from './toc.ts';

const STYLE = `
body { max-width: 38em; margin: 0 auto; padding: 2em 1em; font: 1.05em/1.6 Georgia, serif; color: #222; }
.cover { text-align: center; page-break-after: always; }
.cover img { max-width: 100%; height: auto; }
nav.toc ol { list-style: none; padding-left: 1.2em; }
section.chapter { page-break-before: always; }
.term { font-variant: small-caps; }
.index ul { list-style: none; padding: 0; columns: 2; }
`.trim();

function renderToc(entries: TocEntry[]): string {
  if (entries.length === 0) return '';
  const items = entries.map((e) => `<li><a href="#${e.id}">${escapeHtml(e.title)}</a>${renderToc(e.children)}</li>`);
  return `<ol>\n${items.join('\n')}\n</ol>`;
}

/** Throws if an in-book link points at an id that does not exist. */
export function checkAnchors(html: string): void {
  const ids = new Set(Array.from(html.matchAll(/\sid="([^"]+)"/g), (m) => m[1]));
  const broken = Array.from(html.matchAll(/\shref="#([^"]+)"/g), (m) => m[1]).filter((id) => !ids.has(id));
  if (broken.length > 0) {
    throw new Error(`broken in-book links: ${broken.slice(0, 5).join(', ')}${broken.length > 5 ? ', ...' : ''}`);
  }
}

export function assemble(book: Book, coverHtml: string, processed: ProcessResult): string {
  const lang = escapeHtml(book.meta.language ?? 'en');
  const title = escapeHtml(book.meta.title);
  const chapters = processed.chapters.map((c) => `<section class="chapter" id="${c.id}">\n${c.html}\n</section>`);
  const parts = [
    '<!doctype html>',
    `<html lang="${lang}">`,
    '<head>',
    '<meta charset="utf-8">',
    `<title>${title}</title>`,
    `<meta name="author" content="${escapeHtml(book.meta.author)}">`,
    `<style>\n${STYLE}\n</style>`,
    '</head>',
    '<body>',
    coverHtml,
    `<header class="title-page"><h1>${title}</h1><p class="author">${escapeHtml(book.meta.author)}</p></header>`,
    `<nav class="toc" id="contents">\n<h1>Contents</h1>\n${renderToc(book.toc)}\n</nav>`,
    ...chapters,
    processed.index,
    '</body>',
    '</html>',
    '',
  ];
  const html = parts.filter((p) => p !== '').join('\n');
  checkAnchors(html);
  return html;
}
