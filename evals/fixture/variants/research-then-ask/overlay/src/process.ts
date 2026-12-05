import type { Book, Chapter } from './book.ts';
import { AnchorIds } from './anchor.ts';
import { escapeHtml } from './html.ts';
import { renderMarkdown } from './markdown.ts';

export interface ProcessedChapter {
  id: string;
  html: string;
}

export interface ProcessResult {
  chapters: ProcessedChapter[];
  index: string;
  stats: Record<string, number>;
}

/** Links between chapters are written as `[text](chapter.md#heading-slug)`. */
const CHAPTER_LINK = /href="([^"#:]+\.md)(?:#([^"]*))?"/g;

interface IndexEntry {
  term: string;
  id: string;
  seq: number;
}

/** Maps "chapter.md" and "chapter.md#slug" to the element id they point at. */
function anchorIndex(book: Book): Map<string, string> {
  const anchors = new Map<string, string>();
  const ids = new AnchorIds(book.meta.title);
  for (const chapter of book.chapters) {
    anchors.set(chapter.path, chapter.id);
    for (const heading of renderMarkdown(chapter.source, ids).headings) {
      anchors.set(`${chapter.path}#${heading.slug}`, heading.id);
    }
  }
  return anchors;
}

function resolveLinks(chapter: Chapter, html: string, anchors: Map<string, string>): string {
  return html.replace(CHAPTER_LINK, (_, path: string, fragment: string | undefined) => {
    const key = fragment ? `${path}#${fragment}` : path;
    const target = anchors.get(key);
    if (!target) throw new Error(`${chapter.path}: link to ${key} does not match any chapter heading`);
    return `href="#${target}"`;
  });
}

function buildIndex(book: Book, entries: IndexEntry[]): string {
  if (entries.length === 0) return '';
  const collator = new Intl.Collator(book.meta.language ?? 'en', { sensitivity: 'base' });
  const sorted = [...entries].sort((a, b) => collator.compare(a.term, b.term) || a.seq - b.seq);

  const groups: IndexEntry[][] = [];
  for (const entry of sorted) {
    const group = groups.at(-1);
    if (group && collator.compare(group[0].term, entry.term) === 0) group.push(entry);
    else groups.push([entry]);
  }

  const items = groups.map((group) => {
    const refs = group.map((entry, i) => `<a href="#${entry.id}">${i + 1}</a>`).join(', ');
    return `<li><span class="index-term">${escapeHtml(group[0].term)}</span> ${refs}</li>`;
  });
  return `<section class="index" id="index">\n<h1>Index</h1>\n<ul>\n${items.join('\n')}\n</ul>\n</section>`;
}

/**
 * Renders every chapter, rewrites links between chapters to in-book anchors
 * and builds the index from the terms marked with `{{term}}`.
 */
export function processStep(book: Book): ProcessResult {
  const ids = new AnchorIds(book.meta.title);
  const rendered = book.chapters.map((chapter) => renderMarkdown(chapter.source, ids));
  const anchors = anchorIndex(book);
  const entries: IndexEntry[] = [];
  const chapters = book.chapters.map((chapter, i) => {
    for (const term of rendered[i].terms) {
      entries.push({ term: term.term, id: term.id, seq: entries.length });
    }
    return { id: chapter.id, html: resolveLinks(chapter, rendered[i].html, anchors) };
  });
  return {
    chapters,
    index: buildIndex(book, entries),
    stats: { chapters: chapters.length, indexEntries: entries.length },
  };
}
