# UI M6: knowledge and answers with sources

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| Choose a folder to index (only allowed folders); progress, what changed, what failed, "repair index" | Documents → Folders (`features/knowledge/IndexingPage.tsx`, `AddFolderDialog.tsx`): the folder picker offers only allowed folders and their subfolders as the backend lists them; each folder shows Up to date / N changes waiting / Indexing 128 of 214 files (live, with a bar) / Indexing failed + Try again / Folder no longer allowed; **Last run** (looked at, re-indexed, skipped, moved, gone, could not read, contradictions); **Could not read** with the reason per file; **Index health** with Repair index, Check again and Rebuild from scratch; a banner when the last run was interrupted and restarted | "indexes only an allowed folder, shows progress, what changed, what failed, and repairs" |
| Ask a question; the answer with its sources; click a source to open the passage with the matching text marked | Documents → Ask (`AskPage.tsx`): the documents assistant answers (streamed); `[S1]` marks become numbered chips; the Sources panel lists file, place, version, date and a short marked piece; a chip or "Open the passage" opens the passage, scrolled to the mark, with Previous/Next match and the passages before/after | "two documents disagree on the budget…" |
| Contradictions side by side, never hidden | Under an answer ("Contradiction found · Compare the sources") and on Documents → Contradictions & quality (`ConflictCard.tsx`, `QualityPage.tsx`): A and B side by side, the differing values marked, which one is newer; Mark A as correct / Mark B as correct / Ignore; decided and ignored ones stay listed with the decision and can be reopened | "keeps both sides after a decision…" |
| A clear "I could not find this" screen | `CouldNotFind` in `AskPage.tsx`: what was searched, the closest match against the relevance needed, which folders were searched, what to try; a separate message when the assistant may read no folder | "says clearly when the documents do not have the answer" |
| A quality screen: your own question set, run it, the score over time in a chart | Contradictions & quality: add questions (the right file and words, or "should not be answered"), remove them, Run my question set; the line chart shows the score per run and which setting changed between runs; each question says Found? Yes/No | "…tracks the score of your own question set" |

## The hard parts

**Marking the matching text inside long passages** (`lib/marking.ts`). The answer's sentences that cite source *n* give the clue (or the question, if none cites it). Every sentence of the passage scores 3 per shared value (amount, date, number: compared without spaces, commas and case) and 1 per shared word. The best sentence, and any scoring at least 75 % of it, is marked lightly; inside it the exact values and words are marked strongly. A "sentence" longer than 300 characters (a table row, text without full stops) is only marked around its hits. When nothing is shared, nothing is marked and the viewer says so: we never pretend. The viewer scrolls the first mark into view and steps through the matches. Tested on a passage of about 5,000 characters.

**Nothing from outside the allowed folders may ever appear on screen** (`features/knowledge/reach.ts`). The backend searches only inside each assistant's reach. The screens check again: a source, passage or contradiction whose folder is not an allowed folder right now is not shown ("1 source is not shown: its folder is not one of your allowed folders any more"). While the list of allowed folders is loading, nothing is shown. The test puts a salary file from a removed folder in the answer's sources and checks its text never appears.

## The scenario

Two documents give different budget numbers; the user asks which is right. The answer: "The most recent source says the Alpha budget is $1.4M (1). An earlier plan says $1.2M (2), so the two documents disagree." Under it: "Contradiction found · Compare the sources" → A (Alpha budget v3.xlsx, 3 Mar, **Newer**) "approved budget is **$1.4M**" next to B (Alpha plan (draft).docx, 12 Jan) "a total of **$1.2M**". "Lumi does not pick one. It shows both and tells you which is newer (A). You decide." On the Contradictions page the user marks A as correct; both statements stay visible, and later answers are told the user's choice.

## Backend additions

U-B11 (each search's outcome in the reply, `why` and `relevance` on sources), U-B12 (a question set kept in the app), U-B13 (mark which side of a contradiction is right; reopen). See the gap log.

## Not done

Stretch (filter answers by document type or date). Removing an indexed folder from the screen (the backend can: `DELETE /knowledge/sources/{name}`; not asked for).
