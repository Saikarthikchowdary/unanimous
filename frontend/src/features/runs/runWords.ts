import type { Run, RunStatus } from '../../api/types';
import type { Tone } from '../../components/Banner';

export const KIND_LABEL: Record<Run['kind'], string> = {
  meeting: 'Meeting notes',
  presentation: 'Presentation',
  email: 'Email draft',
};

export const STATUS_WORDS: Record<RunStatus, [string, Tone]> = {
  queued: ['Waiting', 'neutral'],
  running: ['Running', 'info'],
  retrying: ['Trying again', 'warn'],
  cancelling: ['Stopping', 'warn'],
  succeeded: ['Done', 'success'],
  partial: ['Partly failed', 'warn'],
  failed: ['Failed', 'error'],
  cancelled: ['Stopped', 'neutral'],
};

export const shortId = (id: string) => id.slice(0, 6);

export function runSeconds(run: Pick<Run, 'started_at' | 'finished_at'>): number | null {
  if (!run.started_at || !run.finished_at) return null;
  const ms = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
  return Number.isFinite(ms) ? ms / 1000 : null;
}

export function runTitle(run: Run): string {
  const out = run.output ?? {};
  const title = (out.title as string | undefined) || (run.input.title as string | undefined);
  return run.label || title || KIND_LABEL[run.kind];
}

/** the first lines of what the run was given (a transcript, a message or a topic) */
export function inputPreview(run: Run, lines = 4): string {
  const i = run.input;
  const text = String(
    i.transcript || i.message || i.topic || (i.path ? `${i.workspace}/${i.path}` : '') || '',
  );
  return text.split('\n').filter(Boolean).slice(0, lines).join('\n');
}
