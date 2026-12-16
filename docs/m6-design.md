# M6 Design note: knowledge and RAG

## What was built and why

| Brief asks for | Built | Where |
|---|---|---|
| Index a folder the user chooses, many kinds of documents, through the job system | A **source** is a folder inside a workspace (with `exclude` patterns). Indexing is the M4 job kind `knowledge.index`: background, progress, cancel, retry, resume from a checkpoint. Nine formats; every other file is listed with the reason | `knowledge/indexer.py`, `parsers.py`, `jobs/handlers.py` |
| Keyword + meaning search, then re-ranking, explained | FTS5 (BM25) and embeddings, merged by reciprocal rank fusion, re-ranked by a local cross-encoder. Every passage carries its rank at each step and a sentence saying why | `knowledge/retrieval.py`, `models.py` |
| Respects the M3 boundary | Each assistant has a list of workspaces (`kb_access`). The filter is in the SQL and in the vector lookup, never applied afterwards. Excluded folders are never even listed | `knowledge/service.py` (`reach`), `storage/knowledge.py` |
| Only what changed; survives a crash; recover from damage | Size + time check, then content hash: unchanged, time only, moved, removed, copy. One transaction per document, a checkpoint after each file. `check` finds 7 kinds of damage, `repair` rebuilds from the files | `indexer.py`, `storage/knowledge.py` (`check`, `rebuild_keyword_index`) |
| Tracked quality score | A JSON question set; each run scored (hit, MRR, evidence, "not in documents", leaks), stored with the settings and models, compared with the previous run | `knowledge/evaluate.py` |
| Contradictions surfaced | Similar sentences in different documents with different numbers or dates; stored, listed, returned with every answer that uses them, dismissable | `knowledge/conflicts.py` |
| Answers show sources | Passages numbered `[S1]`…; the reply's `sources` say file, page / slide / sheet / rows, version, date and freshness; `cited` says which were used; unknown citations are flagged | `assistants/knowledge_tools.py`, `assistants/service.py` |
| Assistants for documents, research and tables | `documents` (search, list), `research` (+ read a whole document, find contradictions), `tables` (describe, read-only SQL, + document search) | `assistants/knowledge_tools.py`, `prompts/*.md` |
| Sensible behaviour when the answer is not there | Below `kb_min_relevance` the tool says NOT IN DOCUMENTS with the closest passages marked "not an answer"; the prompt makes the assistant say which part is missing | `retrieval.py`, `prompts/documents.md` |
| Stretch: the state of the index; why a passage ranked where it did | `knowledge status` (documents per status, unusable files and why, pending changes, models, reach); `why` on every passage | `service.py`, `retrieval.py` |

## One file through the indexer

```
list files (os.walk, no symlinks, no hidden files, excludes applied, each path checked by the boundary)
   -> moved and removed files first (same hash at a new path = moved, nothing re-read)
   -> each file, copies-looking names last:
        size+time unchanged ............ "unchanged", nothing read
        read bytes, re-stat ............ changed while reading? -> try again at the end
        same hash as before ............ "time_only"
        same hash as another document .. "copy" (indexed once, listed as a copy)
        parse -> problem? .............. "empty" / "scanned" / "unreadable" / "unsupported" / "too_big" + reason
        passages (<= 1200 chars, 150 carried over, never across two places)
        embed "title | place\ntext" -> ONE transaction: document + passages + keyword rows
        look for contradictions with the nearest passages of other documents
   -> checkpoint {"done": [...], "report": {...}} after every file
```

## One question through retrieval

```
question + the assistant's workspaces
   -> keyword:  FTS5 MATCH (prefix words, OR, stop words out), BM25, only indexed documents in reach
   -> meaning:  cosine similarity against the vectors in reach (numpy; cached until the index changes)
   -> fuse:     reciprocal rank fusion (k = 60) of the two lists, kb_candidates from each
   -> re-rank:  cross-encoder score 0..1 for each candidate
   -> same text in two files -> shown once, "also in ..."
   -> best score < kb_min_relevance  -> enough = False (NOT IN DOCUMENTS)
   -> for what is shown: freshness (file changed / gone since indexed), versions (how many, which newest),
      open contradictions touching these passages
```

## Storage (migration 0006, SQLite only)

`kb_sources`, `kb_documents` (status, problem, hash, version key and label), `kb_chunks` (text, place,
float32 vector, model), `kb_fts` (FTS5 over title and text), `kb_conflicts`, `kb_eval_runs`, `kb_state`
(a generation counter that changes with every write, so caches know when they are stale).

## Models and the network

Two small models from Hugging Face, ~90 MB each, used on the CPU: `all-MiniLM-L6-v2` (meaning
vectors, 384 numbers) and `ms-marco-MiniLM-L-6-v2` (re-ranking). They are downloaded once by
`knowledge download-models`, into `data/models/`. Before any Hugging Face code is imported the app
sets `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, telemetry off, and loads with
`local_files_only=True`. Without the models, indexing and search answer 503 `knowledge_unavailable`
with the command to run. Tests: `test_knowledge_models.py` (forced offline even when the computer
says otherwise; nothing opens a socket while indexing, searching and answering).

## Deviations / limits

* **No ChromaDB** (gap log G84): it pulled in Kubernetes and telemetry packages. Vectors are in
  SQLite, compared with numpy: fine for thousands of passages on a laptop. Past ~100,000 passages
  an approximate index would be needed.
* **The threshold is model-specific** (G85): 0.02 was measured on the default re-ranker. Changing
  the model means measuring again with `knowledge eval`.
* **Contradictions are a heuristic** (G90): stated amounts and dates only, not "yes" vs "no" in
  words; numbered labels and table rows are ignored. False alarms can be dismissed.
* **Equal scores keep the search order**: two versions of the same text can rank the older one
  first; the passage then says "OLDER version - newest is …" and the prompt tells the assistant to
  prefer the newest and mention the difference.
* **No OCR** (G88). **Old Office formats** (.doc, .xls, .ppt) are listed as unsupported.
* **The quality score measures retrieval**, not the wording of the final answer (G91): it is free and
  gives the same number every time. Judging answers with an LLM would cost money on every run.
