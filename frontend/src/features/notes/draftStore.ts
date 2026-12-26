/**
 * Unsaved note edits are also kept in this browser (localStorage) until the backend has them, so a
 * closed tab, a reload or a dead battery does not lose them. Removed as soon as the save succeeds.
 */
import type { NoteValues } from '../../api/types';

export interface Draft {
  version: number;
  values: NoteValues;
  at: number;
}
const key = (id: string) => `lumi.draft.note.${id}`;

export const drafts = {
  load(id: string): Draft | null {
    try {
      const text = localStorage.getItem(key(id));
      return text ? (JSON.parse(text) as Draft) : null;
    } catch {
      return null;
    }
  },
  save(id: string, draft: Draft) {
    try {
      localStorage.setItem(key(id), JSON.stringify(draft));
    } catch {
      /* storage full or off: the edit stays on screen */
    }
  },
  clear(id: string) {
    try {
      localStorage.removeItem(key(id));
    } catch {
      /* nothing to do */
    }
  },
};
