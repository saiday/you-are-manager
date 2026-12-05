import { test } from 'node:test';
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
