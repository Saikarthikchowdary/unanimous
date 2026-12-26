# UI M3: calendar and files

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| Month, week and day views, built by hand (no calendar library) | `features/calendar/Views.tsx` (`MonthView`, `TimeGrid`), `features/calendar/model.ts` | `CalendarScreen.test.tsx` |
| Create events, including repeating ones | `features/calendar/EventEditor.tsx`, `lib/rrule.ts` (our own small RRULE writer/reader) | "reads every wednesday 3pm … saves a weekly event", `calendar.test.ts` (repeat rules) |
| Edit "this one", "this and following" or "all"; show the exceptions | `ScopeDialog.tsx`; "this one" = move one occurrence, "this and following" = new `POST /events/{id}/split` (gap U-B7), "all" = PATCH; "Exceptions in this series" list with Undo | "asks which events change…", "only this event moves one week…", `tests/test_api_ui_m3.py` |
| Show clashes | Red "Clash" boxes, a count above the grid, a warning before saving a one-off event, and the backend's clash hints after saving | "shows clashes and an empty week honestly" |
| Each event in the user's zone, and in its own zone when different | Every box and the details card show both (`ownZoneRange`); "Shown in Asia/Kolkata" chip | the flight test |
| A date box that takes "next Friday 5pm" and shows how it was understood before saving | `PhraseBox.tsx` (backend `GET /time/parse` + "every …" read in the UI) | phrase tests |
| Our own small date-time helper, with tests | `lib/calendar.ts` (Days, weeks, month grids, real day lengths, clock changes, lanes) | `lib/calendar.test.ts` (13 tests) |
| Allowed-folders screen: add and remove; the browser shows only those, with a clear message for anything outside | `features/files/FilesScreen.tsx`; backend `POST/DELETE /files/workspaces`, `POST /files/locate` (gaps U-B8, U-B9) | `FilesScreen.test.tsx`, `tests/test_api_ui_m3.py` |

## The hard parts

**Clock-change days.** A day is not "24 hours by rule". `lib/calendar.ts` turns a date into real times only together with a zone: the day runs from local midnight to the next local midnight, so 29 March 2026 in Zurich is 23 hours and 25 October is 25. `clockChange()` finds the exact minute and says "02:00 → 03:00". The grid marks the day in every zone on screen.

**Events that end after midnight.** `piecesForDay()` cuts an event at each local midnight: the flight shows until 24:00 on Friday (dashed bottom edge) and from 00:00 on Saturday (dashed top edge). Its label says "19:00 → Sat 06:10".

**Weeks that start on different days.** Monday, Sunday or Saturday, chosen on the screen and kept on this computer. Every grid is built from `startOfWeek(day, weekStart)`; tests cover all three.

**"Every Monday 9 am" in another zone.** The backend repeats on the wall clock of the event's own zone (9 am stays 9 am there). So for someone in India, a Zurich meeting at 10:30 is 15:00 until 29 March and 14:00 after. The details card says so in words: "From Sun 29 Mar this event is at 14:00 (now 15:00), because Europe/Zurich changes its clocks and Asia/Kolkata does not."

**The scenario (late flight, weekly, one exception).** The test: a weekly flight Bengaluru 23:30 IST → Zurich 06:10 CET, one week skipped, seen by a user in Zurich. It shows on Friday and Saturday, with both zones; the skipped week is empty; the editor lists the exception as "Skipped" with Undo.

**This and following, safely.** Splitting a series is two writes (end the old series, start a new one). The backend does both in one database transaction, so there is never half a split, and the new series' id comes from (event, occurrence, version), so a retry finds the split instead of doing it twice.

## Not done (stretch)

Dragging an event to move it. Moving is done in the editor (and, for one week of a series, as an exception).
