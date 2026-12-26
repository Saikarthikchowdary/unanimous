# Lumi — the user interface

A React + TypeScript web app for the Local Desktop Assistant backend in this repository. It runs in your browser and talks only to your own backend on this computer.

## Run it

```powershell
# 1. the backend (from the repository root, with the venv active)
assistant serve                       # prints its address, normally http://127.0.0.1:8765
assistant token                       # shows the API token to paste into the UI

# 2. the UI (in another terminal)
cd frontend
npm install
npm run dev                           # http://127.0.0.1:5173
```

Open http://127.0.0.1:5173, enter `127.0.0.1:8765` and the token, and press Connect.

The backend only accepts browser calls from the addresses in `cors_origins` (default: the dev server at 5173). To try the built app with `npm run build` and `npm run preview` (port 4173), add `"http://127.0.0.1:4173"` to `cors_origins` in `config.toml` and restart the backend.

## Check it

| Command             | What it does                                                        |
| ------------------- | ------------------------------------------------------------------- |
| `npm run typecheck` | TypeScript, strict                                                  |
| `npm run lint`      | ESLint. It also blocks forbidden libraries (axios, lodash, moment…) |
| `npm run test`      | Vitest + Testing Library + MSW. No backend, LLM or internet needed  |
| `npm run check`     | all three                                                           |
| `npm run build`     | production build in `dist/`, with a Content-Security-Policy         |

## How it is put together

```
src/
  api/          the one way to call the backend: client.ts (token, timeout, cancel, errors),
                problems.ts (plain-words errors), types.ts (hand-written), lumiApi.ts (RTK Query);
                one file of endpoints per area, e.g. workflowsApi.ts (runs, meetings, memory), trustApi.ts (M8)
  app/          store, typed hooks, theme, crash boundary
  components/   our own building blocks: Button, Field, Banner, Badge, Dialog, Toaster, Panel, Icon, Logo,
                SafeMarkdown (model text shown safely), LineChart
  features/
    connection/ Connect screen, the form rules, the connection test, where the token is kept
    shell/      rail, top bar, status pill, banners, the status poll
    settings/   Settings screen
    records/    shared by tasks and notes: saving with retries, the conflict screen, list states
    tasks/ notes/  UI M2 screens
    calendar/   UI M3: month/week/day views, event editor, phrase box, "which events change" dialog
    files/      UI M3: allowed folders and the file browser
    chat/       UI M4: chat with streaming replies, Stop, Retry / Continue; M5: assistants, change cards, cost per reply
    jobs/       UI M4: jobs queue, reminders, daily briefing, missed work, uploads; the live feed
    models/     UI M5: models and the default, assistants, usage & cost
    knowledge/  UI M6: folders and indexing, ask with sources, contradictions, the quality score
    runs/       UI M7: runs list, the timeline (timeline.ts: parallel parts), resume, replay, branch, compare
    assistants/ UI M7: meeting notes and trends, the presentation in a sandboxed frame (sandbox.ts), email drafts
    memory/     UI M7: memory search, edit, delete, merged / dropped / conflicts, "why do you know this?"
    trust/      UI M8: approval pop-up, dry-run banner, approvals, rules, audit log + Verify, privacy & data
  lib/          money (exact decimal text), relative time, time zones (tz.ts), our calendar helper
                (calendar.ts), repeat rules (rrule.ts), line diff and merge (diff.ts), SSE reader (sse.ts),
                once-per-frame text buffer (frameBuffer.ts), resumable uploads (uploader.ts),
                exact money sums (money.ts), which links may open (links.ts),
                marking the matching text in a passage (marking.ts)
  styles/       design tokens (from the Lumi asset pack), mixins, global styles
  test/         MSW pretend backend, fixtures, the no-outside-requests test
```

Decisions and assumptions are recorded in `../docs/ui/gap-log.md`, and each milestone's notes in `../docs/ui/`.

## Ground rules this follows

- **Local only.** There are no outside fonts, scripts, images or analytics. Only the backend's address is ever called, and a test checks this.
- **The token** goes only in the `Authorization` header. It is kept in `sessionStorage` (gone when the tab closes) and never put in the URL or logs.
- **Real data only.** Screens not built yet say so.
