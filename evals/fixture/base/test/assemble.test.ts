import { test } from 'node:test';
import assert from 'node:assert/strict';
import { checkAnchors } from '../src/assemble.ts';

test('accepts links whose targets exist', () => {
  checkAnchors('<a href="#a">x</a> <h1 id="a">A</h1>');
});

test('reports links whose targets are missing', () => {
  assert.throws(() => checkAnchors('<a href="#a">x</a> <a href="#b">y</a> <h1 id="a">A</h1>'), /broken in-book links: b/);
});
