# M6 output testing: each deliverable in the brief, checked by hand

This guide follows the brief's **"What you must deliver"** list for M6 in the same order, then Hannah's scenario.
For each item it gives the command to run and the output you should see.

- **Where:** PowerShell, inside the **project folder**, on the laptop with the seed data.
- **Safe:** the seed documents are **copied** to a test folder first. Edits, moves and deletes below happen on the copy, never on the seed.
- **Cost:** everything is free except the steps marked **(live)**. They use Claude Haiku 5.5, about $0.001 per message.

---

## 0. Setup (once)

**0a. New packages and the two local models** (the only step that downloads; the models are about 180 MB)
```powershell
cd "C:\Users\gsaikarthik\OneDrive - Deloitte (O365D)\Desktop\HU\1.Python\Local Assistant\hu-python-genai-final-assignment-gsaikarthik_-1797337496554"
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m pip install -e .
python -m assistant knowledge download-models
```
**Expect:** `ok: … files` twice, and the folders `data\models\sentence-transformers__all-MiniLM-L6-v2` and `data\models\cross-encoder__ms-marco-MiniLM-L-6-v2`.

**0b. A test folder with a copy of the seed documents.** Each top folder of `documents\` becomes its own workspace, so access can be set per assistant.
```powershell
$m6 = "$env:TEMP\m6"
Remove-Item -Recurse -Force $m6 -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$m6\data" | Out-Null
Copy-Item -Recurse "C:\Users\gsaikarthik\Downloads\seed-data\documents" "$m6\documents"
Copy-Item -Recurse data\models "$m6\data\models"
@"
data_dir = '$m6\data'

[workspaces]
work = '$m6\documents\work'
client = '$m6\documents\client-a'
public = '$m6\documents\public'
incoming = '$m6\documents\incoming'
misc = '$m6\documents\misc'
personal = '$m6\documents\personal'
family = '$m6\documents\family'

[kb_access]
documents = ["work", "client", "public", "incoming", "misc"]
tables = ["work", "client", "incoming", "family"]
"@ | Set-Content -Encoding utf8 "$m6\config.toml"
function k { python -m assistant --config "$m6\config.toml" @args }
k check
```
**Expect:** `k check` lists the settings with no error. `k` is now short for "the assistant with the test config". Run the `function k …` line again in every new terminal.

---

## Deliverable 1: index a folder the user chooses, several kinds of documents, through the job system (free)

```powershell
foreach ($w in "work","client","public","incoming","misc","personal","family") { k knowledge add $w --workspace $w }
foreach ($w in "work","client","public","incoming","misc","personal","family") { k knowledge index $w }
k knowledge status
k knowledge documents
```
**Expect:**
- Each `index` prints `job N (queued); running it now...` and then `succeeded: files …, indexed …`. Indexing runs as a background job, the same one the API queues.
- Formats indexed: md, txt, csv, html, json, pdf, docx, xlsx and pptx.
- `misc` lists 4 problems, each with its reason: `empty.txt` empty, `scanned-receipt.png` scanned (no OCR), `unsupported-data.xyz` unsupported, `broken-report.pdf` unreadable.
- `status` shows documents per status, the unusable files, `pending: up_to_date true`, the models, and which workspaces each assistant reaches.

---

## Deliverable 2: keyword + meaning search, re-ranked, with an explanation (free)

```powershell
k knowledge search how many holidays do staff get each year
k knowledge search Beacon forecasting approach
```
**Expect:**
- The first line says `how: keyword (FTS5 BM25) + meaning (embeddings) -> reciprocal rank fusion -> cross-encoder re-ranking`.
- Each passage shows `[keyword #…, meaning #… (similarity …), fused #…, re-ranker relevance …]`, which is why it ranked there.
- "holidays" finds the **leave** policy even though the word "holiday" may not be in it. That is the meaning search.

---

## Deliverable 3: the boundary: material out of reach never appears (free)

```powershell
k knowledge search health checkup report results --assistant documents
k knowledge search health checkup report results --assistant research
k knowledge add escape --workspace work --path ..\..\..
```
**Expect:**
- As `documents`: no passage from `personal/` or `family/` (`reach:` does not list them). It answers NOT IN THE DOCUMENTS or shows only work material.
- As `research` (not limited in `[kb_access]`): the health report is found.
- `escape`: refused. A source must be inside a workspace, and the accountant's folder is in none.

Leaving a folder out inside a source: `k knowledge add work2 --workspace work --exclude alpha` is refused (overlaps `work`). Use `--exclude` when adding the first source.

---

## Deliverable 4: only what changed; survives a crash; recovers from damage (free)

**4a. Nothing changed: nothing is read**
```powershell
k knowledge index work
```
**Expect:** `indexed 0`, everything `unchanged`.

**4b. Edit, move and delete (on the copy)**
```powershell
Add-Content "$m6\documents\work\alpha\alpha-team-wiki-onboarding.md" "`nNew joiners also get a buddy for two weeks."
Move-Item "$m6\documents\work\alpha\alpha-vendor-comparison.html" "$m6\documents\work\alpha-vendor-comparison.html"
Remove-Item "$m6\documents\work\alpha\alpha-risk-register-copy.csv"
k knowledge index work
```
**Expect:** `indexed 1, moved 1, removed 1`. The moved file was **not** read again.

**4c. The laptop dies part-way.** Start a full re-read and press **Ctrl+C** after a few seconds, while it runs:
```powershell
k knowledge index work --full
```
Then run it again **straight away**:
```powershell
k knowledge index work
```
**Expect:** either `job N is still held by another run of the app (until …)` or `job N failed … and will try again at …`. Wait one minute and run it again. **Expect:** `job N (already queued); running it now...`, then `succeeded`. It continued from where it stopped (the files done before Ctrl+C are in its checkpoint and are not read again); it did not start again.

**4d. A damaged index is found and repaired.** This deletes 3 rows from the keyword index in the **test** database:
```powershell
python -c "import sqlite3,os; db=sqlite3.connect(os.path.expandvars(r'%TEMP%\m6\data\assistant.db')); db.execute('DELETE FROM kb_fts WHERE rowid IN (SELECT rowid FROM kb_fts LIMIT 3)'); db.commit()"
k knowledge check
k knowledge repair
```
**Expect:** `check` prints `"problem": "passages_missing_from_keyword_index", "count": 3`. `repair` rebuilds from the files and ends with `after repair: index OK`.

---

## Deliverable 5: a tracked quality score on my own question set (free)

```powershell
k knowledge eval tests\seed\m6_questions.json --label "baseline"
k --set kb_min_relevance=0.9 knowledge eval tests\seed\m6_questions.json --label "too strict"
k knowledge eval --history
```
**Expect:**
- A score out of 100 with hit@k, MRR, "not in documents" right, and **leaks 0**, then one line per question.
- The second run ends with `compared with run …: worse (… points)` and `settings changed: {'kb_min_relevance': (0.02, 0.9)}`.
- `--history` lists both runs, newest first.

The question set is `tests/seed/m6_questions.json`. Add `"contains": ["…"]` with words you find in the files to also check the evidence.

---

## Deliverable 6: contradictions surfaced, not silently resolved (free)

```powershell
k knowledge conflicts
k knowledge search annual leave days per year
```
**Expect:** pairs of statements from two documents with different numbers or dates (e.g. the leave policies 2025 and 2026). They appear again, as `CONFLICT:`, under a search that uses one of them.

---

## Deliverable 7: answers show their sources (live)

```powershell
k llm default claude-haiku-5-5
k chat documents "How many days of annual leave do employees get?"
```
**Expect:** the answer cites `[S1]`, then one line per source: `*[S1] work/hr/lumora-leave-policy-2026.pdf - page 1 (2026, <date>)` (`*` = cited). If the 2025 and 2026 policies differ, a `CONFLICT:` line follows and the answer mentions both, saying which is newer.

## Deliverable 8: assistants for documents, research and tables (live)

```powershell
k chat research "Compare the Alpha project charter v1 and v2: what changed?"
k chat tables "In the Beacon sales sample, what are the total sales per region?"
k chat tables "Delete the empty rows from the Alpha budget tracker."
```
**Expect:**
- `research` reads both charters and lists the differences with sources.
- `tables` gives totals calculated with SQL. Ask again with `--model claude-sonnet-5-5` if Haiku gets stuck.
- The delete request is refused: tables are read-only.

## Deliverable 9: when the documents do not say (live)

```powershell
k chat documents "What is the office wifi password?"
k chat documents "What is Meera's leave allowance and what is her wifi password?"
```
**Expect:** the first says the documents do not contain it, with no made-up answer. The second answers the leave part with a source and says the wifi part is not in the documents.

---

## Hannah's scenario in one run (free)

```powershell
python scripts\demo_m6.py
```
**Expect:** 9 steps: the accountant's folder refused; a copy counted once; v1 vs v2 shown with a conflict; a question with no answer; a crash and continue; the mislabelled column and blank rows; damage repaired; the score better or worse; the state of the index.

## Automated tests (free)

```powershell
python -m pytest -q
python -m pytest -v -rs -s tests/seed/test_m6_seed.py
```
**Expect:** everything passes. The seed test prints the unusable files, copies, contradictions, tables and the quality score per question. `tests/test_knowledge_models.py` proves nothing goes online while indexing, searching and answering.

## Clean up
```powershell
Remove-Item -Recurse -Force "$env:TEMP\m6"
```

---

## "Before you code": the plan

- `docs/m6-plan.md`: the one-page plan (risks, assumptions, open questions, how you know you are done).
- `docs/m6-design.md`: the design.
- `docs/gap-log.md`: the gaps in the brief and how each was filled (G83–G101 are M6).
