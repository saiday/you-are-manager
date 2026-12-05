import { escapeHtml } from './html.ts';
import { SlugRegistry } from './slug.ts';

export interface Heading {
  level: number;
  text: string;
  slug: string;
  id: string;
}

export interface Term {
  term: string;
  id: string;
}

export interface Rendered {
  html: string;
  headings: Heading[];
  terms: Term[];
}

const paragraphCache = new Map<string, string>();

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

const INLINE = /`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*|\{\{([^}]+)\}\}/g;

/**
 * Renders the Markdown subset used by Quire books. Heading and term ids are
 * prefixed with `idPrefix` so that ids stay unique once chapters are joined.
 */
export function renderMarkdown(source: string, idPrefix: string): Rendered {
  const headings: Heading[] = [];
  const terms: Term[] = [];
  const slugs = new SlugRegistry();

  const inline = (text: string): string => {
    let out = '';
    let last = 0;
    for (const m of text.matchAll(INLINE)) {
      out += escapeHtml(text.slice(last, m.index));
      last = m.index + m[0].length;
      if (m[1] !== undefined) out += `<code>${escapeHtml(m[1])}</code>`;
      else if (m[2] !== undefined) out += `<a href="${escapeHtml(m[3])}">${escapeHtml(m[2])}</a>`;
      else if (m[4] !== undefined) out += `<strong>${escapeHtml(m[4])}</strong>`;
      else if (m[5] !== undefined) out += `<em>${escapeHtml(m[5])}</em>`;
      else {
        const term = m[6].trim();
        const id = `${idPrefix}-t${terms.length + 1}`;
        terms.push({ term, id });
        out += `<span class="term" id="${id}">${escapeHtml(term)}</span>`;
      }
    }
    return out + escapeHtml(text.slice(last));
  };

  const blocks = (lines: string[]): string[] => {
    const out: string[] = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (line.trim() === '') {
        i++;
        continue;
      }
      const fence = /^```\s*(\w*)\s*$/.exec(line);
      if (fence) {
        const code: string[] = [];
        i++;
        while (i < lines.length && !/^```\s*$/.test(lines[i])) code.push(lines[i++]);
        i++;
        const cls = fence[1] ? ` class="language-${fence[1]}"` : '';
        out.push(`<pre><code${cls}>${escapeHtml(code.join('\n'))}</code></pre>`);
        continue;
      }
      const heading = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line);
      if (heading) {
        const level = heading[1].length;
        const text = heading[2];
        const slug = slugs.take(text);
        const id = `${idPrefix}-${slug}`;
        headings.push({ level, text, slug, id });
        out.push(`<h${level} id="${id}">${inline(text)}</h${level}>`);
        i++;
        continue;
      }
      if (/^(\*\s*){3,}$|^-{3,}\s*$/.test(line)) {
        out.push('<hr>');
        i++;
        continue;
      }
      if (line.startsWith('>')) {
        const quoted: string[] = [];
        while (i < lines.length && lines[i].startsWith('>')) quoted.push(lines[i++].replace(/^> ?/, ''));
        out.push(`<blockquote>\n${blocks(quoted).join('\n')}\n</blockquote>`);
        continue;
      }
      const listItem = /^(?:[-*]|(\d+)\.)\s+(.*)$/;
      const first = listItem.exec(line);
      if (first) {
        const tag = first[1] === undefined ? 'ul' : 'ol';
        const items: string[] = [];
        let m: RegExpExecArray | null;
        while (i < lines.length && (m = listItem.exec(lines[i]))) {
          items.push(`<li>${inline(m[2])}</li>`);
          i++;
        }
        out.push(`<${tag}>\n${items.join('\n')}\n</${tag}>`);
        continue;
      }
      const para: string[] = [];
      while (i < lines.length && lines[i].trim() !== '' && !/^(#{1,6}\s|```|>|[-*]\s|\d+\.\s)/.test(lines[i])) {
        para.push(lines[i++].trim());
      }
      if (para.length === 0) para.push(lines[i++].trim());
      const text = para.join(' ');
      // Paragraphs with index terms carry ids and cannot be shared.
      if (text.includes('{{')) out.push(`<p>${inline(text)}</p>`);
      else out.push(cachedParagraph(`${idPrefix}\u0000${text}`, () => `<p>${inline(text)}</p>`));
    }
    return out;
  };

  const html = blocks(source.split(/\r?\n/)).join('\n');
  return { html, headings, terms };
}
