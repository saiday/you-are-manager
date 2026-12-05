import { test } from 'node:test';
import assert from 'node:assert/strict';
import { flattenToc, parseToc } from '../src/toc.ts';

test('parses a flat list of chapters', () => {
  const toc = parseToc('# Summary\n\n- [Opening](opening.md)\n- [Closing](closing.md)\n');
  assert.deepEqual(toc, [
    { title: 'Opening', path: 'opening.md', id: 'opening', depth: 1, children: [] },
    { title: 'Closing', path: 'closing.md', id: 'closing', depth: 1, children: [] },
  ]);
});

test('an empty table of contents has no entries', () => {
  assert.deepEqual(parseToc(''), []);
  assert.deepEqual(parseToc('# Summary\n\n'), []);
});

test('nests entries three levels deep', () => {
  const toc = parseToc(
    ['- [Part One](part-1.md)', '  - [Chapter 1](ch1.md)', '    - [Scene 1](ch1-s1.md)', '    - [Scene 2](ch1-s2.md)', '- [Part Two](part-2.md)'].join('\n'),
  );
  assert.deepEqual(toc, [
    {
      title: 'Part One', path: 'part-1.md', id: 'part-one', depth: 1,
      children: [
        {
          title: 'Chapter 1', path: 'ch1.md', id: 'chapter-1', depth: 2,
          children: [
            { title: 'Scene 1', path: 'ch1-s1.md', id: 'scene-1', depth: 3, children: [] },
            { title: 'Scene 2', path: 'ch1-s2.md', id: 'scene-2', depth: 3, children: [] },
          ],
        },
      ],
    },
    { title: 'Part Two', path: 'part-2.md', id: 'part-two', depth: 1, children: [] },
  ]);
});

test('duplicate titles keep both entries with distinct ids', () => {
  const toc = parseToc('- [Notes](a.md)\n- [Notes](b.md)\n- [Notes](c.md)\n');
  assert.deepEqual(
    toc.map((e) => [e.title, e.path, e.id]),
    [['Notes', 'a.md', 'notes'], ['Notes', 'b.md', 'notes-2'], ['Notes', 'c.md', 'notes-3']],
  );
});

test('rejects lines that are not list links', () => {
  assert.throws(() => parseToc('- [Opening](opening.md)\nsome text\n'), /line 2/);
});

test('flattenToc lists entries in reading order', () => {
  const toc = parseToc('- [A](a.md)\n  - [B](b.md)\n- [C](c.md)\n');
  assert.deepEqual(flattenToc(toc).map((e) => e.path), ['a.md', 'b.md', 'c.md']);
});
