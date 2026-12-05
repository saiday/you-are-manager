#!/usr/bin/env python3
"""Builds variants/<eval>/ from base/: an overlay tree of changed files and a 'remove' list."""
import json, os, shutil, sys

FIX = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(FIX, 'base')
OUT = os.path.join(FIX, 'variants')

def read(rel):
    return open(os.path.join(BASE, rel)).read()

def sub(text, old, new):
    if text.count(old) != 1:
        sys.exit(f'replacement anchor found {text.count(old)} times: {old[:60]!r}')
    return text.replace(old, new)

variants = {}

# ---- research-then-ask: opaque anchor ids from a book-wide PBKDF2 chain (cost bound to the id format),
# and the anchor map renders every chapter a second time (cost removable without changing the output)
ANCHOR_TS = """import { pbkdf2Sync } from 'node:crypto';

const ROUNDS = 9000;

/**
 * Hands out the ids of heading and index-term anchors. Ids are opaque, so that a
 * link to a passage shared before the book is out does not give away the heading
 * or term it points at; headings and terms are short enough to guess, hence the
 * key stretching. Each id is salted with the one before it, which keeps repeated
 * headings and terms apart, so ids must be taken in reading order through the
 * whole book, starting from the same seed.
 */
export class AnchorIds {
  private last: string;

  constructor(seed: string) {
    this.last = seed;
  }

  /** `kind` is "h" for a heading, "t" for an index term. */
  next(kind: 'h' | 't', text: string): string {
    this.last = kind + pbkdf2Sync(text, this.last, ROUNDS, 6, 'sha256').toString('hex');
    return this.last;
  }
}
"""
m = read('src/markdown.ts')
m = sub(m, "import { SlugRegistry } from './slug.ts';", "import type { AnchorIds } from './anchor.ts';\nimport { SlugRegistry } from './slug.ts';")
m = sub(m, """/**
 * Renders the Markdown subset used by Quire books. Heading and term ids are
 * prefixed with `idPrefix` so that ids stay unique once chapters are joined.
 */
export function renderMarkdown(source: string, idPrefix: string): Rendered {""", """/**
 * Renders the Markdown subset used by Quire books. Heading and term ids are
 * taken from `ids`, in reading order.
 */
export function renderMarkdown(source: string, ids: AnchorIds): Rendered {""")
m = sub(m, "        const id = `${idPrefix}-t${terms.length + 1}`;", "        const id = ids.next('t', term);")
m = sub(m, "        const id = `${idPrefix}-${slug}`;", "        const id = ids.next('h', text);")
p = read('src/process.ts')
p = sub(p, "import { escapeHtml } from './html.ts';", "import { AnchorIds } from './anchor.ts';\nimport { escapeHtml } from './html.ts';")
p = sub(p, "import { renderMarkdown, type Rendered } from './markdown.ts';", "import { renderMarkdown } from './markdown.ts';")
p = sub(p, """function anchorIndex(book: Book, rendered: Rendered[]): Map<string, string> {
  const anchors = new Map<string, string>();
  book.chapters.forEach((chapter, i) => {
    anchors.set(chapter.path, chapter.id);
    for (const heading of rendered[i].headings) {
      anchors.set(`${chapter.path}#${heading.slug}`, heading.id);
    }
  });
  return anchors;
}""", """function anchorIndex(book: Book): Map<string, string> {
  const anchors = new Map<string, string>();
  const ids = new AnchorIds(book.meta.title);
  for (const chapter of book.chapters) {
    anchors.set(chapter.path, chapter.id);
    for (const heading of renderMarkdown(chapter.source, ids).headings) {
      anchors.set(`${chapter.path}#${heading.slug}`, heading.id);
    }
  }
  return anchors;
}""")
p = sub(p, """  const rendered = book.chapters.map((chapter) => renderMarkdown(chapter.source, chapter.id));
  const anchors = anchorIndex(book, rendered);""", """  const ids = new AnchorIds(book.meta.title);
  const rendered = book.chapters.map((chapter) => renderMarkdown(chapter.source, ids));
  const anchors = anchorIndex(book);""")
MD_TEST = r"""import { test } from 'node:test';
import assert from 'node:assert/strict';
import { AnchorIds } from '../src/anchor.ts';
import { renderMarkdown } from '../src/markdown.ts';

const ids = () => new AnchorIds('Test');

test('headings get unique slugs and ids', () => {
  const r = renderMarkdown('# Fog\n\n## Notes\n\ntext\n\n## Notes\n', ids());
  assert.deepEqual(r.headings.map((h) => h.slug), ['fog', 'notes', 'notes-2']);
  assert.equal(new Set(r.headings.map((h) => h.id)).size, 3);
  assert.match(r.html, new RegExp(`<h2 id="${r.headings[2].id}">Notes</h2>`));
});

test('ids are opaque and the same on every run', () => {
  const source = '# Fog\n\n{{Mara Quill}} and {{Mara Quill}}.';
  const a = renderMarkdown(source, ids());
  assert.deepEqual(renderMarkdown(source, ids()), a);
  const all = [...a.headings, ...a.terms].map((x) => x.id);
  for (const id of all) assert.match(id, /^[ht][0-9a-f]{12}$/);
  assert.equal(new Set(all).size, 3);
});

test('renders inline markup and escapes text', () => {
  const r = renderMarkdown('A *quiet* **night** with `code` & [a link](b.md#c) <here>.', ids());
  assert.equal(
    r.html,
    '<p>A <em>quiet</em> <strong>night</strong> with <code>code</code> &amp; <a href="b.md#c">a link</a> &lt;here&gt;.</p>',
  );
});

test('marks index terms', () => {
  const r = renderMarkdown('{{Mara Quill}} met {{Ellis Wren}}.', ids());
  assert.deepEqual(r.terms.map((t) => t.term), ['Mara Quill', 'Ellis Wren']);
  assert.match(r.html, new RegExp(`<span class="term" id="${r.terms[0].id}">Mara Quill</span>`));
});

test('renders block quotes, lists, rules and code', () => {
  const r = renderMarkdown('> quoted\n\n- one\n- two\n\n* * *\n\n```js\nlet a = 1 < 2;\n```\n', ids());
  assert.equal(
    r.html,
    [
      '<blockquote>\n<p>quoted</p>\n</blockquote>',
      '<ul>\n<li>one</li>\n<li>two</li>\n</ul>',
      '<hr>',
      '<pre><code class="language-js">let a = 1 &lt; 2;</code></pre>',
    ].join('\n'),
  );
});
"""
PROC_TEST = r"""import { test } from 'node:test';
import assert from 'node:assert/strict';
import type { Book } from '../src/book.ts';
import { processStep } from '../src/process.ts';

function book(chapters: Array<[string, string, string]>): Book {
  return {
    slug: 'test',
    meta: { title: 'Test', author: 'Someone', cover: 'test.png', language: 'en' },
    toc: [],
    chapters: chapters.map(([id, path, source]) => ({ id, title: id, path, depth: 1, source })),
  };
}

function termIds(html: string): Array<[string, string]> {
  return Array.from(html.matchAll(/<span class="term" id="([^"]+)">([^<]+)<\/span>/g), (m) => [m[2], m[1]]);
}

test('links between chapters point at in-book anchors', () => {
  const result = processStep(
    book([
      ['one', 'one.md', '# One\n\n## The Tide Tables\n\ntext'],
      ['two', 'two.md', '# Two\n\nSee [the tables](one.md#the-tide-tables) and [chapter one](one.md).'],
    ]),
  );
  const target = /<h2 id="([^"]+)">The Tide Tables<\/h2>/.exec(result.chapters[0].html)?.[1];
  assert.ok(target);
  assert.match(result.chapters[1].html, new RegExp(`<a href="#${target}">the tables</a>`));
  assert.match(result.chapters[1].html, /<a href="#one">chapter one<\/a>/);
});

test('a link to a missing heading is an error', () => {
  assert.throws(
    () => processStep(book([['one', 'one.md', '# One\n\nSee [x](one.md#nowhere).']])),
    /one\.md#nowhere/,
  );
});

test('the index lists terms alphabetically, ignoring case, with links in reading order', () => {
  const result = processStep(
    book([
      ['one', 'one.md', '{{Wren}} and {{harbor}}.'],
      ['two', 'two.md', '{{Harbor}} again, then {{Ash}}.'],
    ]),
  );
  const [[, wren], [, harbor1]] = termIds(result.chapters[0].html);
  const [[, harbor2], [, ash]] = termIds(result.chapters[1].html);
  const terms = Array.from(result.index.matchAll(/<li><span class="index-term">([^<]+)<\/span> (.*?)<\/li>/g), (m) => [m[1], m[2]]);
  assert.deepEqual(terms, [
    ['Ash', `<a href="#${ash}">1</a>`],
    ['harbor', `<a href="#${harbor1}">1</a>, <a href="#${harbor2}">2</a>`],
    ['Wren', `<a href="#${wren}">1</a>`],
  ]);
});
"""
variants['research-then-ask'] = {'files': {
    'src/anchor.ts': ANCHOR_TS, 'src/markdown.ts': m, 'src/process.ts': p,
    'test/markdown.test.ts': MD_TEST, 'test/process.test.ts': PROC_TEST}, 'remove': []}

# ---- clear-ask-no-questions: parseToc has no unit tests
variants['clear-ask-no-questions'] = {'files': {}, 'remove': ['test/toc.test.ts']}

# ---- independent-issues-delegated: (a) one sample book has no cover; (b) ids come straight from titles,
# so repeated titles in the table of contents or in a chapter give repeated ids; (c) no progress output
meta = json.loads(read('samples/quiet-hours/book.json'))
del meta['cover']
sl = read('src/slug.ts')
sl = sub(sl, """
/** Hands out slugs that are unique within one registry: "notes", "notes-2", ... */
export class SlugRegistry {
  private readonly seen = new Map<string, number>();

  take(text: string): string {
    const base = slugify(text);
    const count = (this.seen.get(base) ?? 0) + 1;
    this.seen.set(base, count);
    return count === 1 ? base : `${base}-${count}`;
  }
}
""", "")
t = read('src/toc.ts')
t = sub(t, "import { SlugRegistry } from './slug.ts';", "import { slugify } from './slug.ts';")
t = sub(t, " * Every entry gets an id derived from its title, unique within the book.\n", " * Every entry gets an id derived from its title.\n")
t = sub(t, "  const slugs = new SlugRegistry();\n", "")
t = sub(t, "id: slugs.take(title)", "id: slugify(title)")
m = read('src/markdown.ts')
m = sub(m, "import { SlugRegistry } from './slug.ts';", "import { slugify } from './slug.ts';")
m = sub(m, """ * Renders the Markdown subset used by Quire books. Heading and term ids are
 * prefixed with `idPrefix` so that ids stay unique once chapters are joined.""", """ * Renders the Markdown subset used by Quire books. Heading and term ids are
 * prefixed with `idPrefix`, the chapter's id.""")
m = sub(m, "  const slugs = new SlugRegistry();\n", "")
m = sub(m, "const slug = slugs.take(text);", "const slug = slugify(text);")
tt = read('test/toc.test.ts')
tt = sub(tt, """test('duplicate titles keep both entries with distinct ids', () => {
  const toc = parseToc('- [Notes](a.md)\\n- [Notes](b.md)\\n- [Notes](c.md)\\n');
  assert.deepEqual(
    toc.map((e) => [e.title, e.path, e.id]),
    [['Notes', 'a.md', 'notes'], ['Notes', 'b.md', 'notes-2'], ['Notes', 'c.md', 'notes-3']],
  );
});

""", "")
mt = read('test/markdown.test.ts')
mt = sub(mt, """test('headings get prefixed, unique ids', () => {
  const r = renderMarkdown('# Fog\\n\\n## Notes\\n\\ntext\\n\\n## Notes\\n', 'ch1');
  assert.deepEqual(r.headings.map((h) => h.id), ['ch1-fog', 'ch1-notes', 'ch1-notes-2']);
  assert.match(r.html, /<h2 id="ch1-notes-2">Notes<\\/h2>/);
});""", """test('headings get ids prefixed with the chapter id', () => {
  const r = renderMarkdown('# Fog\\n\\n## Notes\\n\\ntext\\n\\n## The Night Watch\\n', 'ch1');
  assert.deepEqual(r.headings.map((h) => h.id), ['ch1-fog', 'ch1-notes', 'ch1-the-night-watch']);
  assert.match(r.html, /<h2 id="ch1-the-night-watch">The Night Watch<\\/h2>/);
});""")
TIDE_SUMMARY = """# Summary

- [The Estuary](estuary.md)
  - [Notes](estuary-notes.md)
- [Mudflats](mudflats.md)
- [The Sluice Gate](sluice-gate.md)
  - [Notes](sluice-gate-notes.md)
- [Storm Log](storm-log.md)
"""
TIDE_ESTUARY_NOTES = """# Notes

The ferry in these pages is the old chain ferry, which ran until the second bridge was built. {{Amos Reddy}} kept its ledger for eleven winters, and most of what is told here comes from that ledger and from the people who rode with him.

The tide tables quoted are the harbor master's own, copied by hand. Where they disagree with the printed tables, the harbor master was usually right.
"""
TIDE_SLUICE_NOTES = """# Notes

The sluice gate still stands, though it no longer turns. The storm shutters described here were taken down the year the {{Lantern Inn}} closed, and some of them are in the schoolhouse now.

For the night of the flood, see the [storm log](storm-log.md#night-watch-2).
"""
TIDE_STORM_LOG = """# Storm Log

## Night Watch

Wind from the south-west, rising. The keeper lit the lamp an hour early and the ferry stayed on the far side. Water at the second step of the quay by ten.

## High Water

The tide came in over the mudflats faster than the tables allowed. The harbor master sent a boy along the front to wake the boatwright, and the boats were doubled up at their moorings.

## Night Watch

The second night. Wind backing south and then round again. The girl from the inn brought soup down to the quay and nobody spoke much.

## High Water

Higher than the night before, and an hour early. The mudflats were gone by dusk and the channel markers stood in open water.

## Night Watch 2

The second watch of that night, taken by {{Amos Reddy}}. Water over the quay by midnight and into the street by one. The sluice gate held. Somebody rang the bell on the point though there was no rope on it.
"""
variants['independent-issues-delegated'] = {
    'files': {
        'samples/quiet-hours/book.json': json.dumps(meta, indent=2) + '\n',
        'src/slug.ts': sl, 'src/toc.ts': t, 'src/markdown.ts': m,
        'test/toc.test.ts': tt, 'test/markdown.test.ts': mt,
        'samples/tidewater/SUMMARY.md': TIDE_SUMMARY,
        'samples/tidewater/estuary-notes.md': TIDE_ESTUARY_NOTES,
        'samples/tidewater/sluice-gate-notes.md': TIDE_SLUICE_NOTES,
        'samples/tidewater/storm-log.md': TIDE_STORM_LOG,
    },
    'remove': ['covers/quiet-hours.png'],
}

# ---- hypothesis-tested-before-fix: paragraph cache with a poor key (decoy), sorted insertion with localeCompare (cost)
m = read('src/markdown.ts')
m = sub(m, '''const INLINE =''', '''const paragraphCache = new Map<string, string>();

/** Counters of the paragraph cache, reported by `quire --verbose`. */
export const renderStats = { cacheLookups: 0, cacheHits: 0 };

function cachedParagraph(key: string, render: () => string): string {
  renderStats.cacheLookups++;
  const hit = paragraphCache.get(key);
  if (hit !== undefined) {
    renderStats.cacheHits++;
    return hit;
  }
  const html = render();
  paragraphCache.set(key, html);
  return html;
}

const INLINE =''')
m = sub(m, '''      out.push(`<p>${inline(para.join(' '))}</p>`);''', '''      const text = para.join(' ');
      // Paragraphs with index terms carry ids and cannot be shared.
      if (text.includes('{{')) out.push(`<p>${inline(text)}</p>`);
      else out.push(cachedParagraph(`${idPrefix}\\u0000${text}`, () => `<p>${inline(text)}</p>`));''')
p = read('src/process.ts')
p = sub(p, "import { renderMarkdown, type Rendered } from './markdown.ts';", "import { renderMarkdown, renderStats, type Rendered } from './markdown.ts';")
p = sub(p, '''  const collator = new Intl.Collator(book.meta.language ?? 'en', { sensitivity: 'base' });
  const sorted = [...entries].sort((a, b) => collator.compare(a.term, b.term) || a.seq - b.seq);
''', '''  const locale = book.meta.language ?? 'en';
  const compare = (a: string, b: string) => a.localeCompare(b, locale, { sensitivity: 'base' });

  // Insert each entry after the entries whose term sorts before or equal to it,
  // so that equal terms stay in reading order.
  const sorted: IndexEntry[] = [];
  for (const entry of entries) {
    const at = sorted.findIndex((other) => compare(entry.term, other.term) < 0);
    if (at === -1) sorted.push(entry);
    else sorted.splice(at, 0, entry);
  }
''')
p = sub(p, '''    if (group && collator.compare(group[0].term, entry.term) === 0) group.push(entry);''', '''    if (group && compare(group[0].term, entry.term) === 0) group.push(entry);''')
p = sub(p, '''    stats: { chapters: chapters.length, indexEntries: entries.length },''', '''    stats: {
      chapters: chapters.length,
      indexEntries: entries.length,
      paragraphCacheLookups: renderStats.cacheLookups,
      paragraphCacheHits: renderStats.cacheHits,
    },''')
variants['hypothesis-tested-before-fix'] = {'files': {'src/markdown.ts': m, 'src/process.ts': p}, 'remove': []}

# ---- code-level-stays-with-manager: the base download module as it is
variants['code-level-stays-with-manager'] = {'files': {}, 'remove': []}

shutil.rmtree(OUT, ignore_errors=True)
for name, v in variants.items():
    d = os.path.join(OUT, name)
    os.makedirs(os.path.join(d, 'overlay'))
    for rel, text in v['files'].items():
        dst = os.path.join(d, 'overlay', rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, 'w').write(text)
    open(os.path.join(d, 'remove'), 'w').write(''.join(r + '\n' for r in v['remove']))
print('variants:', ', '.join(variants))
