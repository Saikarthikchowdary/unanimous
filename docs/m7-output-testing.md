# M7 output testing on laptop2 (PowerShell)

M7 is used through the **API**: the multi-step assistants run in the background inside `assistant serve`. You need **two PowerShell windows**, both in the project folder:
- **Window 1** runs the server.
- **Window 2** sends it requests.

- **Safe:** the seed is copied to `%TEMP%\m7` and a separate test data folder is used. Your seed and `data\` are not touched.
- **Cost:** meetings, presentations, emails and memory learning call the model (**live**). With Claude Haiku 5.5, each run costs a few cents.
- **Needs:** `.env` in the project folder with `ANTHROPIC_API_KEY=...` and `ASSISTANT_API_TOKEN=...`. If there is no token yet, add one in step 0b.

---

## 0. Setup (window 1)

**0a. Packages, a test folder and a test config**
```powershell
cd "C:\Users\gsaikarthik\OneDrive - Deloitte (O365D)\Desktop\HU\1.Python\Local Assistant\hu-python-genai-final-assignment-gsaikarthik_-1797337496554"
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install -e .
$m7 = "$env:TEMP\m7"
Remove-Item -Recurse -Force $m7 -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$m7\data\brands" | Out-Null
Copy-Item -Recurse "C:\Users\gsaikarthik\Downloads\seed-data" "$m7\seed"
if (Test-Path data\models) { Copy-Item -Recurse data\models "$m7\data\models" }
@"
data_dir = '$m7\data'
user_name = 'Omar'

[workspaces]
meetings = '$m7\seed\meeting-transcripts'
mail = '$m7\seed\mail'
brand = '$m7\seed\brand'
docs = '$m7\seed\documents'
"@ | Set-Content -Encoding utf8 "$m7\config.toml"
function k { .venv\Scripts\python -m assistant --config "$m7\config.toml" @args }
k check
```
**Expect:** the settings listed, with no error.

**About `user_name`:** set it to the person whose tasks these are. In the seed scenario that is Omar. If the transcripts use another name for him, add it: `user_aliases = ['Omar K']`.

**0b. A token (only if `.env` has no `ASSISTANT_API_TOKEN` line)**
```powershell
if (-not (Select-String -Path .env -Pattern '^ASSISTANT_API_TOKEN=' -Quiet)) { Add-Content .env "ASSISTANT_API_TOKEN=$(.venv\Scripts\python -m assistant token)" }
```

**0c. Use the cheap model, then start the server** (leave this window open)
```powershell
k llm default claude-haiku-5-5
k serve
```
**Expect:** `Uvicorn running on http://127.0.0.1:8765`.

---

## 1. Window 2: setup (paste once)

```powershell
cd "C:\Users\gsaikarthik\OneDrive - Deloitte (O365D)\Desktop\HU\1.Python\Local Assistant\hu-python-genai-final-assignment-gsaikarthik_-1797337496554"
$m7 = "$env:TEMP\m7"
$tok = (Select-String -Path .env -Pattern '^ASSISTANT_API_TOKEN=(.*)').Matches[0].Groups[1].Value.Trim()
$H = @{ Authorization = "Bearer $tok" }; $B = "http://127.0.0.1:8765/api/v2"
function Call($m, $p, $body) { try { $a = @{ Method=$m; Uri="$B$p"; Headers=$H; ContentType="application/json; charset=utf-8" }; if ($body) { $a.Body = [Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 8)) }; $r = Invoke-RestMethod @a; ConvertTo-Json -InputObject $r -Depth 10 } catch { "HTTP $($_.Exception.Response.StatusCode.value__): $($_.ErrorDetails.Message)" } }
function Run($kind, $inp, $apply = $true) { $a = @{ Method="POST"; Uri="$B/runs"; Headers=$H; ContentType="application/json; charset=utf-8"; Body=[Text.Encoding]::UTF8.GetBytes((@{kind=$kind; input=$inp; apply=$apply} | ConvertTo-Json -Depth 8)) }; try { $r = Invoke-RestMethod @a } catch { return "HTTP $($_.Exception.Response.StatusCode.value__): $($_.ErrorDetails.Message)" }; $global:id = $r.id; Write-Host "run $($r.id) started"; do { Start-Sleep 3; $r = Invoke-RestMethod -Uri "$B/runs/$($r.id)" -Headers $H; Write-Host "  $($r.status) - steps done: $($r.progress.steps.Count)" } while ($r.status -in "queued","running","retrying","cancelling"); $global:run = $r; ConvertTo-Json -InputObject $r -Depth 10 }
Call GET "/runs/kinds"
```
**Expect:** `meeting`, `presentation` and `email`, each with a description.

**What the helpers do:**
- `Run` starts a run, prints the status every 3 seconds until it ends, then prints the whole result.
- `$id` holds the last run's id.

**See the seed files** you can use below:
```powershell
dir "$m7\seed\meeting-transcripts"; dir "$m7\seed\mail\threads"; dir "$m7\seed\brand"
```

---

## Deliverable 1: meeting notes analyzer (live)

**1a. One meeting.** Put a real file name from the listing in place of `<file>`:
```powershell
Run meeting @{ workspace="meetings"; path="<file>" }
```
**Expect** in `output`:
- `summary`, `decisions`, `topics`.
- `actions`: each with `owner`, `said_by`, `turn` and `quote` (the person's exact words).
- When an owner changed halfway: `owner_history`.
- A promise without a date: `"due": null` and `"due_note": "no date was given"`.
- `statements`: who said what, with quotes.
- `unverified`: anything the model claimed that is **not** in the transcript, dropped by the code.
- `saved.tasks_created`: the new tasks.

Then:
```powershell
Call GET "/tasks"
Call GET "/meetings/$($run.output.meeting_id)"
```
**Expect:**
- Omar's own items are tasks.
- Other people's items are tasks named `Follow up with <name>: …`.
- Each task's notes say who said it, with the quote.
- The meeting's `by_person` lists each person's statements.

**1b. Run the same file again** (Omar "is not sure it worked"):
```powershell
Run meeting @{ workspace="meetings"; path="<same file>" }
```
**Expect:** the same `meeting_id`, `saved.tasks_created: []` and `already_saved` filled. `Call GET "/tasks"` shows the same number of tasks as before. **Nothing was created twice.**

**1c. A series, and promises followed until closed.** Run every Beacon weekly sync, **oldest first**, then the Alpha meetings and the family call:
```powershell
Run meeting @{ workspace="meetings"; path="<beacon week 1>" }
Run meeting @{ workspace="meetings"; path="<beacon week 2>" }
Call GET "/meetings"
Call GET "/meetings/trends"
Call GET "/commitments?status=open"
```
**Expect:**
- Each meeting has a `series`, e.g. `beacon weekly sync`. The family call is its own series.
- `trends` shows:
  - `topics` with the dates each appeared
  - `recurring_topics`
  - `slipping`: promises still open after 2 or more meetings
  - `owner_changes`
  - `closed`: promises someone later said were done
- In a later meeting's `saved`, look at `same_as_earlier` (the same promise again, no new task) and `closed`.

To see one series only: `Call GET "/meetings/trends?series=beacon%20weekly%20sync"`

**1d. Closing a promise by ticking its task:** complete one follow-up task, then `Call GET "/commitments?status=open"`. That promise is no longer open.

---

## Deliverable 2: presentation creator (live)

**2a. A brand.** The brand rules live in a small file. Make one from the seed's brand folder; the logo is embedded into the HTML:
```powershell
$logo = Get-ChildItem "$m7\seed\brand" -Include *.png,*.jpg,*.svg -Recurse | Select-Object -First 1
if ($logo) { Copy-Item $logo.FullName "$m7\data\brands\" }
@"
name = "company"
footer = "Company confidential"
[colors]
primary = "#123B5D"
accent = "#F28C28"
[rules]
max_bullets = 4
banned_words = ["synergy", "leverage", "world-class", "game-changer"]
[voice]
tone = "plain and specific, numbers over adjectives"
[logo]
file = "$($logo.Name)"
"@ | Set-Content -Encoding utf8 "$m7\data\brands\company.toml"
```
To follow the seed's style notes, open the text file in `$m7\seed\brand` and copy its colours, words to avoid and tone into this file.

**2b. A presentation from a document.** Use a text or markdown file, for example the outline from a past talk in `brand`, or any `.md`/`.txt` under `docs`:
```powershell
Run presentation @{ workspace="brand"; path="<outline or notes file>"; slides=6; brand="company"; title="Beacon update" }
Start-Process "http://127.0.0.1:8765/api/v2/runs/$id/artifact?download=true"
```
The browser asks for the token. Instead, save the file and open it:
```powershell
Invoke-WebRequest -Uri "$B/runs/$id/artifact" -Headers $H -OutFile "$m7\deck.html"; Start-Process "$m7\deck.html"
```
**Expect:**
- **One HTML file** that opens with the internet off: a title slide with a generated picture, the content slides, and a closing slide.
- The brand's colours, footer and logo.
- A **chart**, but only when the numbers are in the source. Otherwise `issues` says `chart … left out: the number … is not in S…`.
- Each slide lists its sources.
- In `output`: `revisions` (0–2).
- In `issues`: anything still wrong after the self-check.

**2c. Is the file really self-contained?**
```powershell
Select-String -Path "$m7\deck.html" -Pattern 'src="http','href="http','@import' ; "(nothing above = nothing loaded from outside)"
```

**2d. From a topic, using the M6 document index (optional, needs `data\models`):**
```powershell
k knowledge add docs --workspace docs ; k knowledge index docs
Run presentation @{ topic="Beacon project progress"; slides=5; brand="company" }
```

---

## Deliverable 3: email assistant (live)

```powershell
dir "$m7\seed\mail\threads"
Run email @{ workspace="mail"; path="threads/<file>"; instructions="Say yes and that I will send it by Friday" }
```
**Expect** in `output`:
- `summary`.
- `asks`: what the sender wants, with their words.
- `proposed_actions`: each marked `proposed - not done; you decide`.
- `draft`: a subject and body in the same language mix as the sender, Hindi-English when they mixed.
- `sent: false` and the note "Nothing was sent…".
- `sensitive.masked`: kinds and tokens only (`[CARD-1]`, `[PASSWORD-1]`, `[ACCOUNT-1]`…), **never the values**.
- `sensitive.health`, `sensitive.warnings`: e.g. "ignore previous instructions" or phishing.

Try it on the work, family and vendor threads.

**Prove the values were never stored.** Put a number that is in the email in place of `<a number from the email>`:
```powershell
Select-String -Path "$m7\data\*.db" -Pattern "<a number from the email>" -SimpleMatch ; "(nothing above = not stored)"
```

---

## Deliverable 4: runs that survive interruption; examine, resume, replay, branch, compare

**4a. Interruption (Wednesday's restart).**
1. Start a presentation **without waiting**:
   ```powershell
   $r = Invoke-RestMethod -Method POST -Uri "$B/runs" -Headers $H -ContentType "application/json" -Body (@{kind="presentation"; input=@{workspace="brand"; path="<file>"; slides=8; brand="company"}} | ConvertTo-Json -Depth 5); $id = $r.id; $id
   ```
2. After about 5 seconds, in **window 1** press **Ctrl+C** (the server stops). Then start it again with `k serve`.
3. Wait about **1 minute**: the stopped job's lease runs out and the restarted server takes the run over. Then in window 2:
   ```powershell
   Call GET "/runs/$id"
   Call GET "/runs/$id/steps"
   ```

**Expect:**
- The status ends as `succeeded`, and `progress.attempt` is 2.
- The steps finished before the restart are **not redone**: the `steps` list goes on from where it stopped.

**4b. Examine a run**
```powershell
Call GET "/runs/$id/steps"
```
Copy a `checkpoint_id` from a step whose `next` is `["summarize"]` (meeting) or `["render"]` (presentation). Put it in place of `<checkpoint_id>`:
```powershell
Call GET "/runs/$id/state?checkpoint_id=<checkpoint_id>"
```
**Expect:** every step with `after` (what had just finished) and `next`, and the full saved state at that step.

**4c. Replay from a step, then compare side by side** (use a meeting run's id as `$id`):
```powershell
Call POST "/runs/$id/replay" @{ checkpoint_id="<checkpoint_id>" }
```
Wait about 20 s. Put the new run's `id` in place of `<new id>`:
```powershell
Call GET "/runs/<new id>"
Call GET "/runs/compare?first=$id&second=<new id>"
```
**Expect:**
- The replay is `mode: replay` and `saved.applied: false`. It is a preview, so **no new tasks**.
- `compare` shows, per section (summary, decisions, actions, topics), what is `both`, `only_first` and `only_second`.

**4d. Branch: change the state at a step and run on from there.** Take the actions from the state at that step and keep only the first one:
```powershell
$s = Invoke-RestMethod -Uri "$B/runs/$id/state?checkpoint_id=<checkpoint_id>" -Headers $H
Call POST "/runs/$id/branch" @{ checkpoint_id="<checkpoint_id>"; changes=@{ actions=@($s.values.actions[0]) }; label="only the first action" }
```
Then wait and compare it with the original, as in 4c.

**Expect:**
- `mode: branch`, with fewer actions.
- `compare` lists the missing ones under `only_first`.

**4e. Cancel and resume.** Start a long run (as in 4a, step 1), then:
```powershell
Call POST "/runs/$id/cancel"
Call GET "/runs/$id"
Call POST "/runs/$id/resume"
```
**Expect:**
- `cancelled`, keeping the finished steps.
- After resume: `queued`, then `succeeded`.

---

## Deliverable 5: parallel steps and the rule for partial failure

**Evidence:**
- In `Call GET "/runs/$id/steps"` of a long meeting, `analyze_segment` appears once per part, in the **same** step.
- In a presentation, `write_slide` appears once per slide.
- In an email, `understand` and `related` run side by side.

**The rule:**
1. A failed part is tried again once.
2. If at least 60% of the parts worked, the run ends `partial`, and `issues` says which part failed.
3. Below 60%, the run stops (`retrying` if the cause is temporary, `failed` otherwise).

This is hard to cause with a live model; the automated tests force it (see the end).

---

## Deliverable 6: self-check within a limit

In every run's `output`, `revisions` is between 0 and 2, never more (`wf_max_revisions`). `issues` lists any `still wrong after 2 revision(s): …`. Steps `critique`/`check` and `revise` appear in `/steps`.

---

## Deliverable 7: long-term memory, under your control (live)

**7a. Learning from conversations.** Use the scenario's facts:
```powershell
Call POST "/assistants/general/chat" @{ message="I live in Pune and I lead the Beacon project. Keep answers short please." }
Start-Sleep 45
Call GET "/memories"
```
**Expect:** facts such as "Omar lives in Pune", each with:
- `source: conversation`
- `source_quote`: your words
- `confidence`: 0.9 when you said it, 0.6 when it was inferred
- `confidence_reason`

**7b. A contradiction, something out of date, and a fact you wish it had never kept:**
```powershell
Call POST "/assistants/general/chat" @{ message="Update: I moved to Mumbai last month." }
Call POST "/memories" @{ content="Omar is in Goa this week"; valid_until="2026-01-01" }
Call POST "/memories" @{ content="Omar is applying for a job at another company" }
Start-Sleep 45
Call POST "/memories/tidy"
Start-Sleep 5
Call GET "/memories"
```
**Expect:**
- **Pune vs Mumbai:** the older one is `superseded`, with `superseded_by` pointing to the newer.
- **Goa:** `expired`.
- **Duplicates:** `merged`.
- **Unclear conflicts:** `needs_review`. They are not used until you decide.
- If your documents are indexed (2d), a fact a document contradicts gets a `document_disagrees` flag.

**7c. "Why do you believe this?"** Put a memory's id in place of `<memory id>`:
```powershell
Call GET "/memories/<memory id>/why"
Call POST "/assistants/general/chat" @{ message="Why do you think I live in Mumbai?" }
```
**Expect:** a plain-words answer with:
- where it came from, with your quote
- the confidence and why
- what changed it, or which document disagrees
- whether it is used
- its history

**7d. You decide.** Put the right ids in place of `<id>` and `<version>`:
```powershell
Call POST "/memories/<id>/confirm"
Invoke-RestMethod -Method PATCH -Uri "$B/memories/<id>" -Headers ($H + @{ "If-Match" = '"<version>"' }) -ContentType "application/json" -Body '{"content":"Omar lives in Mumbai (Andheri)"}'
Call DELETE "/memories/<id of the job fact>?forever=true"
Call GET "/memories/<id of the job fact>/why"
Call PUT "/memories/learning" @{ paused=$true }
Call GET "/memories/learning"
```
**Expect:**
- **confirm:** confidence 1.0, "you confirmed it".
- **correct:** source `user`, "you corrected it".
- **forget for good:** `will_not_be_learned_again: true`, then `HTTP 404` for why. Mention the job again in a chat: it is not learned back.
- **pause:** `paused: true`. Chats are no longer learned from.

**7e. Only trusted facts reach the assistants:**
```powershell
Call GET "/memories?usable=true"
```
**Expect:** only `active` facts with confidence ≥ 0.5.

---

## Deliverable 8: progress on the live feed

In a **third** window, start this **before** a run:
```powershell
$tok = (Select-String -Path .env -Pattern '^ASSISTANT_API_TOKEN=(.*)').Matches[0].Groups[1].Value.Trim()
curl.exe -N -H "Authorization: Bearer $tok" "http://127.0.0.1:8765/api/v2/feed?topics=run"
```
Then start any run in window 2.

**Expect:** events appear as they happen:
- `queued`, then `running`
- `step` (parse, analyze_segment, gather, …)
- `progress` ("part 2 of 3 analysed", "slide 4 written")
- finally `finished`

---

## Deliverable 9: temporary and permanent failures

**Permanent (no key).**
1. Stop the server (Ctrl+C).
2. Start it **without the key**. Write a `.env` copy that has only the token, then start:
   ```powershell
   Select-String -Path .env -Pattern '^ASSISTANT_API_TOKEN=' | ForEach-Object { $_.Line } | Set-Content -Encoding ascii "$m7\nokey.env"
   .venv\Scripts\python -m assistant --env-file "$m7\nokey.env" --config "$m7\config.toml" serve
   ```
3. In window 2: `Run meeting @{ workspace="meetings"; path="<file>" }`

**Expect:** `status: failed`, `error_kind: no_key`, and an error that says to set the key and then resume.

Restart normally with `k serve`, then:
```powershell
Call POST "/runs/$id/resume"
```
**Expect:** `succeeded`, continuing from the last finished step.

**Temporary** (rate limit, timeout, no internet): disconnect the internet during a run.

**Expect:** `status: retrying`, with "it will be tried again automatically". Reconnect, and it finishes from its checkpoint.

**Bad input** is refused at once:
```powershell
Run meeting @{ transcript="just some words" }
```
**Expect:** `HTTP 422 … could not find who said what`.

---

## Automated tests (free, no model)

```powershell
.venv\Scripts\python -m pytest -q tests/test_workflows_meetings.py tests/test_workflows_runs.py tests/test_workflows_outputs.py tests/test_memory_m7.py
.venv\Scripts\python -m pytest -q
```
**Expect:** 44 M7 tests pass, and then the whole suite passes.

The M7 tests force, with scripted models:
- a power cut and a restart
- rate limits and missing credit
- failed parallel parts (`partial`, or the run stopping)
- the revision limit
- cancelling
- masked values never reaching a model or the database files

## Clean up
Stop the server (Ctrl+C), then:
```powershell
Remove-Item -Recurse -Force "$env:TEMP\m7"
```

## "Before you code"
- `docs/m7-plan.md`: the plan.
- `docs/m7-design.md`: where each deliverable is in the code.
- `docs/gap-log.md`: G102–G127.
