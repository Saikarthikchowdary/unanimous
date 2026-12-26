# UI M4: streaming, jobs and uploads

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| A chat screen that shows the reply as it arrives, with a Stop button that really stops it | `features/chat/ChatScreen.tsx`, `useChatStream.ts`; `api/stream.ts` (SSE over fetch, POST + token header), `lib/sse.ts` (our own SSE reader), `lib/frameBuffer.ts` | "Stop really stops the reply…" (the request is closed, so the backend's producer is cancelled) |
| If the connection drops, say so and offer Retry / Continue; never show half a message as finished | `LiveTurn` in `ChatScreen.tsx`: "Connection lost. This reply is incomplete." with Retry and "Continue from here"; the bubble is dashed and labelled "reply not finished" | "the Wi-Fi drops halfway…" |
| A jobs screen: waiting, running, failed, finished; priority, retries, why it failed; cancel | `features/jobs/JobsScreen.tsx`, `jobLabels.ts`; job details dialog with every try | "shows priority, tries, why a job failed…" |
| Reminders and the daily briefing: list, create, edit; missed work and what happened to it | `features/jobs/SchedulePage.tsx` (Reminders, Daily briefing, Missed while off); backend `PATCH /reminders/{id}` (gap U-B10) | "lists reminders…", "the laptop was closed…", `tests/test_api_ui_m4.py` |
| File upload that can pause, resume and cancel, with progress; long imports can be cancelled | `lib/uploader.ts` (pieces with Content-Range, resume from the backend's `next_offset`), Uploads card; running `import.calendar` jobs with "Cancel import" | "an upload can be paused and resumed…", "a blocked file says why…" |
| Stretch: estimated time left for a job | `timeLeft()` in `jobLabels.ts` (from progress and time running so far) | "about 3 min left" |

## The hard parts

**Many small pieces must not freeze the page.** Every piece of text is appended to a plain string at once (cheap); React is told at most once per animation frame (`lib/frameBuffer.ts`). 500 pieces in one frame make one screen update — a unit test checks this. The live feed works the same way: its messages only mark lists as stale, collected for 400 ms, so a busy import does not reload the jobs list dozens of times a second.

**Three things at once, and the page still answers.** A streaming reply, an upload and the live feed each run in their own `fetch`, outside React's render. The composer stays usable while a reply is written (a test types into it mid-stream), and Stop / Pause / Cancel are ordinary buttons that abort their own request.

**Odd characters split between pieces.** The network can cut a character (Hindi, Japanese, an emoji, a flag) between two pieces. `SseParser` decodes with a streaming `TextDecoder`, so half a character waits for its other half. The chat test sends a reply 5 bytes at a time and checks every character arrives. Text is shown as text (pre-wrap, wraps anywhere), never as HTML: `<script>` appears literally.

**Never half a message as finished.** A reply is finished only when the backend's `done` event arrives. If the stream ends without it, or breaks, the reply stays marked "not finished" — the backend does not save it either. Retry sends the same message again (the backend does not store it twice). Continue first asks the backend whether the reply was finished and saved after all; if not, it asks the assistant to carry on, quoting the end of what arrived.

**The scenario.** A long message with odd characters is sent (test 1). The Wi-Fi drops halfway (test 4: incomplete, Retry, the message is stored once). The laptop is closed and a job runs late (Missed while off: "was due 09:00. It ran 1 h 42 min late", "missed 3 times… shown once", a dropped clean-up and why).

## Not done

"Resumed after reconnecting · no text was repeated" (design): the backend cannot resume a reply stream, so the UI offers Retry / Continue instead (gap U44). Tool-step cards while streaming (design "Adding follow-up tasks · 2 of 3"): the stream sends only text, so what a reply changed is listed after it finishes (U47).
