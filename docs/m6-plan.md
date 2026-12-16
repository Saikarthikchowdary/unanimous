# M6 plan: knowledge and RAG (one page, written before coding)

## Goal
Let the assistant answer from the user's own documents, with sources, inside the folders it is allowed to reach, and keep the index in step with the files on disk.

## How I will know I am done (one line per deliverable)
| Deliverable | Done when |
|---|---|
| Index a chosen folder, many formats, through the job system | `knowledge.index` is an M4 job kind. It reads md, txt, csv, html, json, pdf, docx, xlsx and pptx. Unreadable files are listed with the reason. |
| Hybrid retrieval plus re-ranking, explained | Keyword (FTS5 BM25) and meaning (embeddings) results are merged with RRF, then re-ranked by a cross-encoder. Every result shows its rank at each stage. |
| Respects the M3 boundary | Each assistant has a list of workspaces it may reach. The filter is inside the database query, so a test with a perfect keyword match from a blocked workspace returns nothing. |
| Incremental, crash-safe, repairable | Unchanged files are skipped. Moved or renamed files are not re-read. Each document is written in one transaction. A crash mid-run is resumed. `knowledge check` finds damage and `knowledge repair` rebuilds from the files. |
| Tracked quality score | `knowledge eval` scores retrieval on a question set (hit@k, MRR, "no answer" handling, boundary leaks), stores every run, and shows the change since the previous run. |
| Contradictions surfaced | Pairs of similar statements in different documents that disagree on a number or date are stored, listed, and shown next to the answer. They are never silently resolved. |
| Answers show sources | The reply's data holds `sources` (path, page, sheet or rows) and the `[S1]` markers used in the text. A citation to a passage that was never returned is flagged. |
| documents / research / tables assistants | Three new assistants. `tables` answers with read-only SQL over the spreadsheet, so totals are calculated, not guessed. |
| Sensible "not in the documents" | When the best re-rank score is below a threshold the tool says NOT IN DOCUMENTS, and the assistant says so instead of guessing. A half-answered question says which part was found. |

## Risks
- **Model download.** sentence-transformers fetches models from the internet, but only LLM calls may leave the machine. Plan: a one-time `knowledge download-models` setup step. The app then forces Hugging Face offline mode and turns its telemetry off.
- **Heavy dependencies.** torch is large. It is loaded lazily, so `serve` and the CLI stay fast when no document work is done.
- **Tests must not need the real models.** Fake embedder and re-ranker (deterministic word vectors) are used in tests, as M5 used fake LLMs. One optional test uses the real models when they have been downloaded.
- **Contradiction detection gives false positives.** It is kept as "possible contradiction" with both statements shown. The user decides.
- **Files change while indexing.** Each file is re-checked after reading. If it changed meanwhile, it is re-read on the next pass, never stored half-old and half-new.
- **Damaged index.** The files are the source of truth, so the index can always be rebuilt from them.

## Assumptions
- The vector store is SQLite: vectors are stored as bytes and compared with numpy. ChromaDB was considered and not used (gap log G84).
- An indexed folder must be inside a workspace from `config.toml` (the M3 boundary). Folders outside the workspaces, such as the accountant's folder, cannot even be named.
- Exact copies (same content) are indexed once and listed as copies. Versions (v1 and v2, 2025 and 2026) are kept and shown with their dates, so the user sees which is newer.
- No OCR. Scanned images and PDFs without a text layer are listed as "scanned: no text layer".

## What the brief does not say (decided in docs/gap-log.md, G83 onwards)
- Which formats count as "several kinds".
- How "re-ranks" should be done.
- What "damaged index" means.
- Which questions belong in the question set.
- What counts as a contradiction.
- How assistants' reach is configured.
- What to do with near-copies and drafts.
- Whether the quality score uses an LLM. It does not: it is retrieval-only, free and repeatable. An LLM answer check is optional.

## What changed while building (added after coding)
- **The "not in the documents" threshold** was planned at 0.2. Measured with the real re-ranker, real answers in other words score about 0.05 and unrelated questions at most 0.001, so it is 0.02 (G85).
- **Contradictions**: a folder of numbered notes gave 1171 false alarms. Numbered labels and table rows are now ignored, with at most 3 per pair of documents (G90).
- **Two sources over the same files** take documents from each other, so they are now refused (G96).
- **A killed CLI run** is picked up again once its lease runs out, and the CLI says when (G95).
- **A config.toml saved with a BOM** (Notepad, PowerShell 5.1) could not be read; it now can (G101).
