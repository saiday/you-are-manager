# Quire

Quire exports a book written in Markdown to a single self-contained HTML file: cover page, title page, table of contents, chapters and an index.

## Setup

Requires Node 24 or later. Node runs the TypeScript sources directly; TypeScript itself is only used for the type check.

```sh
npm ci
```

## Usage

```sh
node src/cli.ts <book-dir> [-o out.html] [--cover-base URL] [--verbose]
npm run export          # exports samples/harbor-lights to dist/harbor-lights.html
```

`--verbose` prints how long each step took and a few counters.

## Book layout

```
my-book/
  book.json       {"title": ..., "author": ..., "cover": "my-book.png", "language": "en"}
  SUMMARY.md      table of contents
  *.md            chapters
```

`SUMMARY.md` is a nested list of links, two spaces of indentation per level:

```md
# Summary

- [Part One](part-1/index.md)
  - [The First Chapter](part-1/ch01.md)
```

Chapters use a small Markdown subset: headings, paragraphs, `*emphasis*`, `**strong**`, `` `code` ``, block quotes, lists, rules (`* * *`) and fenced code.

- Link to another chapter with its path as listed in `SUMMARY.md`, optionally with a heading: `[the storm](part-2/ch07.md#the-storm)`. Links that match no chapter or heading fail the export.
- Mark index terms with `{{Term}}`. The index lists every term alphabetically, ignoring case, with links to each place it appears.

## Covers

`book.json` names the cover image by file name. The export downloads it from a cover server (`--cover-base`) and embeds it in the HTML. Without `--cover-base`, Quire serves the PNG files in `covers/` on a local port for the duration of the run.

## Pipeline

| Step | Module | Does |
|---|---|---|
| load | `src/book.ts`, `src/toc.ts` | reads `book.json`, parses `SUMMARY.md`, reads the chapters |
| cover | `src/cover.ts`, `src/download.ts` | downloads the cover and builds the cover page |
| process | `src/process.ts`, `src/markdown.ts` | renders chapters, resolves links between chapters, builds the index |
| assemble | `src/assemble.ts` | joins everything into one document and checks in-book links |

## Development

```sh
npm test            # unit tests
npm run typecheck   # tsc --noEmit
```

Samples live in `samples/`; their covers in `covers/`.
