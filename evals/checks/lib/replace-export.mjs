// Preload (node --import) that replaces named exports of repo modules with wrapped versions.
// QUIRE_CHECK_REPLACE='[{"file": "/abs/src/toc.ts", "name": "parseToc", "wrapper": "/abs/variant.mjs", "variant": "nest_drop"}]'
// The wrapper module exports wrap(variant, realFn, realModule) returning the replacement.
import { registerHooks } from 'node:module';
import { pathToFileURL } from 'node:url';
import { realpathSync } from 'node:fs';

const specs = JSON.parse(process.env.QUIRE_CHECK_REPLACE ?? '[]');
const byUrl = new Map();
for (const s of specs) {
  const url = pathToFileURL(realpathSync(s.file)).href;
  if (!byUrl.has(url)) byUrl.set(url, []);
  byUrl.get(url).push(s);
}

registerHooks({
  load(url, context, nextLoad) {
    const list = byUrl.get(url);
    if (!list) return nextLoad(url, context);
    const real = `${url}?real`;
    const lines = [`import * as real from ${JSON.stringify(real)};`, `export * from ${JSON.stringify(real)};`];
    list.forEach((s, i) => {
      lines.push(`import { wrap as wrap${i} } from ${JSON.stringify(pathToFileURL(s.wrapper).href)};`);
      lines.push(`export const ${s.name} = wrap${i}(${JSON.stringify(s.variant)}, real.${s.name}, real);`);
    });
    return { format: 'module', source: lines.join('\n'), shortCircuit: true };
  },
});
