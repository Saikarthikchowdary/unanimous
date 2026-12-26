/**
 * Marking the matching text inside a passage (UI M6, a "hard part").
 *
 * The answer says "The Alpha budget is $1.4M [S1]". Source 1 is a passage that can be long. We mark:
 *
 *   level 1  the sentence(s) of the passage that match best, so the claim is read in its context;
 *   level 2  inside them, the exact values (amounts, dates, numbers) and words the answer used.
 *
 * "Match best": each passage sentence scores 3 for every value it shares with the answer's sentence
 * and 1 for every other word it shares. The best sentence is marked, and any other that scores
 * nearly as well (75 %). Nothing is marked when nothing is shared: we never pretend to have found it.
 * Values are compared without spaces, commas and case, so "$1,400,000" and "$1400000" match.
 * The answer's words come from the sentences that cite this source; if none does, from the question.
 */

export type Level = 0 | 1 | 2;
export interface Piece {
  text: string;
  level: Level;
}

const STOP = new Set(
  (
    'the and for are was were has have had not but with this that from into about what which who whom ' +
    'when where why how all any can could did does doing done than then them they their there these ' +
    'those our ours your yours its his her she him you will would should shall may might must said says ' +
    'say also only very just more most some such each both other over under after before same been being ' +
    'source sources document documents'
  ).split(' '),
);

const VALUE =
  /(?:[$₹€£]\s?)?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|percent|[kmb]\b|million|billion|lakhs?|crores?|days?|weeks?|months?|years?|hours?))?/gi;
const WORD = /[\p{L}][\p{L}'-]{2,}/gu;
const CITE = /\[S(\d+)\]/g;
const LONG = 300;
const CONTEXT = 60;

export function normaliseValue(value: string): string {
  return value.toLowerCase().replace(/[\s,]/g, '');
}

export function valuesIn(text: string): string[] {
  return [...text.matchAll(VALUE)].map((m) => normaliseValue(m[0])).filter((v) => /\d/.test(v));
}

export function wordsIn(text: string): string[] {
  return [...text.replace(VALUE, ' ').matchAll(WORD)]
    .map((m) => m[0].toLowerCase())
    .filter((w) => !STOP.has(w));
}

/** The answer's sentences that cite source n, without the [S..] marks. */
export function citingText(reply: string, n: number): string {
  return reply
    .split(/(?<=[.!?])\s+|\n+/)
    .filter((sentence) => [...sentence.matchAll(CITE)].some((m) => Number(m[1]) === n))
    .map((sentence) => sentence.replace(CITE, ' '))
    .join(' ');
}

interface Span {
  start: number;
  end: number;
}

function sentenceSpans(text: string): Span[] {
  const spans: Span[] = [];
  for (const m of text.matchAll(/[^.!?\n]+(?:[.!?]+|$)/gm)) {
    const raw = m[0];
    const lead = raw.length - raw.trimStart().length;
    const start = (m.index ?? 0) + lead;
    const end = (m.index ?? 0) + raw.trimEnd().length;
    if (end > start) spans.push({ start, end });
  }
  return spans;
}

/** Joins "1.4" back together: a full stop between digits does not end a sentence. */
function mergeDecimals(text: string, spans: Span[]): Span[] {
  const merged: Span[] = [];
  for (const span of spans) {
    const last = merged[merged.length - 1];
    if (last && /\d\.$/.test(text.slice(last.start, last.end)) && /^\d/.test(text.slice(span.start))) {
      last.end = span.end;
    } else merged.push({ ...span });
  }
  return merged;
}

export function markPassage(passage: string, clue: string): Piece[] {
  const wantedValues = new Set(valuesIn(clue));
  const wantedWords = new Set(wordsIn(clue));
  const levels = new Uint8Array(passage.length);
  const spans = mergeDecimals(passage, sentenceSpans(passage));
  const scored = spans.map((span) => {
    const text = passage.slice(span.start, span.end);
    const values = new Set(valuesIn(text).filter((v) => wantedValues.has(v)));
    const words = new Set(wordsIn(text).filter((w) => wantedWords.has(w)));
    return { span, score: 3 * values.size + words.size, values: values.size };
  });
  const best = Math.max(0, ...scored.map((s) => s.score));
  if (best >= 2 || scored.some((s) => s.values > 0)) {
    for (const { span, score } of scored) {
      if (score === 0 || score < best * 0.75) continue;
      const inside = passage.slice(span.start, span.end);
      const hits: Span[] = [];
      for (const m of inside.matchAll(VALUE)) {
        if (wantedValues.has(normaliseValue(m[0]))) {
          const at = span.start + (m.index ?? 0);
          hits.push({ start: at, end: at + m[0].trimEnd().length });
        }
      }
      for (const m of inside.matchAll(WORD)) {
        if (wantedWords.has(m[0].toLowerCase())) {
          const at = span.start + (m.index ?? 0);
          hits.push({ start: at, end: at + m[0].length });
        }
      }
      // a "sentence" can be very long (a table row, text without full stops): then only the part
      // around the hits is marked, so the eye still lands on the right place
      let { start, end } = span;
      if (end - start > LONG && hits.length) {
        start = Math.max(start, Math.min(...hits.map((h) => h.start)) - CONTEXT);
        end = Math.min(end, Math.max(...hits.map((h) => h.end)) + CONTEXT);
      }
      levels.fill(1, start, end);
      for (const hit of hits) levels.fill(2, hit.start, hit.end);
    }
  }
  const pieces: Piece[] = [];
  let from = 0;
  for (let i = 1; i <= passage.length; i++) {
    if (i === passage.length || levels[i] !== levels[from]) {
      pieces.push({ text: passage.slice(from, i), level: (levels[from] ?? 0) as Level });
      from = i;
    }
  }
  return pieces.filter((p) => p.text);
}

export const hasMarks = (pieces: Piece[]) => pieces.some((p) => p.level > 0);

/** A short window of the passage around the first marked part (for the source list). */
export function window(pieces: Piece[], around = 90): Piece[] {
  const total = pieces.reduce((n, p) => n + p.text.length, 0);
  let at = 0;
  let first = -1;
  for (const p of pieces) {
    if (p.level > 0) {
      first = at;
      break;
    }
    at += p.text.length;
  }
  const start = first < 0 ? 0 : Math.max(0, first - around);
  const end = Math.min(total, (first < 0 ? 0 : first) + around * 2);
  const out: Piece[] = [];
  let pos = 0;
  for (const p of pieces) {
    const a = Math.max(start, pos);
    const b = Math.min(end, pos + p.text.length);
    if (b > a) out.push({ text: p.text.slice(a - pos, b - pos), level: p.level });
    pos += p.text.length;
  }
  if (start > 0) out.unshift({ text: '…', level: 0 });
  if (end < total) out.push({ text: '…', level: 0 });
  return out;
}

/** For each piece: the number of the marked region it starts (0, 1, ...), or undefined. */
export function matchStarts(pieces: Piece[]): (number | undefined)[] {
  let count = 0;
  return pieces.map((p, i) => (p.level > 0 && (pieces[i - 1]?.level ?? 0) === 0 ? count++ : undefined));
}
