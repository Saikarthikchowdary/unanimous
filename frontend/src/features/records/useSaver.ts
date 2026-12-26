/**
 * Saving that never loses work and never saves twice.
 *  - Each save gets one Idempotency-Key. Every retry of that save sends the same key, so if an earlier
 *    try did reach the backend (and only the answer was lost) the backend replays its answer instead
 *    of doing the work again: no duplicate task or note.
 *  - Up to 3 tries when the backend is not reachable, slow or busy; waits 1 s, then 3 s.
 *  - "Changed elsewhere" (409) stops at once and is handed to the conflict screen.
 */
import { useCallback, useRef, useState } from 'react';
import { isApiProblem, type ApiProblem } from '../../api/problems';
import { useSaveRecordMutation, type Kind, type SaveArgs } from '../../api/recordsApi';
import type { Note, Task } from '../../api/types';

export const MAX_TRIES = 3;
export const retryDelays = { ms: [1_000, 3_000] };

export type SaveState =
  | { phase: 'idle' }
  | { phase: 'saving' }
  | { phase: 'retrying'; attempt: number }
  | { phase: 'saved'; at: number }
  | { phase: 'failed'; problem: ApiProblem }
  | { phase: 'conflict'; problem: ApiProblem };

export type SaveOutcome =
  { ok: true; record: Task | Note } | { ok: false; conflict: boolean; problem: ApiProblem };

const RETRYABLE = new Set(['unreachable', 'timeout', 'server', 'unavailable', 'rate_limited']);

function retryable(problem: ApiProblem): boolean {
  return RETRYABLE.has(problem.kind) || problem.code === 'request_in_progress';
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function newKey(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export function useSaver() {
  const [save] = useSaveRecordMutation();
  const [state, setState] = useState<SaveState>({ phase: 'idle' });
  // "Try again" with the very same change reuses the key: still no duplicate.
  const lastKey = useRef<{ fingerprint: string; key: string } | null>(null);

  const run = useCallback(
    async <K extends Kind>(args: Omit<SaveArgs<K>, 'idempotencyKey'>): Promise<SaveOutcome> => {
      const fingerprint = JSON.stringify([args.kind, args.id ?? null, args.version ?? null, args.values]);
      if (lastKey.current?.fingerprint !== fingerprint) lastKey.current = { fingerprint, key: newKey() };
      const idempotencyKey = lastKey.current.key;
      setState({ phase: 'saving' });
      for (let attempt = 1; ; attempt++) {
        try {
          const record = await save({ ...args, idempotencyKey } as SaveArgs<Kind>).unwrap();
          lastKey.current = null;
          setState({ phase: 'saved', at: Date.now() });
          return { ok: true, record };
        } catch (caught) {
          const problem: ApiProblem = isApiProblem(caught)
            ? caught
            : { kind: 'unknown', message: 'Not saved.' };
          if (problem.kind === 'conflict' && problem.code !== 'request_in_progress') {
            setState({ phase: 'conflict', problem });
            return { ok: false, conflict: true, problem };
          }
          if (!retryable(problem) || attempt >= MAX_TRIES) {
            setState({ phase: 'failed', problem });
            return { ok: false, conflict: false, problem };
          }
          setState({ phase: 'retrying', attempt: attempt + 1 });
          await wait(retryDelays.ms[attempt - 1] ?? 3_000);
        }
      }
    },
    [save],
  );

  return { state, save: run, setState };
}
