import { merge3 } from '../../lib/diff';

export interface FieldSpec {
  name: string;
  label: string;
  /** long text: combined line by line */
  text?: boolean;
  show?: (value: unknown) => string;
}

type Values = Record<string, unknown>;

export interface ConflictInfo {
  /** the version the user started editing from */
  startedFrom: number;
  /** that version as it was (from the history); null if it could not be loaded */
  base: Values | null;
  /** the user's unsaved values (only fields they changed) */
  mine: Values;
  /** the version saved elsewhere, as it is now */
  theirs: Values & { version: number; updated_at?: string };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
export const display = (spec: FieldSpec, value: unknown) =>
  spec.show
    ? spec.show(value)
    : value === null || value === undefined || value === ''
      ? '(empty)'
      : String(value);

/** Which fields both sides changed, and what "Combine" would give. */
export function planConflict(fields: FieldSpec[], info: ConflictInfo) {
  const clashing = fields.filter((f) => f.name in info.mine && !same(info.mine[f.name], info.theirs[f.name]));
  const combined: Values = { ...info.mine };
  let linesToCheck = 0;
  const notes: string[] = [];
  for (const field of clashing) {
    const base = info.base?.[field.name];
    if (field.text && typeof base === 'string') {
      const result = merge3(base, String(info.mine[field.name] ?? ''), String(info.theirs[field.name] ?? ''));
      combined[field.name] = result.text;
      linesToCheck += result.clashes;
      notes.push(
        result.clashes
          ? `${field.label.toLowerCase()}: both kept where you both changed it`
          : `${field.label.toLowerCase()}: both changes kept`,
      );
    } else {
      notes.push(`${field.label.toLowerCase()} from yours`);
    }
  }
  return { clashing, combined, linesToCheck, notes };
}
