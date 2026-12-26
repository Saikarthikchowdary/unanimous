import { useState } from 'react';
import { recordsApi, type Kind } from '../../api/recordsApi';
import { useAppDispatch } from '../../app/hooks';
import type { ConflictInfo } from './ConflictDialog';

/** Loads what the conflict screen needs: the version saved elsewhere, and the version the user started from. */
export function useConflictLoader(kind: Kind) {
  const dispatch = useAppDispatch();
  const [info, setInfo] = useState<ConflictInfo | null>(null);

  const load = async (id: string, startedFrom: number, mine: Record<string, unknown>) => {
    const current =
      kind === 'tasks'
        ? await dispatch(recordsApi.endpoints.getTask.initiate(id, { forceRefetch: true }))
        : await dispatch(recordsApi.endpoints.getNote.initiate(id, { forceRefetch: true }));
    const history = await dispatch(
      recordsApi.endpoints.getHistory.initiate({ kind, id }, { forceRefetch: true }),
    );
    const theirs = current.data as unknown as ConflictInfo['theirs'] | undefined;
    if (!theirs) return null;
    const base = history.data?.find((entry) => entry.version === startedFrom)?.snapshot ?? null;
    const next = { startedFrom, base, mine, theirs };
    setInfo(next);
    return next;
  };

  return { info, load, clear: () => setInfo(null) };
}
