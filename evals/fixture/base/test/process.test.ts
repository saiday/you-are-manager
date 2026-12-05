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

test('links between chapters point at in-book anchors', () => {
  const result = processStep(
    book([
      ['one', 'one.md', '# One\n\n## The Tide Tables\n\ntext'],
      ['two', 'two.md', '# Two\n\nSee [the tables](one.md#the-tide-tables) and [chapter one](one.md).'],
    ]),
  );
  assert.match(result.chapters[1].html, /<a href="#one-the-tide-tables">the tables<\/a>/);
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
  const terms = Array.from(result.index.matchAll(/<li><span class="index-term">([^<]+)<\/span> (.*?)<\/li>/g), (m) => [m[1], m[2]]);
  assert.deepEqual(terms, [
    ['Ash', '<a href="#two-t2">1</a>'],
    ['harbor', '<a href="#one-t2">1</a>, <a href="#two-t1">2</a>'],
    ['Wren', '<a href="#one-t1">1</a>'],
  ]);
});
