import type { Job, JobKind, Notification } from '../../api/types';
import { fullDateTime } from '../../lib/tz';
import type { Tone } from '../../components/Banner';

/** The backend sorts by priority number: smaller runs first (high 10, normal 50, low 90). */
export function priorityLabel(priority: number): 'High' | 'Normal' | 'Low' {
  if (priority <= 10) return 'High';
  if (priority <= 50) return 'Normal';
  return 'Low';
}

export type JobTab = 'all' | 'running' | 'waiting' | 'failed' | 'finished' | 'dead';

export const TABS: { id: JobTab; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'running', label: 'Running' },
  { id: 'waiting', label: 'Waiting' },
  { id: 'failed', label: 'Failed' },
  { id: 'finished', label: 'Finished' },
  { id: 'dead', label: 'Dead list' },
];

/** A waiting job that already failed once is "retrying": it counts as failed until it works. */
export const isRetrying = (job: Job) =>
  job.status === 'queued' && job.attempts > 0 && Boolean(job.last_error);

export function inTab(job: Job, tab: JobTab): boolean {
  switch (tab) {
    case 'all':
      return true;
    case 'running':
      return job.status === 'running';
    case 'waiting':
      return job.status === 'queued';
    case 'failed':
      return isRetrying(job) || job.status === 'dead';
    case 'finished':
      return job.status === 'succeeded' || job.status === 'cancelled' || job.status === 'dropped';
    case 'dead':
      return job.status === 'dead';
  }
}

export function statusLabel(job: Job): { text: string; tone: Tone } {
  if (job.status === 'running') return { text: job.cancel_requested ? 'Stopping' : 'Running', tone: 'info' };
  if (isRetrying(job)) return { text: 'Retrying', tone: 'warn' };
  switch (job.status) {
    case 'queued':
      return { text: 'Waiting', tone: 'neutral' };
    case 'succeeded':
      return { text: 'Finished', tone: 'success' };
    case 'dead':
      return { text: 'Gave up', tone: 'error' };
    case 'cancelled':
      return { text: 'Cancelled', tone: 'neutral' };
    case 'dropped':
      return { text: 'Dropped', tone: 'neutral' };
  }
  return { text: job.status, tone: 'neutral' };
}

export const canCancel = (job: Job) =>
  (job.status === 'queued' || job.status === 'running') && !job.cancel_requested;
export const canRetry = (job: Job) =>
  job.status === 'dead' || job.status === 'cancelled' || job.status === 'dropped';

/** 0..100, or null when the job cannot say how much is left. */
export function percent(job: Job): number | null {
  if (job.status === 'succeeded') return 100;
  const p = job.progress;
  if (!p || !p.total) return null;
  return Math.max(0, Math.min(100, Math.round((p.done / p.total) * 100)));
}

/** "about 2 min left", from the speed so far. null until there is enough to judge (stretch goal). */
export function timeLeft(job: Job, now: number): string | null {
  const p = job.progress;
  if (job.status !== 'running' || !p || !p.total || !job.started_at || p.done <= 0 || p.done >= p.total)
    return null;
  const elapsed = now - Date.parse(job.started_at);
  if (elapsed < 2_000) return null;
  const left = ((p.total - p.done) * elapsed) / p.done;
  return `about ${duration(left)} left`;
}

export function duration(ms: number): string {
  const s = Math.max(1, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const min = Math.round(s / 60);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  return `${h} h ${min % 60} min`;
}

/** The subline under a job: why it waits, how it failed, or how far it got. */
export function jobSubline(job: Job, now: number, retryBase = 30): string {
  if (job.status === 'dead') {
    return `Gave up after ${job.attempts} ${job.attempts === 1 ? 'try' : 'tries'}. Moved to the dead list.`;
  }
  if (isRetrying(job)) {
    const wait = Date.parse(job.run_at) - now;
    const steps = [1, 2, 4].map((x) => `${retryBase * x} s`).join(', ');
    return `${wait > 0 ? `Next try in ${duration(wait)}` : 'Trying again now'} · waits ${steps}…`;
  }
  if (job.status === 'queued' && Date.parse(job.run_at) > now)
    return `Starts in ${duration(Date.parse(job.run_at) - now)}`;
  if (job.note) return job.note;
  if (job.progress?.message) return job.progress.message;
  return '';
}

export function kindName(kind: string, kinds: JobKind[] | undefined): string {
  const found = kinds?.find((k) => k.kind === kind);
  if (!found) return kind;
  const d = found.description;
  return d.charAt(0).toUpperCase() + d.slice(1);
}

export const MISSED_RULE: Record<string, string> = {
  run_late: 'Run late if missed',
  merge: 'Merge if several missed',
  drop: 'Drop if missed',
};

// ---------------- missed work ----------------

export interface MissedItem {
  key: string;
  text: string;
  at: string;
}

/** What was missed while the computer was off, and what happened to it. */
export function missedWork(notes: Notification[], jobs: Job[], zone: string): MissedItem[] {
  const items: MissedItem[] = [];
  for (const n of notes) {
    const merged = n.data.merged as { count: number; first: string; last: string } | null | undefined;
    if (merged) {
      items.push({
        key: `n${n.id}`,
        at: n.created_at,
        text: `"${n.title}" was missed ${merged.count} times while off (${merged.first} to ${merged.last}). Shown once, at ${fullDateTime(n.created_at, zone)}.`,
      });
    } else if (n.late_seconds !== null && n.late_seconds > 60 && n.due_at) {
      items.push({
        key: `n${n.id}`,
        at: n.created_at,
        text: `"${n.title}" was due ${fullDateTime(n.due_at, zone)}. It ran ${duration(n.late_seconds * 1000)} late, at ${fullDateTime(n.created_at, zone)}.`,
      });
    }
  }
  for (const j of jobs) {
    if (j.status === 'dropped') {
      items.push({
        key: `j${j.id}`,
        at: j.finished_at ?? j.created_at,
        text: `${j.kind} (job #${j.id}) was dropped: ${j.note ?? 'missed while off'}.`,
      });
    }
  }
  return items.sort((a, b) => b.at.localeCompare(a.at));
}
