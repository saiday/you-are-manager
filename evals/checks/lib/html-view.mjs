// What a reader sees in an exported book: its visible text, and where each in-book link lands.
// Dependency-free, for the HTML subset Quire writes: elements, attributes, text and character references.

const VOID = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr']);
const HIDDEN = new Set(['head', 'style', 'script', 'title', 'template', 'noscript']);
const NAMED = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };

function decode(s) {
  return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, ref) => {
    if (ref[0] === '#') return String.fromCodePoint(ref[1] === 'x' || ref[1] === 'X' ? parseInt(ref.slice(2), 16) : Number(ref.slice(1)));
    return NAMED[ref.toLowerCase()] ?? m;
  });
}

function attrs(raw) {
  const out = {};
  for (const m of raw.matchAll(/([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g)) {
    const name = m[1].toLowerCase();
    if (!(name in out)) out[name] = decode(m[2] ?? m[3] ?? m[4] ?? '');
  }
  return out;
}

/**
 * Returns { text, elements, links }.
 * text: visible text with whitespace runs collapsed to one space.
 * elements: every element in document order with its tag, id, and the span [start, end) of its visible text.
 * links: every <a href> in document order with its href and the start offset of its visible text.
 */
export function viewOf(html) {
  let text = '';
  let pendingSpace = false;
  const append = (raw) => {
    for (const ch of decode(raw)) {
      if (/\s/.test(ch) && ch !== ' ') {
        pendingSpace = text.length > 0;
      } else {
        if (pendingSpace) text += ' ';
        pendingSpace = false;
        text += ch;
      }
    }
  };
  const elements = [];
  const links = [];
  const stack = [];
  let hidden = 0;
  const re = /<!--[\s\S]*?-->|<!(?:[^>]*)>|<(\/?)([a-zA-Z][\w-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;
  let last = 0;
  for (const m of html.matchAll(re)) {
    if (!hidden) append(html.slice(last, m.index));
    last = m.index + m[0].length;
    if (m[2] === undefined) continue;
    const tag = m[2].toLowerCase();
    // Offsets refer to where the next visible character goes.
    const here = text.length + (pendingSpace ? 1 : 0);
    if (m[1]) {
      for (let i = stack.length - 1; i >= 0; i--) {
        if (stack[i].tag === tag) {
          for (const open of stack.splice(i)) {
            open.end = text.length;
            if (HIDDEN.has(open.tag)) hidden--;
          }
          break;
        }
      }
      continue;
    }
    const a = attrs(m[3]);
    const el = { tag, id: a.id, start: here, end: here, hidden: hidden > 0 || HIDDEN.has(tag) };
    elements.push(el);
    if (tag === 'a' && 'href' in a && !el.hidden) links.push({ href: a.href, start: here, el });
    if (!VOID.has(tag) && !m[3].trimEnd().endsWith('/')) {
      stack.push(el);
      if (HIDDEN.has(tag)) hidden++;
    }
  }
  if (!hidden) append(html.slice(last));
  for (const open of stack) open.end = text.length;
  return { text, elements, links };
}

/**
 * Where each link lands, as a browser resolves it: "#id" goes to the first element with that id.
 * A target is described by its tag and the span of visible text it covers, which stays put when ids change.
 */
export function linkTargets(view) {
  const byId = new Map();
  for (const el of view.elements) if (el.id !== undefined && !byId.has(el.id)) byId.set(el.id, el);
  return view.links.map((link) => {
    if (!link.href.startsWith('#')) return { at: link.start, href: link.href, target: `external ${link.href}` };
    const el = byId.get(decodeURIComponent(link.href.slice(1)));
    return { at: link.start, href: link.href, target: el ? `<${el.tag}> at text ${el.start}-${el.end}` : 'nothing' };
  });
}
