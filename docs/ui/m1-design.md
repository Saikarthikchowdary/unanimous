# UI M1: foundation and connection

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| README, lint, tests | `frontend/README.md`, `npm run lint`, `npm run test` | `npm run check` |
| Connect screen: address + token, token never in URL or logs, storage justified | `features/connection/ConnectScreen.tsx`, `connectSchema.ts`, `testConnection.ts`, `storage.ts` (gap log U3, U4) | `ConnectScreen.test.tsx` |
| One API layer: token, timeout, cancel, friendly errors, hand-written types | `api/client.ts`, `api/problems.ts`, `api/types.ts`, `api/baseQuery.ts`, `api/lumiApi.ts` (RTK Query) | `api/client.test.ts` |
| App shell: navigation, tokens, banners (unreachable / wrong token / key missing) | `features/shell/*`, `styles/tokens.scss` | `AppShell.test.tsx` |
| Settings: show backend settings, change the safe ones, say which need a restart | `features/settings/*` + backend `routes/system.py` | `SettingsScreen.test.tsx`, `tests/test_api_system.py` |
| A test that fails if the app calls any address other than the backend | `test/noOutsideRequests.test.tsx` + MSW `onUnhandledFrame: 'error'` | itself |

## The hard parts

**Wrong token, backend off and slow each look different.** Connect checks in two steps. First it asks `GET /health` without the token: does anything answer, in time, and is it Lumi? Then it asks `GET /api/v2/status` with the token: is the token right? Each failure has its own look (gap log U8). Inside the app, every answer updates one `connection` state (`connectionSlice.ts`). The status pill and the banner read that state.

**No outside requests.** There are four layers. (1) `buildUrl` refuses any URL that is not a path on a local backend, before a request is made. (2) The production build's Content-Security-Policy only allows connections to 127.0.0.1 and localhost. (3) In tests, MSW fails any request it does not know. (4) A test scans the source for outside addresses.

**Priya: wrong port, then a token with a trailing space.** With the wrong port, nothing answers, so she sees a rose callout: "Nothing answered at 127.0.0.1:8766", with three things to try. Next she pastes a token ending in a space. The form stops it before anything is sent: "The token ends with a space. Remove it".

## States covered

| State | Where |
|---|---|
| Loading | Skeleton rows after 150 ms; "Connecting…" with the fields locked |
| Empty / no results | Settings find box: "No setting matches" |
| Error | Settings load error panel with "Try again"; crash boundary |
| Offline | Rose banner, retried every 5 s; offline illustration on Settings |
| Changed elsewhere | 409 on save: "Changed elsewhere. Reload" |
| Saving | "Saving…" button; nothing else changes until the answer comes |
