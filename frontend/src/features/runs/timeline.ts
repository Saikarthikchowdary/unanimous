/**
 * A run's steps as a timeline (UI M7, a hard part: parallel steps shown clearly).
 *
 * The backend saves a checkpoint after every step: which steps had just finished ("after") and which
 * come next ("next"). Several names in "after" means those steps ran side by side; the backend also
 * says which of those parts worked (U-B15). So:
 *
 *   - one row per step, in order; a step's time is the gap since the checkpoint before it;
 *   - steps that ran side by side become ONE row holding its parts, each with its own result: a
 *     failed part is shown failed, and the parts that worked are still shown as done;
 *   - if the run stopped (failed or cancelled), the steps it was about to run are the failed or
 *     stopped row, followed by a row saying the rest waits until it is resumed;
 *   - every row knows the checkpoint before it, so you can replay or branch from that step.
 */
import type { Run, RunStep } from '../../api/types';

export type RowStatus = 'done' | 'partial' | 'failed' | 'running' | 'stopped' | 'waiting';

export interface TimelinePart {
  index: number;
  status: 'done' | 'failed' | 'running';
  error: string | null;
  attempts: number;
}

export interface TimelineRow {
  key: string;
  name: string;
  label: string;
  status: RowStatus;
  durationMs: number | null;
  parts: TimelinePart[] | null;
  /** the checkpoint just before this step: replaying or branching "from here" starts there */
  fromCheckpoint: string | null;
  note: string | null;
}

const LABELS: Record<string, string> = {
  parse: 'Read the transcript',
  analyze_segment: 'Analyse the transcript',
  gather: 'Gather decisions and actions',
  summarize: 'Write the summary',
  critique: 'Check the result',
  check: 'Check the result',
  revise: 'Revise',
  save: 'Save',
  gather_sources: 'Gather the sources',
  outline: 'Plan the slides',
  write_slide: 'Write the slides',
  collect: 'Collect the slides',
  render: 'Build the page',
  screen: 'Screen the email (hide private details)',
  understand: 'Understand the email',
  related: 'Look for related documents',
  draft: 'Write the draft',
  '(state changed by the user)': 'You changed the state',
  '(branch: state changed)': 'You changed the state',
};

export function stepLabel(name: string): string {
  return LABELS[name] ?? name.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

const RUNNING = new Set(['queued', 'running', 'retrying', 'cancelling']);
const START = new Set(['(start)', '__start__']);

function gap(a: string | undefined, b: string | undefined): number | null {
  if (!a || !b) return null;
  const ms = new Date(b).getTime() - new Date(a).getTime();
  return Number.isFinite(ms) && ms >= 0 ? ms : null;
}

function partsRow(
  names: string[],
  parts: TimelinePart[],
  base: Omit<TimelineRow, 'label' | 'parts' | 'status'>,
): TimelineRow {
  const failed = parts.filter((p) => p.status === 'failed').length;
  const running = parts.some((p) => p.status === 'running');
  return {
    ...base,
    label: `${stepLabel(names[0]!)} (${names.length} parts side by side)`,
    parts,
    status: running ? 'running' : failed === parts.length ? 'failed' : failed ? 'partial' : 'done',
  };
}

export function buildTimeline(run: Run, steps: RunStep[]): TimelineRow[] {
  const rows: TimelineRow[] = [];
  steps.forEach((step, k) => {
    if (k === 0 || step.after.every((n) => START.has(n))) return;
    const before = steps[k - 1];
    const base = {
      key: step.checkpoint_id,
      name: step.after[0]!,
      durationMs: gap(before?.created_at, step.created_at),
      fromCheckpoint: before?.checkpoint_id ?? null,
      note: null,
    };
    if (step.after.length > 1) {
      const parts: TimelinePart[] = step.after.map((_, i) => {
        const p = step.parts?.[i];
        return {
          index: i,
          status: p && !p.ok ? 'failed' : 'done',
          error: p?.error ?? null,
          attempts: p?.attempts ?? 1,
        };
      });
      rows.push(partsRow(step.after, parts, base));
    } else {
      rows.push({ ...base, label: stepLabel(step.after[0]!), status: 'done', parts: null });
    }
  });

  const last = steps[steps.length - 1];
  const next = last?.next.filter((n) => !START.has(n)) ?? [];
  if (last && next.length) {
    const stopped = run.status === 'failed' || run.status === 'cancelled';
    const going = RUNNING.has(run.status);
    if (stopped || going) {
      const status: RowStatus = going ? 'running' : run.status === 'failed' ? 'failed' : 'stopped';
      const base = {
        key: `next-${last.checkpoint_id}`,
        name: next[0]!,
        durationMs: null,
        fromCheckpoint: last.checkpoint_id,
        note: status === 'failed' ? run.error : status === 'stopped' ? 'Stopped by you' : null,
      };
      if (next.length > 1) {
        const parts: TimelinePart[] = next.map((_, i) => ({
          index: i,
          status: going ? 'running' : 'failed',
          error: going ? null : run.error,
          attempts: 1,
        }));
        rows.push({ ...partsRow(next, parts, base), status });
      } else {
        rows.push({ ...base, label: stepLabel(next[0]!), status, parts: null });
      }
      if (stopped) {
        rows.push({
          key: 'waiting',
          name: '(rest)',
          label: 'The remaining steps',
          status: 'waiting',
          durationMs: null,
          parts: null,
          fromCheckpoint: null,
          note: 'They run when you resume.',
        });
      }
    }
  }
  return rows;
}

export function formatDuration(ms: number | null): string {
  if (ms === null) return '';
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

/** Step-by-step for two runs: time and result per step, in the first run's order. */
export interface CompareRow {
  label: string;
  first: TimelineRow | null;
  second: TimelineRow | null;
  result: 'same' | 'changed' | 'only_first' | 'only_second' | 'reused';
}

export function compareTimelines(
  first: TimelineRow[],
  second: TimelineRow[],
  secondIsFork: boolean,
): CompareRow[] {
  const real = (rows: TimelineRow[]) => rows.filter((r) => r.status !== 'waiting');
  const a = real(first);
  const b = real(second);
  const used = new Set<number>();
  const rows: CompareRow[] = a.map((row) => {
    const i = b.findIndex((r, j) => !used.has(j) && r.name === row.name);
    if (i < 0) {
      // a replay starts after the steps it reuses: those are not run again
      return {
        label: row.label,
        first: row,
        second: null,
        result: secondIsFork && row.status === 'done' ? 'reused' : 'only_first',
      };
    }
    used.add(i);
    const other = b[i]!;
    return {
      label: row.label,
      first: row,
      second: other,
      result: other.status === row.status ? 'same' : 'changed',
    };
  });
  b.forEach((row, j) => {
    if (!used.has(j)) rows.push({ label: row.label, first: null, second: row, result: 'only_second' });
  });
  return rows;
}
