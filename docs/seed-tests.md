# Seed tests: plan for every milestone

The seed data (Meera Iyer's world) is **not in the repository**. Each machine points `seed_dir`
in its own `config.toml` at its copy, e.g. `seed_dir = 'C:\Users\you\Downloads\seed-data'`
(single quotes keep the backslashes). Seed tests live in `tests/seed/`, are marked `seed`, and are
**skipped automatically** where the folder is missing, so a clean checkout still passes.

```powershell
python -m pytest                 # everything; seed tests run only if the seed folder is found
python -m pytest -m seed -v      # only the seed tests
python -m pytest -m "not seed"   # everything except the seed tests
```

## Per milestone (situations taken from the Seed Data Guide)

| Milestone | Seed items | Situation | Seed tests | Status |
|---|---|---|---|---|
| **M1** Foundation | whole folder | is the layout the guide describes? | every expected file/folder present | done |
| | `samples/text-snippets-mixed.txt` | odd characters, long pasted text | round trip through a saved note and the log file; 20x paste kept whole; run records stay small | done |
| | secret-looking values in any seed file | Tomas must not find Meera's keys | none reach logs or run records | done |
| | `profile/settings-profiles.json`, `profile/profile.json` | Priya's typo; what "normal" is | each profile loads or fails naming the setting; profile time zone accepted | done |
| | `notes/notes.json` | a day-one note still opens | release-1 shaped notes upgrade and open | done |
| | `profile/settings-utterances.txt` | how people ask to change settings | needs language understanding: tested in **M5** | planned |
| **M2** Data layer | notes, tasks, calendar, conversations, `old-todo-export.csv` | a year of records; search; edits and restore; two writers; old tool export | import, search, restore, merge/conflict, no duplicates | with M2 |
| **M3** Service + API | `calendar/`, `phrases/time-phrases.json`, `files/` | recurrence + DST, time-zone "clashes", date phrases, folder boundary, awkward file names | with M3 | planned |
| **M4** Jobs + streaming | `documents/misc/`, `inbox/` | broken/empty/unsupported files, arriving items, missed reminders | with M4 | planned |
| **M5** Gateway + agents | `conversations/`, `profile/personas.json`, `vocabulary.json`, `feedback-samples.json`, settings utterances | preferences survive shortening, ambiguity, rated replies | with M5 (no live LLM in tests) | planned |
| **M6** RAG | `documents/`, `documents-catalog.json`, `files/` | versions, duplicates, contradictions, unanswerable questions, folders that must stay out | with M6 | planned |
| **M7** LangGraph + memory | `meeting-transcripts/`, `mail/threads/`, `brand/` | commitments without dates, changing owners, trends, house style | with M7 | planned |
| **M8** Safety | catalog sensitivity, `mail/`, `files/`, web clips | PII masking, folder boundaries, text that tries to give orders | with M8 | planned |
| **M9** Multi-agent | `inbox/`, `documents/incoming/`, conversations, feedback | triggers, routines that change, wrong-assistant corrections | with M9 | planned |

## Known limits
* The seed readers accept common field spellings; if a seed test cannot read a file, its failure
  message names the file and the keys it found, which is what is needed to fix the reader.
