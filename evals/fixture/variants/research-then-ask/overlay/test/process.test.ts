import { test } from 'node:test';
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
