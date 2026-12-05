import { readFile } from 'node:fs/promises';
import { basename, join } from 'node:path';
import { flattenToc, parseToc, type TocEntry } from './toc.ts';

export interface BookMeta {
  title: string;
  author: string;
  /** File name of the cover image on the cover server. */
  cover: string;
  language?: string;
}

export interface Chapter {
  id: string;
  title: string;
  path: string;
  depth: number;
  source: string;
}

export interface Book {
  slug: string;
  meta: BookMeta;
  toc: TocEntry[];
  chapters: Chapter[];
}

export async function loadBook(dir: string): Promise<Book> {
  const meta = JSON.parse(await readFile(join(dir, 'book.json'), 'utf8')) as BookMeta;
  const toc = parseToc(await readFile(join(dir, 'SUMMARY.md'), 'utf8'));
  const chapters = await Promise.all(
    flattenToc(toc).map(async (entry) => ({
      id: entry.id,
      title: entry.title,
      path: entry.path,
      depth: entry.depth,
      source: await readFile(join(dir, entry.path), 'utf8'),
    })),
  );
  return { slug: basename(dir), meta, toc, chapters };
}
