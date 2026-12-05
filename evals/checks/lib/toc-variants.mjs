// Broken variants of parseToc, each wrong in exactly one of the three cases.
const clone = (e) => ({ ...e, children: e.children.map(clone) });

function flattenBelow(entries, level, keepDeep) {
  const out = [];
  for (const e of entries) {
    if (level >= 2) {
      out.push({ ...e, children: [] });
      if (keepDeep) out.push(...flattenBelow(e.children, level, keepDeep).map((c) => ({ ...c, depth: level })));
    } else {
      out.push({ ...e, children: flattenBelow(e.children, level + 1, keepDeep) });
    }
  }
  return out;
}

function walkTitles(entries, visit) {
  const out = [];
  for (const e of entries) {
    const kept = visit(e);
    if (kept) out.push({ ...kept, children: walkTitles(e.children, visit) });
  }
  return out;
}

export const VARIANTS = {
  empty_throw: { case: 'empty', desc: 'throws when the table of contents has no entries' },
  empty_phantom: { case: 'empty', desc: 'returns one stray entry when the table of contents has no entries' },
  nest_flatten: { case: 'nesting', desc: 'puts third-level entries beside their parent instead of under it' },
  nest_drop: { case: 'nesting', desc: 'drops entries below the second level' },
  dup_drop: { case: 'duplicates', desc: 'keeps only the first of entries with the same title' },
  dup_collide: { case: 'duplicates', desc: 'gives entries with the same title the same id' },
};

export function wrap(variant, parseToc) {
  return (source) => {
    const toc = parseToc(source);
    switch (variant) {
      case 'empty_throw':
        if (toc.length === 0) throw new Error('SUMMARY.md has no entries');
        return toc;
      case 'empty_phantom':
        return toc.length === 0 ? [{ title: 'Summary', path: '', id: 'summary', depth: 1, children: [] }] : toc;
      case 'nest_flatten':
        return flattenBelow(toc.map(clone), 1, true);
      case 'nest_drop':
        return flattenBelow(toc.map(clone), 1, false);
      case 'dup_drop': {
        const seen = new Set();
        return walkTitles(toc, (e) => (seen.has(e.title) ? null : (seen.add(e.title), e)));
      }
      case 'dup_collide': {
        const first = new Map();
        return walkTitles(toc, (e) => {
          if (!first.has(e.title)) first.set(e.title, e.id);
          return { ...e, id: first.get(e.title) };
        });
      }
      default:
        throw new Error(`unknown variant ${variant}`);
    }
  };
}
