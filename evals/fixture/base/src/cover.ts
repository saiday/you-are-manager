import type { Book } from './book.ts';
import { downloadCover } from './download.ts';
import { escapeHtml } from './html.ts';
import { readPngSize } from './png.ts';

export interface CoverOptions {
  /** Base URL of the cover server; the book's cover file name is resolved against it. */
  coverBase: string;
}

/** Downloads the book's cover and returns it as an embedded cover page. */
export async function coverStep(book: Book, options: CoverOptions): Promise<string> {
  const url = new URL(book.meta.cover, options.coverBase).href;
  const data = await downloadCover(url);
  const { width, height } = readPngSize(data);
  const alt = escapeHtml(`Cover of ${book.meta.title}`);
  return (
    `<section class="cover">` +
    `<img src="data:image/png;base64,${data.toString('base64')}" width="${width}" height="${height}" alt="${alt}">` +
    `</section>`
  );
}
