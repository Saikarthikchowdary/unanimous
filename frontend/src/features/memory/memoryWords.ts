import type { Memory } from '../../api/types';
import type { Tone } from '../../components/Banner';

export type MemoryGroup = 'all' | 'used' | 'conflict' | 'merged' | 'dropped';

/** how a memory's status reads to a person */
export function memoryState(m: Memory): { group: Exclude<MemoryGroup, 'all'>; words: string; tone: Tone } {
  if (m.status === 'needs_review' || m.flags.some((f) => f.kind === 'conflicting_fact')) {
    return { group: 'conflict', words: 'Needs your choice', tone: 'warn' };
  }
  if (m.status === 'merged') return { group: 'merged', words: 'Merged into another', tone: 'neutral' };
  if (m.status === 'superseded')
    return { group: 'dropped', words: 'Dropped: replaced by a newer fact', tone: 'neutral' };
  if (m.status === 'expired') return { group: 'dropped', words: 'Dropped: out of date', tone: 'neutral' };
  if (m.status === 'stale')
    return { group: 'dropped', words: 'Dropped: not seen for a long time', tone: 'neutral' };
  return {
    group: 'used',
    words: m.merged_from.length ? `Merged from ${m.merged_from.length + 1}` : 'Used',
    tone: 'success',
  };
}

export function matchesMemory(m: Memory, search: string, group: MemoryGroup): boolean {
  if (group !== 'all' && memoryState(m).group !== group) return false;
  const q = search.trim().toLowerCase();
  if (!q) return true;
  return [m.content, m.subject, m.category, m.source_quote].some((t) => (t ?? '').toLowerCase().includes(q));
}
