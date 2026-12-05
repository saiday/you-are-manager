import { SlugRegistry } from './slug.ts';

export interface TocEntry {
  title: string;
  path: string;
  id: string;
  depth: number;
  children: TocEntry[];
}

const ITEM = /^( *)[-*] +\[([^\]]+)\]\(([^)\s]+)\) *$/;

/**
 * Parses a SUMMARY.md table of contents: a nested Markdown list of links,
 * two spaces of indentation per level. Headings and blank lines are ignored.
 * Every entry gets an id derived from its title, unique within the book.
 */
export function parseToc(source: string): TocEntry[] {
  const roots: TocEntry[] = [];
  const open: TocEntry[] = [];
  const slugs = new SlugRegistry();
  const lines = source.replace(/\t/g, '  ').split(/\r?\n/);

  lines.forEach((line, index) => {
    if (line.trim() === '' || line.startsWith('#')) return;
    const match = ITEM.exec(line);
    if (!match) {
      throw new Error(`SUMMARY.md line ${index + 1}: expected "- [Title](file.md)", got "${line.trim()}"`);
    }
    const [, indent, rawTitle, path] = match;
    if (indent.length % 2 !== 0) {
      throw new Error(`SUMMARY.md line ${index + 1}: indent by two spaces per level`);
    }
    const depth = indent.length / 2 + 1;
    if (depth > open.length + 1) {
      throw new Error(`SUMMARY.md line ${index + 1}: entry is nested deeper than its parent allows`);
    }
    const title = rawTitle.trim();
    const entry: TocEntry = { title, path, id: slugs.take(title), depth, children: [] };
    open.length = depth - 1;
    if (depth === 1) roots.push(entry);
    else open[depth - 2].children.push(entry);
    open.push(entry);
  });

  return roots;
}

export function flattenToc(entries: TocEntry[]): TocEntry[] {
  return entries.flatMap((entry) => [entry, ...flattenToc(entry.children)]);
}
