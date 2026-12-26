# UI M7: assistants, runs and memory

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| Meeting notes: pick a transcript; the results, the tasks created, who said what, trends over many meetings | Assistants → Meeting notes (`features/assistants/MeetingsPage.tsx`): **Choose transcript** (paste it, or a file in an allowed folder) starts a meeting run; per meeting the summary, decisions (with who decided), actions with owner, due phrase, the exact quote and **Added to Tasks** (a link to the task); **Who said what** per person; **Over many meetings**: new actions per meeting as a line chart, topics that keep coming up, actions that keep slipping | "meeting notes show the tasks made, who said what and the trend" |
| Presentation: the HTML result in a sandboxed frame that cannot touch the app; download it | Assistants → Presentation & email (`PresentPage.tsx`, `sandbox.ts`): start a presentation from a topic; the page in a sealed frame; **Download HTML** | "shows the presentation in a sealed frame…" (checks `sandbox="allow-scripts"`, no `allow-same-origin`, the CSP in the page) |
| Email: drafts only, nothing is ever sent | Same page: a "Nothing is ever sent from here" banner, what the sender asks (with quotes), proposed actions marked "Suggested, not done", the draft and **Copy draft**. There is no send button | Same test: no button called "send" |
| A run viewer: a timeline; resume, replay, branch; compare two replays; parallel steps and which failed | Runs (`features/runs/RunsScreen.tsx`, `RunView.tsx`, `CompareView.tsx`, `timeline.ts`): every run with its status; a run's steps in order with time per step; steps that ran side by side are one row with a lane per part; the side panel shows the chosen step's error and the input, **Resume from the failed step**, **Replay run** (from the chosen step, with the same or another model, as a preview or saved), **Branch with changes** (edit one value of the state); replays and branches of a run are listed with **Compare** | "the scenario…" |
| Memory: search, view, edit, delete; merged, dropped or in conflict; "why do you know this?" | Memory (`features/memory/MemoryScreen.tsx`): search, filters All / Used / In conflict / Merged / Dropped; each memory with how sure, where from, the quote, what it conflicts with, what it was merged from or replaced by; **Edit**, **This is right**, **Delete** (trash or forget for good), **Why do you know this?** (the backend's answer and history), **Tidy up** (merge duplicates, find conflicts, in the background) | "memory: search, see conflicts, ask why, correct and delete" |

## The hard parts

**The sandbox.** The generated page must not be able to read the app's data. The page is fetched as text (with the token, by our API client) and shown with `srcdoc` in `<iframe sandbox="allow-scripts">`. Without `allow-same-origin` the browser gives the frame a unique, empty origin: its scripts run, but `parent`, `localStorage`, `sessionStorage` (where the token is), cookies and the API are out of reach, and it cannot navigate the app. A strict Content-Security-Policy is put first in the page's head too, so it cannot load anything from the network, post a form or change its base URL; the backend's own CSP header does not apply to `srcdoc`. No referrer is sent. Download makes a Blob in the browser: no second request.

**Parallel steps shown clearly.** The backend saves a checkpoint after each step: which steps just finished and which come next. Several names finishing together means they ran side by side; the backend now also says which of those parts worked (U-B15). `buildTimeline` makes one row per step and one row with a lane per part for parallel steps, so "Part 2 failed: the model did not answer within 30 seconds (2 tries)" sits next to the two parts that were done, with "One failed; the others kept going". When a run stopped, the step it was on is the failed row, followed by "The remaining steps: they run when you resume". Each row knows the checkpoint before it, so Replay and Branch start "from here".

## The scenario

A meeting run fails halfway: one of three transcript parts timed out. The timeline shows it; the user presses **Resume from the failed step** and the run finishes without redoing the parts that worked. Then the user picks the step "Gather decisions and actions", chooses another model and presses **Replay run**: a new run (a preview) starts from there with that model. On the original run the replay is listed; **Compare** shows both results side by side (lines only in the original in red, new lines in green), time and cost for each, "1 changed, 1 new, 0 gone" and a step table where the steps the replay did not repeat say "Reused".

## Backend additions

U-B14 (replay and branch take `model`), U-B15 (`parts` on parallel steps, with each part's result). See the gap log.

## Not done

Stretch (a picture of how memories connect). Cost per step and "used N times" for a memory (the backend does not keep them). Making a preview replay the main result afterwards (replay again with "Save its result").
