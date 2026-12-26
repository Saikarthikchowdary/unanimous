# UI M2: tasks, notes and history

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| Task list and note list with search, sort, filters and paging, done by the backend | `features/tasks/TasksScreen.tsx`, `features/notes/NotesScreen.tsx`, `api/recordsApi.ts`; backend `GET /tasks`, `/notes` (gap U-B5) | `TasksScreen.test.tsx`, `NotesScreen.test.tsx`, `tests/test_api_browse.py` |
| Create and edit forms that check the input before sending | `features/tasks/TaskEditor.tsx` (React Hook Form + Zod), `features/notes/NoteEditor.tsx` | "checks the input before sending anything" |
| Note history: older versions, compare two side by side, restore one | `features/notes/NoteHistory.tsx`, `lib/diff.ts` | "history: compares two versions and restores one" |
| A view for deleted and old items, with a way back | Trash views in both lists, Undo toast on delete (gap U25) | "the trash lists deleted notes…", "delete goes to the trash, and Undo…" |
| A "changed elsewhere" screen: keep yours, take theirs or combine | `features/records/ConflictDialog.tsx`, `conflictPlan.ts`, `lib/diff.ts` (`merge3`) | Meera's test, "Take theirs" test |
| A retried save never creates a duplicate | `features/records/useSaver.ts` (one Idempotency-Key per save) | "a retried save never makes a duplicate…" |

## The hard parts

**The conflict screen.** It says in one sentence what happened: "You edited version 1. While you were editing, version 2 was saved. Nothing has been overwritten." It shows only the fields that clash, yours and theirs side by side, and gives three buttons. A change to a different field never reaches this screen, because the backend merges it.

**Thousands of items.** `components/VirtualList.tsx` puts only the rows in view (plus 6 on each side) in the page. Every row has the same height, so the list knows where each row goes without measuring. A test loads 3,000 tasks and checks that fewer than 40 rows are in the page.

**Meera on the train.** She edits a note. The autosave fails because the signal drops, so it retries with the same key. Meanwhile her laptop saves an older copy with a change to another line. The retry reaches the backend, which answers 409 for the same field. The conflict screen opens. She presses Combine: both changes are kept, because they are on different lines, and the result is saved as version 3. The test does exactly this.
