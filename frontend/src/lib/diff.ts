/**
 * Line diff and three-way merge, written by hand (small LCS). Used to compare two versions of a note
 * and to combine "yours" and "theirs" when a save lost the race.
 */
export type DiffLine = { type: 'same' | 'add' | 'del'; text: string };

export function diffLines(before: string, after: string): DiffLine[] {
  const a = before.split('\n');
  const b = after.split('\n');
  // Skip the common start and end, so long notes with a small change stay cheap.
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  const midA = a.slice(start, endA);
  const midB = b.slice(start, endB);
  const n = midA.length;
  const m = midB.length;
  const table: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      const row = table[i] as Uint32Array;
      row[j] =
        midA[i] === midB[j]
          ? (table[i + 1] as Uint32Array)[j + 1]! + 1
          : Math.max((table[i + 1] as Uint32Array)[j]!, row[j + 1]!);
    }
  }
  const out: DiffLine[] = a.slice(0, start).map((text) => ({ type: 'same', text }));
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (midA[i] === midB[j]) {
      out.push({ type: 'same', text: midA[i]! });
      i++;
      j++;
    } else if ((table[i + 1] as Uint32Array)[j]! >= (table[i] as Uint32Array)[j + 1]!)
      out.push({ type: 'del', text: midA[i++]! });
    else out.push({ type: 'add', text: midB[j++]! });
  }
  while (i < n) out.push({ type: 'del', text: midA[i++]! });
  while (j < m) out.push({ type: 'add', text: midB[j++]! });
  return out.concat(a.slice(endA).map((text) => ({ type: 'same', text })));
}

export function countChanges(lines: DiffLine[]) {
  return {
    added: lines.filter((l) => l.type === 'add').length,
    removed: lines.filter((l) => l.type === 'del').length,
  };
}

/** For each base line: what replaced it (a change), and what was inserted before it. */
interface Edits {
  /** replaced[i] = the lines that stand where base line i (and maybe more) stood; undefined = unchanged */
  hunks: { from: number; to: number; lines: string[] }[];
}

function edits(base: string[], other: string[]): Edits {
  const hunks: Edits['hunks'] = [];
  let baseIndex = 0;
  let current: { from: number; to: number; lines: string[] } | null = null;
  for (const line of diffLines(base.join('\n'), other.join('\n'))) {
    if (line.type === 'same') {
      if (current) {
        hunks.push(current);
        current = null;
      }
      baseIndex++;
    } else {
      current ??= { from: baseIndex, to: baseIndex, lines: [] };
      if (line.type === 'del') {
        baseIndex++;
        current.to = baseIndex;
      } else current.lines.push(line.text);
    }
  }
  if (current) hunks.push(current);
  return { hunks };
}

export interface MergeResult {
  text: string;
  clashes: number;
}

/**
 * Combine two edits of the same starting text. Changes to different lines are both kept. Where both
 * changed the same lines, both versions are kept, marked, and counted as a clash for the user to check.
 */
export function merge3(base: string, mine: string, theirs: string): MergeResult {
  if (mine === theirs) return { text: mine, clashes: 0 };
  if (mine === base) return { text: theirs, clashes: 0 };
  if (theirs === base) return { text: mine, clashes: 0 };
  const b = base.split('\n');
  const all = [
    ...edits(b, mine.split('\n')).hunks.map((h) => ({ ...h, who: 'mine' as const })),
    ...edits(b, theirs.split('\n')).hunks.map((h) => ({ ...h, who: 'theirs' as const })),
  ].sort((x, y) => x.from - y.from || x.to - y.to);
  const out: string[] = [];
  let clashes = 0;
  let at = 0;
  let k = 0;
  while (k < all.length) {
    const group = [all[k]!];
    let to = all[k]!.to;
    k++;
    while (
      k < all.length &&
      (all[k]!.from < to || (all[k]!.from === to && all[k]!.from === group[0]!.from))
    ) {
      to = Math.max(to, all[k]!.to);
      group.push(all[k]!);
      k++;
    }
    const from = group[0]!.from;
    out.push(...b.slice(at, from));
    const mineHunks = group.filter((h) => h.who === 'mine');
    const theirHunks = group.filter((h) => h.who === 'theirs');
    const side = (hunks: typeof group) => {
      const lines: string[] = [];
      let pos = from;
      for (const h of hunks) {
        lines.push(...b.slice(pos, h.from), ...h.lines);
        pos = h.to;
      }
      return lines.concat(b.slice(pos, to));
    };
    if (!mineHunks.length || !theirHunks.length) {
      out.push(...side(group));
    } else {
      const m = side(mineHunks);
      const t = side(theirHunks);
      if (m.join('\n') === t.join('\n')) out.push(...m);
      else {
        clashes++;
        out.push('<<<<<<< elsewhere', ...t, '=======', ...m, '>>>>>>> yours');
      }
    }
    at = to;
  }
  out.push(...b.slice(at));
  return { text: out.join('\n'), clashes };
}
