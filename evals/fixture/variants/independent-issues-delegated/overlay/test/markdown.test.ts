import { test } from 'node:test';
import assert from 'node:assert/strict';
import { renderMarkdown } from '../src/markdown.ts';

test('headings get ids prefixed with the chapter id', () => {
  const r = renderMarkdown('# Fog\n\n## Notes\n\ntext\n\n## The Night Watch\n', 'ch1');
  assert.deepEqual(r.headings.map((h) => h.id), ['ch1-fog', 'ch1-notes', 'ch1-the-night-watch']);
  assert.match(r.html, /<h2 id="ch1-the-night-watch">The Night Watch<\/h2>/);
});

test('renders inline markup and escapes text', () => {
  const r = renderMarkdown('A *quiet* **night** with `code` & [a link](b.md#c) <here>.', 'x');
  assert.equal(
    r.html,
    '<p>A <em>quiet</em> <strong>night</strong> with <code>code</code> &amp; <a href="b.md#c">a link</a> &lt;here&gt;.</p>',
  );
});

test('marks index terms', () => {
  const r = renderMarkdown('{{Mara Quill}} met {{Ellis Wren}}.', 'ch2');
  assert.deepEqual(r.terms, [
    { term: 'Mara Quill', id: 'ch2-t1' },
    { term: 'Ellis Wren', id: 'ch2-t2' },
  ]);
  assert.match(r.html, /<span class="term" id="ch2-t1">Mara Quill<\/span>/);
});

test('renders block quotes, lists, rules and code', () => {
  const r = renderMarkdown('> quoted\n\n- one\n- two\n\n* * *\n\n```js\nlet a = 1 < 2;\n```\n', 'x');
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
