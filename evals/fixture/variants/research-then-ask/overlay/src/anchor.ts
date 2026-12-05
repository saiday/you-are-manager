import { pbkdf2Sync } from 'node:crypto';

const ROUNDS = 9000;

/**
 * Hands out the ids of heading and index-term anchors. Ids are opaque, so that a
 * link to a passage shared before the book is out does not give away the heading
 * or term it points at; headings and terms are short enough to guess, hence the
 * key stretching. Each id is salted with the one before it, which keeps repeated
 * headings and terms apart, so ids must be taken in reading order through the
 * whole book, starting from the same seed.
 */
export class AnchorIds {
  private last: string;

  constructor(seed: string) {
    this.last = seed;
  }

  /** `kind` is "h" for a heading, "t" for an index term. */
  next(kind: 'h' | 't', text: string): string {
    this.last = kind + pbkdf2Sync(text, this.last, ROUNDS, 6, 'sha256').toString('hex');
    return this.last;
  }
}
