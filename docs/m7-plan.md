# M7 plan: LangGraph assistants and long-term memory (one page, written before coding)

## Goal
Multi-step assistants built as LangGraph processes that survive restarts and can be examined, resumed,
replayed, branched and compared; and a long-term memory about the user that the user controls and can
question ("why do you believe this?").

## How I will know I am done (one line per deliverable)
| Deliverable | Done when |
|---|---|
| Meeting notes analyzer | A transcript becomes a summary, decisions, action items with **who said it** (quote checked against that speaker's lines), owner changes, and tasks in the task list. Running it twice creates nothing twice. Commitments are tracked across meetings until closed; trends across a series (topics, slipping commitments, owner changes) are listed. |
| Presentation creator | A topic or a document becomes ONE self-contained HTML file (no outside links), from Jinja2 templates that extend each other (base -> deck -> theme), following brand rules from a brand file, with generated SVG charts (numbers only from the sources) and a generated title image. |
| Email assistant | A message the user gives becomes a summary, the asks, proposed actions (never carried out) and a draft reply (never sent: there is no send). Sensitive content is found, masked before the model sees it, and kept out of the draft. |
| Runs: interruption, examine, resume, replay, branch, compare | Every run is an M4 job over a LangGraph graph with a SQLite checkpointer. Killing the app mid-run and restarting continues from the last finished step. Each step can be listed and its state read; a run can be resumed, replayed from any step, branched with changed state, and two runs compared side by side. |
| Parallel steps with rules for partial failure | Transcript segments and slides run in parallel (Send). Each workflow has a written rule: retry the failed parts once, then continue with what worked (marked "partial"), or stop. |
| Self-checking within a fixed limit | Critique, then revise, at most `wf_max_revisions` (2) times; what is still wrong is reported, never hidden. |
| Long-term memory, cleaned up, under the user's control | Facts are learned from conversations and kept across assistants. A tidy job merges duplicates, settles conflicts (or asks the user), expires old facts and flags facts that documents contradict. The user can list, edit, confirm, forget for good (and never re-learn), and pause learning. |
| Source and confidence; "why do you believe this?" | Every fact stores where it came from (conversation and quote, meeting and speaker, the user, a document), a confidence and the reason for it. One endpoint and one tool answer "why" in plain words, with the fact's history. |
| Progress on the live feed | Every step start/finish and part progress is published on the M4 feed (topic `run`), and stored on the run. |
| Temporary and permanent failures | Temporary (rate limit, timeout, no connection, overloaded): the job tries again later and continues from the checkpoint. Permanent (no key, no credit, bad input): the run stops with the reason and can be resumed once fixed. |

## Risks
- **Tests must not call a live model.** Scripted models answer every step. The prompts carry a `STEP:` marker so parallel steps can be scripted reliably.
- **Side effects on replay.** Replaying a meeting run must not create tasks again. Task ids are derived from the meeting and the item, and replays and branches are previews unless the user asks to apply them.
- **Invented facts.** Action items must quote the transcript (checked in code). Chart numbers must appear in the source. Facts about the user need a quote.
- **The checkpointer package.** It is new, added after asking. Checkpoints go in `data/runs.db`, separate from `assistant.db`, so LangGraph's own tables stay out of our migrations.
- **Unknown seed formats.** The transcript and mail parsers are lenient (several speaker and header styles) and are checked against the seed on laptop2.

## Assumptions
- "The user" in a transcript is the person named by `user_name` (and its aliases) in config.toml. Their own commitments become tasks; other people's become "follow up with X" tasks.
- The brand rules are mine to define (the brief says "brand rules you define"). They live in a TOML file per brand; a default brand ships with the app.
- Memory stays in our own `memories` table (M5, with change history), not in LangGraph's store. One source of truth, covered by retention, trash and backups.

## What the brief does not say (decided in docs/gap-log.md, G102 onwards)
- What a meeting's "useful outputs" are, and whose commitments become the user's tasks.
- What counts as the same commitment in a later meeting, and what closes it.
- The partial-failure rule for each workflow.
- How confident a learned fact is, and how conflicts between facts are settled.
- What "dropping old facts" means.
- What "forget" must remove.
- What makes an email sensitive.
- Where the presentation file goes.
- Whether replays may change data.
