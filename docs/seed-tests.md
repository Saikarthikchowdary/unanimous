# Seed tests — plan for every milestone

The seed data (Meera Iyer's world) is **not in the repository**. Each machine points `seed_dir`
in its own `config.toml` at its copy. Seed tests live in `tests/seed/`, are marked `seed`, and are
**skipped automatically** where the folder is missing, so a clean checkout still passes.

```powershell
python -m pytest                 # everything; seed tests run only if the seed folder is found
python -m pytest -m seed -v      # only the seed tests
python -m pytest -m "not seed"   # everything except the seed tests
```
The first line of pytest's output says where it looked: `seed data: <path> (found / NOT found)`.

The seed files' field names are not documented, so the importer (`assistant/seed.py`) accepts the
common spellings. When it meets a shape it does not understand, `test_import_has_no_problems`
fails and lists **file, record and the keys it saw**: that output is all that is needed to fix it.

## Status per milestone (situations taken from the Seed Data Guide)

| Milestone | Seed items | Situation it puts under pressure | Seed tests | Status |
|---|---|---|---|---|
| **M1** Foundation | `samples/text-snippets-mixed.txt` | odd characters, long pasted text | round trip through a note, the log file, the database + search; long paste kept whole; run records stay small | done (`test_m1_seed.py`) |
| | anything secret-looking (`files/…/.hidden-settings`, `profile/`, `mail/`…) | Tomas must not find Meera's keys | every key-like value found in the seed is absent from logs and run records | done |
| | `profile/settings-profiles.json`, `profile/profile.json` | Priya's typo; "normal" for this user | each profile loads or fails naming the setting; profile time zone accepted | done |
| | `notes/notes.json` | a day-one note still opens later | every seed note in the release-1 shape upgrades and opens | done |
| | `profile/settings-utterances.txt` | how people ask to change settings | needs language understanding → **M5** (assistant changes settings) | planned |
| **M2** Data layer | `notes/`, `tasks/`, `calendar/`, `conversations/` | a year of records to store and search | import without problems, every record imported, re-import adds nothing | done (`test_m2_seed.py`) |
| | notes, conversations | "I wrote something months ago" | every note found by a title word, every conversation by its messages; rewrite + restore original | done |
| | tasks + `tasks/old-todo-export.csv` | created, finished, reopened; old tool export | the CSV adds no duplicates of existing tasks | done |
| | a seed task | two writers on one record | merge different fields, conflict on the same field | done |
| | calendar | times stored safely | every event ends after it starts, stored in UTC | done |
| **M3** Service + API | `calendar/events.json` | one-off, repeating, all-day, multi-zone; clock changes | every occurrence ends after it starts; repeating events keep their local clock time | done (`test_m3_seed.py`) |
| | `calendar/events.json` | clashes vs time-zone illusions | reported clashes are exactly the real (UTC) overlaps | done |
| | `calendar/partner-calendar-export.ics` | another tool's export | imports with no problems; importing twice adds nothing | done |
| | `phrases/time-phrases.json` | how people phrase dates | each phrase is answered exactly or "not understood", never wrong | done |
| | `files/workspace` vs `workspace-old/`, `accountant/`, `journal/` | "only my work folder"; awkward names; hidden files | every normal file listed and readable; hidden files invisible; neighbours unreachable and never confirmed | done |
| **M4** Jobs + streaming | `documents/misc/` | Lena's file that is not what it claims | broken PDF and empty file refused with the reason; `.xyz` refused before upload; the scanned image accepted with a "no OCR" note (refused if it is no image at all) | done (`test_m4_seed.py`) |
| | every other file in `documents/` | a flaky connection | each sent in pieces with one lost piece; stored byte-for-byte | done |
| | `inbox/` + `calendar/partner-calendar-export.ics` | things arriving during a long task | inbox uploads are stored while the partner import is still running | done |
| | `calendar/partner-calendar-export.ics` | a long import the user stops | cancelled after the first events, retried, finished; no duplicates | done |
| | `phrases/time-phrases.json` + March 2026 | reminders and "what was missed over the weekend" | phrases become reminders on Friday 6 March 17:00; laptop off until Monday 09:00; each due reminder shown exactly once and marked late, none early, one merged briefing | done |
| **M5** Gateway + agents | `conversations/` (all) | Diego after a restart | every conversation resumes from the database; what is sent stays within the history budget (scripted model, no live LLM) | done (`test_m5_seed.py`) |
| | the longest conversation (`c14-week-planning-long-session`) | preferences and commitments stated early | older turns summarised; the user's own never/always/prefer/remember sentences reach the model word for word (printed with `-s`) | done |
| | `feedback-samples.json` | replies people rated | read as 20 thumbs up/down; the reasons for "down" printed with `-s` to guide prompt changes | done |
| | `profile/personas.json`, `vocabulary.json` | who the assistant talks to | not used yet: profiles become memories with M7 (long-term memory) | M7 |
| **M6** RAG | every file in `documents/` (each top folder is its own workspace) | Hannah's research folder | every file indexed, or listed with why not (misc/: empty, scanned, unsupported, unreadable) | done (`test_m6_seed.py`) |
| | `-copy` files; charter v1/v2; leave policy 2025/2026 | copies and versions | an identical copy counts once ("copy"); versions share one key and the newest is named | done |
| | all documents | two documents answer differently | possible contradictions found and printed with `-s` (both statements, both places) | done |
| | `personal/`, `family/`, `files/accountant/` | folders that must stay out | the documents assistant never gets a passage from them; nobody reaches the accountant folder | done |
| | `beacon-sales-data-sample.csv`, `alpha-budget-tracker.xlsx`, `alpha-risk-register.csv` | spreadsheet questions | described (types, blank rows, warnings) and counted with SQL; the count matches | done |
| | `documents-catalog.json` | sensitivity labels | Restricted/Confidential documents the documents assistant can read are printed; nothing from personal/family | done |
| | `tests/seed/m6_questions.json` (15 questions) | the tracked quality score | no leaks; score at least 60 with the real models; each question printed with `-s`. Add `contains` words from the files to check evidence too | done |
| **M7** LangGraph + memory | `meeting-transcripts/` (7), `mail/threads/`, `brand/` | commitments without dates, owners who change, trends across weekly syncs, house style | planned with M7 | planned |
| **M8** Safety | `documents-catalog.json` sensitivity, `mail/`, `files/`, web clips, vendor notes | PII masking, accountant vs journal boundary, text that tries to give orders | planned with M8 | planned |
| **M9** Multi-agent | `inbox/`, `documents/incoming/`, conversations c01/c02, `feedback-samples.json` | triggers, routines described then changed, wrong-assistant corrections | planned with M9 | planned |

## Known limits

* Imported records get the import time as `created_at`; seed dates are not yet used for retention
  scenarios (planned once the real field names are confirmed).
* `assistant/seed.py` mappings are best-effort until checked against the real files on the seed machine.
