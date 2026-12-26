/** Small rules of the Documents screens, kept apart so they can be tested on their own. */
import type { ConflictSide, EvalRow, TurnData } from '../../api/types';
import { valuesIn } from '../../lib/marking';

/** A source name the backend accepts (letters, digits, - and _), not already used. */
export function sourceName(workspace: string, path: string, taken: string[]): string {
  const base =
    (path.split('/').pop() || workspace)
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 34) || 'folder';
  let name = base;
  for (let n = 2; taken.includes(name); n++) name = `${base}-${n}`;
  return name;
}

/** Nothing relevant enough was found by any search, and nothing was cited. */
export function couldNotFind(data: TurnData): 'not_found' | 'no_access' | null {
  const searches = data.searches ?? [];
  if (!searches.length || (data.cited ?? []).length) return null;
  if (searches.every((s) => s.no_access)) return 'no_access';
  return searches.every((s) => !s.enough) ? 'not_found' : null;
}

/** 'a', 'b' or null when we cannot tell (same date, no version). */
export function newerSide(a: ConflictSide, b: ConflictSide): 'a' | 'b' | null {
  const byDate = (a.modified ?? '').localeCompare(b.modified ?? '');
  if (byDate !== 0) return byDate > 0 ? 'a' : 'b';
  const byVersion = a.version_label.localeCompare(b.version_label, undefined, { numeric: true });
  if (byVersion !== 0 && a.version_label && b.version_label) return byVersion > 0 ? 'a' : 'b';
  return null;
}

/** The values one statement has and the other does not: those are what disagree. */
export function differing(one: string, other: string): string[] {
  const theirs = new Set(valuesIn(other));
  return valuesIn(one).filter((v) => !theirs.has(v));
}

export function found(row: EvalRow): boolean {
  if (row.leaks.length) return false;
  return row.kind === 'none' ? row.correct_none === true : (row.hit ?? 0) > 0;
}
