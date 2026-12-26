import { describe, expect, it } from 'vitest';
import { citingText, markPassage, normaliseValue, window } from './marking';

const marked = (text: string, clue: string, level = 2) =>
  markPassage(text, clue)
    .filter((p) => p.level >= level)
    .map((p) => p.text);

describe('marking the matching text', () => {
  it('marks the sentence that matches and the value inside it, in a long passage', () => {
    const filler = 'The team met every Monday to talk about hiring and the office move. '.repeat(40);
    const passage = `${filler}After the February review the total approved budget is $1.4M, of which cloud is $420k. ${filler}`;
    const pieces = markPassage(passage, 'The most recent source says the Alpha budget is $1.4M.');
    const sentence = pieces
      .filter((p) => p.level >= 1)
      .map((p) => p.text)
      .join('');
    expect(sentence).toBe(
      'After the February review the total approved budget is $1.4M, of which cloud is $420k.',
    );
    expect(marked(passage, 'the Alpha budget is $1.4M')).toEqual(['budget', '$1.4M']);
    expect(pieces.map((p) => p.text).join('')).toBe(passage); // nothing lost or added
  });

  it('compares values without commas, spaces or case', () => {
    expect(normaliseValue('$1,400,000')).toBe(normaliseValue('$1400000'));
    expect(marked('Annual leave is 24 Days per year.', 'You get 24 days')).toContain('24 Days');
  });

  it('marks nothing rather than pretend, when nothing is shared', () => {
    expect(marked('Refunds take 7 working days.', 'office wifi password', 1)).toEqual([]);
  });

  it('takes the answer words from the sentences that cite this source', () => {
    const reply = 'The 2026 policy says 24 days [S1]. The 2025 one said 20 days [S2].';
    expect(citingText(reply, 2)).toContain('The 2025 one said 20 days');
    expect(citingText(reply, 2)).not.toContain('2026');
    expect(citingText(reply, 3)).toBe('');
  });

  it('marks only the part around the hits in a very long sentence', () => {
    const passage = `${'word '.repeat(150)}the approved budget is $1.4M ${'word '.repeat(150)}`;
    const level1 = markPassage(passage, 'approved budget $1.4M').filter((p) => p.level >= 1);
    const length = level1.reduce((n, p) => n + p.text.length, 0);
    expect(length).toBeLessThan(200);
  });

  it('shows a short window around the first mark', () => {
    const passage = `${'Other words here. '.repeat(30)}The budget is $1.2M for the platform. ${'More. '.repeat(60)}`;
    const text = window(markPassage(passage, 'budget $1.2M'), 30)
      .map((p) => p.text)
      .join('');
    expect(text.startsWith('…')).toBe(true);
    expect(text).toContain('$1.2M');
    expect(text.length).toBeLessThan(120);
  });
});
