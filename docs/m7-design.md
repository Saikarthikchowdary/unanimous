# M7: LangGraph assistants and long-term memory

The plan, written before coding, is in `docs/m7-plan.md`. Decisions on what the brief leaves open are in `docs/gap-log.md`, G102–G127.

## Deliverables: where each one is

| Deliverable (brief) | Where | How it is met |
|---|---|---|
| Meeting notes analyzer | `workflows/meetings.py` | **Input:** a transcript, parsed leniently (`Name: …`, `[00:01] Name: …`, `**Name**:`, WebVTT, JSON; Title, Date and Attendees headers; the date can also come from the file name).<br>**Steps:** the parts are analysed in parallel, then each quote is checked against the speaker's own lines. Duplicates are merged, owner changes kept, dates read relative to the meeting, and the summary is self-checked.<br>**Saved:** the meeting, commitments, and tasks with stable ids, so a second run creates nothing.<br>**Across meetings:** a promise that comes back in a later meeting of the series is the same commitment. A "done" statement, or completing the task, closes it. `GET /meetings/trends` shows topics over time, slipping commitments and owner changes |
| Presentation creator | `workflows/presentations.py`, `workflows/templates/`, `workflows/brands/default.toml` | **Sources:** a topic (M6 search), a document_id, or a file.<br>**Steps:** an outline, then the slides in parallel. SVG bar charts are drawn only from numbers found in the cited source, and an SVG title image is generated.<br>**Templates:** Jinja2, each extending the one before: `base.html.j2` (the page), then `deck.html.j2` (slides, navigation, print), then `theme_standard.html.j2` (the look).<br>**Brand rules:** from the brand TOML. Counted rules are checked in code and tone by the model's critique, followed by revision.<br>**Output:** ONE HTML file in `data/artifacts/<run>/presentation.html`, checked to load nothing from outside |
| Email assistant | `workflows/email.py` | **Masking:** sensitive values are masked when the message arrives, before storage or any model, and the originals are never kept. Health matters are flagged and instruction or phishing text is warned about.<br>**Output:** a summary, asks (quote-checked), proposed actions (marked "not done") and a draft. The draft is checked: no masked values, no invented dates, every ask answered.<br>**Never sends:** there is no send and no tool that changes anything |
| Runs: survive interruption, examine, resume, replay, branch, compare | `workflows/runtime.py`, `api/routes/workflows.py` | **Runs:** each run is an M4 job running a LangGraph graph. A SQLite checkpointer (`data/runs.db`) saves after every step, tagged with the run id. After a crash, the next start takes over the job's lease and continues from the last checkpoint.<br>**Endpoints:** `/runs/{id}/steps`, `/state`, `/resume`, `/replay`, `/branch`, `/runs/compare` |
| Parallel steps, partial-failure rules | `common.settle_parts` | **Parallel:** transcript parts and slides run with `Send`. The email assistant's "understand" and "related" steps run as two parallel branches.<br>**Rule:** a failed part is retried once. With ≥ 60 % of parts working, the run ends `partial` and lists what is missing. Below that it stops: retried later if the failure was temporary, failed if permanent |
| Self-checking within a limit | `critique`/`check` + `revise` nodes (`Command` routing) | At most `wf_max_revisions` = 2 revisions. Whatever is still wrong is listed in the run's `issues` |
| Long-term memory, cleaned up, under the user's control | `services/memories.py` | **Learning:** `memory.learn` runs after conversations and keeps only facts quoted from the user's own messages.<br>**Tidying:** `memory.tidy` runs nightly and on demand. It merges duplicates, settles conflicts (the user's word, then the newer one, otherwise it asks), expires and sets aside old facts, and flags facts that documents contradict.<br>**User control:** list, confirm, correct, forget, forget for good (history and model logs scrubbed; never re-learned), and pause learning |
| Source and confidence; "why?" | `memories.why`, `GET /memories/{id}/why`, tool `why_do_you_believe` | Every fact stores its source, reference, quote, confidence and reason, plus flags and its merge history. "Why" answers in plain words, with the fact's change history |
| Progress on the live feed | `runtime.execute` | Feed topic `run` sends: queued, running, step (each finished step), progress (inside a step, e.g. "part 2 of 3 analysed"), retrying, failed, cancelled, finished |
| Temporary vs permanent failures | `common.from_gateway`, `runtime._failed` | **Temporary:** the run shows `retrying` and the job retries from the checkpoint.<br>**Permanent:** the run shows `failed` with the reason, then `POST /runs/{id}/resume` after the fix.<br>**Bad input:** refused at once with 422 |

## Graphs (LangGraph concepts used)
- Meeting: `parse → Send(analyze_segment)×N → gather → summarize → critique ⇄ revise → save`
- Presentation: `gather_sources → outline → Send(write_slide)×N → collect → render → check ⇄ revise(→render) → save`
- Email: `screen → [understand ‖ related] → draft → check ⇄ revise`
- These use state (TypedDict), reducers (`Annotated[list, operator.add]` for parts and issues), conditional edges, `Send`, `Command(goto=…)`, a checkpointer and threads, time travel (replay, plus `update_state` for branches), streaming (`updates`, `custom`, `checkpoints`), durable execution (`durability="sync"`), retries and limits.

## Testing it yourself (API at http://127.0.0.1:8765, header `Authorization: Bearer <token>`)
Set `user_name = "Omar"` in config.toml. Put a transcript, an email and a report in a workspace (e.g. `work`).
1. **Meeting:** `POST /api/v2/runs {"kind":"meeting","input":{"workspace":"work","path":"meeting-transcripts/<file>"}}`. Then `GET /api/v2/runs/<id>` and look at the summary, the actions with `said_by`, `quote` and `owner_history`, and `due: null` with "no date was given". `GET /api/v2/tasks` shows the follow-ups.
2. **Run it again** with the same file: `saved.tasks_created` is `[]`, and still one meeting.
3. **Trends:** analyse two or more meetings of the same series, then `GET /api/v2/meetings/trends` and `GET /api/v2/commitments?status=open`.
4. **Presentation:** `POST /api/v2/runs {"kind":"presentation","input":{"workspace":"work","path":"<report>.md","slides":5}}`, then open `GET /api/v2/runs/<id>/artifact?download=true` in a browser. Try it offline: it is one file.
5. **Restart:** start a presentation, stop `assistant serve` (Ctrl+C) while it runs, and start it again. The same run finishes (the steps already done are not redone; see `/runs/<id>/steps`).
6. **Replay, branch, compare:** take a `checkpoint_id` from `/runs/<id>/steps`, then `POST /runs/<id>/replay {"checkpoint_id": …}`. For a branch use `POST /runs/<id>/branch {"checkpoint_id": …, "changes": {"actions": […]}}`. Then `GET /runs/compare?first=<id>&second=<new>`.
7. **Email:** `POST /api/v2/runs {"kind":"email","input":{"workspace":"work","path":"mail/threads/<file>","instructions":"say yes"}}`. Look at `output.sensitive` (only tokens such as `[CARD-1]`, no values), `asks`, `draft`, and `sent: false`.
8. **Memory:**
   - Chat a few turns, wait 30 s, then `GET /api/v2/memories` and `GET /api/v2/memories/<id>/why`.
   - `POST /api/v2/memories/tidy` (merge, conflicts, expiry).
   - Confirm with `POST /api/v2/memories/<id>/confirm`. Forget for good with `DELETE /api/v2/memories/<id>?forever=true`.
   - Pause learning with `PUT /api/v2/memories/learning {"paused":true}`.
9. **Live feed:** open `GET /api/v2/feed` while a run is going and watch the `run` events.

Automated: `tests/test_workflows_meetings.py`, `test_workflows_runs.py`, `test_workflows_outputs.py` and `test_memory_m7.py`, 44 tests in all, every one with scripted models and no live model.
