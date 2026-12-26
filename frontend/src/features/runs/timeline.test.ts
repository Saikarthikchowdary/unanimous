import { describe, expect, it } from 'vitest';
import type { Run, RunStep } from '../../api/types';
import { buildTimeline, compareTimelines } from './timeline';

const at = (s: number) => new Date(Date.UTC(2026, 2, 3, 21, 14, s)).toISOString();
const step = (
  number: number,
  after: string[],
  next: string[],
  seconds: number,
  extra: Partial<RunStep> = {},
): RunStep => ({
  number,
  checkpoint_id: `cp${number}`,
  after,
  next,
  created_at: at(seconds),
  source: 'loop',
  keys: [],
  ...extra,
});
const run = (status: Run['status'], error: string | null = null) => ({ status, error }) as Run;

const parallel = ['analyze_segment', 'analyze_segment', 'analyze_segment'];
const steps = [
  step(0, ['(start)'], ['__start__'], 0),
  step(1, ['__start__'], ['parse'], 0),
  step(2, ['parse'], parallel, 1),
  step(3, parallel, ['gather'], 5, {
    parts: [
      { index: 0, ok: true, error: null, kind: null, attempts: 1 },
      {
        index: 1,
        ok: false,
        error: 'the model did not answer within 30 seconds',
        kind: 'timeout',
        attempts: 2,
      },
      { index: 2, ok: true, error: null, kind: null, attempts: 1 },
    ],
  }),
];

describe('the run timeline', () => {
  it('puts parts that ran side by side in one row, and a failed part does not hide the others', () => {
    const rows = buildTimeline(run('failed', 'only 2 of 3 parts worked'), steps);
    expect(rows.map((r) => [r.label, r.status])).toEqual([
      ['Read the transcript', 'done'],
      ['Analyse the transcript (3 parts side by side)', 'partial'],
      ['Gather decisions and actions', 'failed'],
      ['The remaining steps', 'waiting'],
    ]);
    const group = rows[1]!;
    expect(group.parts!.map((p) => p.status)).toEqual(['done', 'failed', 'done']);
    expect(group.parts![1]!.error).toContain('30 seconds');
    expect(group.durationMs).toBe(4000);
    expect(group.fromCheckpoint).toBe('cp2'); // replaying "from here" starts before this step
    expect(rows[2]!.note).toBe('only 2 of 3 parts worked');
  });

  it('shows the parts as running while they run, and nothing waiting', () => {
    const rows = buildTimeline(run('running'), steps.slice(0, 3));
    expect(rows.at(-1)!.status).toBe('running');
    expect(rows.at(-1)!.parts!.every((p) => p.status === 'running')).toBe(true);
  });

  it('compares a replay step by step: reused, changed and new steps', () => {
    const original = buildTimeline(run('failed', 'x'), steps);
    const replay = buildTimeline(run('succeeded'), [
      step(0, ['(start)'], ['gather'], 10),
      step(1, ['gather'], ['summarize'], 12),
      step(2, ['summarize'], [], 13),
    ]);
    const rows = compareTimelines(original, replay, true);
    expect(rows.map((r) => [r.label, r.result])).toEqual([
      ['Read the transcript', 'reused'],
      ['Analyse the transcript (3 parts side by side)', 'only_first'],
      ['Gather decisions and actions', 'changed'],
      ['Write the summary', 'only_second'],
    ]);
  });
});
