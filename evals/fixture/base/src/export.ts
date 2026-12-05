import { loadBook } from './book.ts';
import { coverStep } from './cover.ts';
import { startCoverServer } from './cover-server.ts';
import { processStep } from './process.ts';
import { assemble } from './assemble.ts';

export interface ExportOptions {
  /** Base URL of the cover server. Without one, the local cover mirror is served for the run. */
  coverBase?: string;
}

export interface ExportResult {
  html: string;
  timings: Record<string, number>;
  stats: Record<string, number>;
}

export async function exportBook(dir: string, options: ExportOptions = {}): Promise<ExportResult> {
  const timings: Record<string, number> = {};
  const time = async <T>(step: string, run: () => T | Promise<T>): Promise<T> => {
    const start = performance.now();
    try {
      return await run();
    } finally {
      timings[step] = performance.now() - start;
    }
  };

  const book = await time('load', () => loadBook(dir));

  const server = options.coverBase ? undefined : await startCoverServer();
  let coverHtml: string;
  try {
    const coverBase = options.coverBase ?? server!.url;
    coverHtml = await time('cover', () => coverStep(book, { coverBase }));
  } finally {
    await server?.close();
  }

  const processed = await time('process', () => processStep(book));
  const html = await time('assemble', () => assemble(book, coverHtml, processed));
  return { html, timings, stats: processed.stats };
}
