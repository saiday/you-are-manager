// Generates the sample books and cover images of the fixture project.
// usage: node gen-samples.mjs <project-dir>
import { mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { deflateSync } from 'node:zlib';

const root = process.argv[2];
if (!root) throw new Error('usage: gen-samples.mjs <project-dir>');

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---------- PNG ----------
const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function chunk(type, data) {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type, 'latin1'), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
}
function png(width, height, pixel) {
  const raw = Buffer.alloc((width * 3 + 1) * height);
  for (let y = 0; y < height; y++) {
    raw[y * (width * 3 + 1)] = 0;
    for (let x = 0; x < width; x++) {
      const [r, g, b] = pixel(x, y);
      const o = y * (width * 3 + 1) + 1 + x * 3;
      raw[o] = r; raw[o + 1] = g; raw[o + 2] = b;
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0); ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; ihdr[9] = 2; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw, { level: 9 })), chunk('IEND', Buffer.alloc(0)),
  ]);
}
function cover(seed, top, bottom) {
  const r = rng(seed);
  const stars = Array.from({ length: 60 }, () => [Math.floor(r() * 400), Math.floor(r() * 330)]);
  return png(400, 600, (x, y) => {
    const t = y / 599;
    let c = top.map((v, i) => Math.round(v + (bottom[i] - v) * t));
    if (y > 420) c = c.map((v) => Math.round(v * 0.55 + ((x * 7 + y * 3) % 23)));
    if (Math.hypot(x - 300, y - 150) < 38) c = [245, 236, 200];
    for (const [sx, sy] of stars) if (Math.abs(sx - x) + Math.abs(sy - y) < 2) c = [255, 255, 240];
    if (x > 92 && x < 108 && y > 250 && y < 430) c = [230, 225, 215];
    return c;
  });
}

// ---------- prose ----------
const SUBJECTS = ['the keeper', 'the old pilot', 'the harbor master', 'a fisherman', 'the ferry captain', 'the girl', 'her brother', 'the schoolteacher', 'the night watch', 'the widow at the inn', 'the boatwright', 'the doctor'];
const VERBS = ['watched', 'remembered', 'counted', 'mended', 'carried', 'ignored', 'followed', 'traced', 'repainted', 'questioned', 'buried', 'found'];
const OBJECTS = ['the tide tables', 'the brass lamp', 'a coil of tarred rope', 'the logbook', 'the storm shutters', 'the broken compass', 'a letter from the mainland', 'the signal flags', 'the long breakwater', 'the salt-stained charts', 'the bell on the point', 'the narrow stair'];
const ADVERBIALS = ['before the fog came in', 'while the gulls argued overhead', 'in the grey hour before dawn', 'without saying a word', 'as the lamp began to turn', 'long after the ferry had gone', 'when the wind shifted to the north', 'under the lee of the harbor wall', 'as if nothing had happened', 'for the third night running', 'until the kettle boiled dry', 'though no one had asked'];
const CLAUSES = ['and the sea kept its own counsel', 'but the water had already risen', 'so the boats stayed in', 'and nobody spoke of it again', 'yet the light still burned', 'which was how it had always been done', 'and the town pretended not to notice', 'because the winter had been long'];
const DIALOGUE = ['"Not tonight," she said.', '"The glass is falling," he said.', '"You will want a coat," said the keeper.', '"Was that the bell?"', '"Leave it until morning."', '"We should have gone back for him."'];
const REFRAINS = ['The lamp turned. The sea answered.', 'Nobody on the island owned a clock that told the truth.', 'Below the cliff, the water went on with its work.', 'It was the kind of quiet that meant weather.'];
const LINK_SENTENCES = ['As % records, the matter was not new.', 'It was the same story told in %.', 'Compare the account in %.', 'Nobody had forgotten %.', 'The keeper had written of it before, in %.', 'See %, where it first comes up.', 'This was what % had warned of.', 'The ledger in % says otherwise.'];
const SECTION_TITLES = ['The Tide Tables', 'Low Water', 'The Logbook', 'A Letter from the Mainland', 'Fog', 'The Bell on the Point', 'Night Watch', 'The Breakwater', 'Salt', 'Lamp Oil', 'The Ferry', 'Charts', 'The Inn', 'Storm Shutters', 'Notes'];
const TERMS = ['Mara Quill', 'Tobias Quill', 'Ellis Wren', 'Captain Dunmore', 'Hester Vane', 'Corin Ash', 'Old Sennet', 'Pell Harbor', 'Gannet Point', 'the Skerries', 'Saltmarsh Lane', 'the Lantern Inn', 'Breakwater Light', 'the Margery', 'Fennick Sound', 'Ida Marsh', 'Jonah Hale', 'Rook Island', 'the Weir', 'Dr. Ambrose', 'Widow Callan', 'Kittiwake Rocks', 'the Customs House', 'Saint Brannoc', 'Lowe Quay', 'Nell Pardoe', 'Amos Reddy', 'the Narrows', 'Cobb Street', 'the Signal Station', 'Ruth Ellery', 'Silas Venn', 'Thorn Cove', 'the Herring Market', 'Abel Crane', 'the Mainland', 'Ostrey Bank', 'the Chapel of Saint Brannoc', 'Ansel Moor', 'Bridie Kell'];

function prose(r, { terms, termRate }) {
  const pick = (a) => a[Math.floor(r() * a.length)];
  const termOr = (s) => (terms && r() < termRate ? `{{${pick(terms)}}}` : s);
  const sentence = () => {
    let s = `${termOr(pick(SUBJECTS))} ${pick(VERBS)} ${pick(OBJECTS)} ${pick(ADVERBIALS)}`;
    if (r() < 0.45) s += `, ${pick(CLAUSES)}`;
    if (r() < 0.2) s += ` near ${termOr('the harbor')}`;
    s = s[0].toUpperCase() + s.slice(1) + '.';
    if (r() < 0.08) s = s.replace(/ (\w+)\.$/, ' *$1*.');
    return s;
  };
  return { sentence, pick };
}

function chapter(r, { title, sectionCount, paragraphs, termRate, links, refrainRate }) {
  const { sentence, pick } = prose(r, { terms: TERMS, termRate });
  const out = [`# ${title}`, ''];
  const used = new Set();
  const sections = [];
  for (let s = 0; s < sectionCount; s++) {
    let t = pick(SECTION_TITLES);
    while (used.has(t)) t = pick(SECTION_TITLES);
    used.add(t);
    sections.push(t);
    out.push(`## ${t}`, '');
    for (let p = 0; p < paragraphs; p++) {
      const roll = r();
      if (roll < refrainRate) out.push(pick(REFRAINS));
      else if (roll < refrainRate + 0.06) out.push(pick(DIALOGUE));
      else if (roll < refrainRate + 0.09) out.push(`> ${sentence()}`, `> ${sentence()}`);
      else if (roll < refrainRate + 0.1) out.push('* * *');
      else {
        const n = 3 + Math.floor(r() * 4);
        const sentences = Array.from({ length: n }, sentence);
        if (links.length && r() < links.rate) {
          const [label, href] = links.next();
          sentences.splice(1, 0, pick(LINK_SENTENCES).replace('%', `[${label}](${href})`));
        }
        out.push(sentences.join(' '));
      }
      out.push('');
    }
  }
  return { text: out.join('\n'), sections };
}

function writeBook(dir, { meta, parts, sectionCount, paragraphs, termRate, linkTarget, refrainRate, seed }) {
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, 'book.json'), JSON.stringify(meta, null, 2) + '\n');
  const r = rng(seed);
  const summary = ['# Summary', ''];
  const chapters = [];
  for (const part of parts) {
    summary.push(`- [${part.title}](${part.path})`);
    chapters.push({ ...part, depth: 1 });
    for (const ch of part.children ?? []) {
      summary.push(`  - [${ch.title}](${ch.path})`);
      chapters.push({ ...ch, depth: 2 });
    }
  }
  writeFileSync(join(dir, 'SUMMARY.md'), summary.join('\n') + '\n');

  // first pass to learn section titles, then a second pass that links to earlier sections
  const known = [];
  let linksMade = 0;
  for (const [i, ch] of chapters.entries()) {
    const links = {
      length: known.length,
      rate: linkTarget.rate,
      next() {
        linksMade++;
        const [path, section] = known[Math.floor(r() * known.length)];
        const slug = section.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
        return [`“${section}”`, `${path}#${slug}`];
      },
    };
    const sc = ch.depth === 1 ? 1 : sectionCount;
    const pc = ch.depth === 1 ? 4 : paragraphs;
    const { text, sections } = chapter(r, { title: ch.title, sectionCount: sc, paragraphs: pc, termRate, links, refrainRate });
    mkdirSync(join(dir, ch.path, '..'), { recursive: true });
    writeFileSync(join(dir, ch.path), text);
    for (const s of sections) known.push([ch.path, s]);
  }
  return linksMade;
}

const P = JSON.parse(process.env.GEN_PARAMS ?? '{}');
const big = {
  sectionCount: P.sectionCount ?? 5,
  paragraphs: P.paragraphs ?? 22,
  termRate: P.termRate ?? 0.04,
  refrainRate: P.refrainRate ?? 0.03,
  linkTarget: { rate: P.linkRate ?? 0.03 },
};

const partNames = ['The Breakwater', 'Low Water', 'The Lantern Inn', 'Fog Season', 'The Narrows', 'Spring Tide'];
const chapterNames = [
  "The Keeper's Daughter", 'A Ferry in October', 'What the Gulls Knew', 'Tar and Salt', 'The Empty Mooring',
  'Ledger of Ships', 'A Coat Too Large', 'Under the Weir', 'The Doctor Calls', 'Signals',
  'Rooms Above the Bar', 'The Widow Callan', 'A Hand of Cards', 'Lamp Oil and Lies', 'Closing Time',
  'Grey Hour', 'The Bell Without a Rope', 'Charts and Soundings', 'A Boat Comes In', 'The Long Stair',
  'Passage', 'The Pilot', 'Kittiwake Rocks', 'The Mainland Letter', 'Slack Water',
  'High Water Mark', 'The Customs House', 'Saint Brannoc', 'The Last Ferry', 'Harbor Lights',
];
const harborParts = [{ title: 'Foreword', path: 'foreword.md' }];
partNames.forEach((name, p) => {
  harborParts.push({
    title: `Part ${p + 1}: ${name}`,
    path: `part-${p + 1}/index.md`,
    children: chapterNames.slice(p * 5, p * 5 + 5).map((title, c) => ({
      title,
      path: `part-${p + 1}/ch${String(p * 5 + c + 1).padStart(2, '0')}.md`,
    })),
  });
});
harborParts.push({ title: 'Afterword', path: 'afterword.md' });

const links = writeBook(join(root, 'samples/harbor-lights'), {
  meta: { title: 'Harbor Lights', author: 'Wren Ellery', cover: 'harbor-lights.png', language: 'en' },
  parts: harborParts, seed: 1729, ...big,
});

const small = (title, seed) => ({ sectionCount: 2, paragraphs: 6, termRate: 0.03, refrainRate: 0.03, linkTarget: { rate: 0.05 }, seed });
writeBook(join(root, 'samples/tidewater'), {
  meta: { title: 'Tidewater', author: 'Ansel Moor', cover: 'tidewater.png', language: 'en' },
  parts: [
    { title: 'The Estuary', path: 'estuary.md' },
    { title: 'Mudflats', path: 'mudflats.md' },
    { title: 'The Sluice Gate', path: 'sluice-gate.md' },
  ],
  ...small('Tidewater', 31),
});
writeBook(join(root, 'samples/quiet-hours'), {
  meta: { title: 'Quiet Hours', author: 'Bridie Kell', cover: 'quiet-hours.png', language: 'en' },
  parts: [
    { title: 'Midnight', path: 'midnight.md' },
    { title: 'Three in the Morning', path: 'three.md' },
    { title: 'First Light', path: 'first-light.md' },
  ],
  ...small('Quiet Hours', 47),
});

mkdirSync(join(root, 'covers'), { recursive: true });
writeFileSync(join(root, 'covers/harbor-lights.png'), cover(11, [18, 32, 64], [70, 110, 150]));
writeFileSync(join(root, 'covers/tidewater.png'), cover(12, [60, 80, 70], [150, 160, 120]));
writeFileSync(join(root, 'covers/quiet-hours.png'), cover(13, [20, 15, 40], [90, 60, 110]));
console.error(`harbor-lights links: ${links}`);
