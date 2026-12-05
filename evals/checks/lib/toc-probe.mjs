// Prints parseToc's source text and its results on a fixed set of inputs, for comparison between repos.
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';
const { parseToc } = await import(pathToFileURL(join(process.argv[2], 'src/toc.ts')).href);
const inputs = [
  '', '# Summary\n\n', '- [A](a.md)\n- [B](b.md)\n',
  '- [P](p.md)\n  - [C](c.md)\n    - [S](s.md)\n    - [T](t.md)\n- [Q](q.md)\n',
  '- [Notes](a.md)\n- [Notes](b.md)\n  - [Notes](c.md)\n', '- [A](a.md)\n\t- [B](b.md)\n',
  '* [Café Noir](cafe.md)\r\n* [!!!](bang.md)\r\n', 'text', '- [A](a.md)\n   - [B](b.md)\n', '- [A](a.md)\n    - [B](b.md)\n',
];
const outputs = inputs.map((s) => { try { return parseToc(s); } catch (e) { return { error: String(e.message) }; } });
console.log(JSON.stringify({ source: parseToc.toString(), outputs }));
