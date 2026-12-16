# M5: run the app and try it by hand (PowerShell)

You need two PowerShell windows. Window 1 runs the server. Window 2 sends it requests.

This uses a throwaway data folder and **no LLM key**. Nothing costs money, and your real `data/` folder is not touched.

## Window 1: start the server

```powershell
cd C:\Users\lenovo\local-assistant
.venv\Scripts\activate
$d = "$env:TEMP\m5app"; New-Item -ItemType Directory $d -Force | Out-Null
"ASSISTANT_API_TOKEN=tok-0123456789abcdef0123" | Set-Content -Encoding ascii "$d\nokey.env"
python -m assistant --env-file "$d\nokey.env" --set data_dir="$d\data" serve
```

Change the `cd` path if the project is somewhere else on this laptop. Leave this window open: it is the running server.

## Window 2: setup (paste once)

These lines store the token and define a small helper, `Call`, that sends a request and prints the reply neatly.

```powershell
$H = @{ Authorization = "Bearer tok-0123456789abcdef0123" }; $B = "http://127.0.0.1:8765/api/v2"
function Call($m, $p, $body) { try { $a = @{ Method=$m; Uri="$B$p"; Headers=$H; ContentType="application/json" }; if ($body) { $a.Body = ($body | ConvertTo-Json -Depth 5) }; $r = Invoke-RestMethod @a; ConvertTo-Json -InputObject $r -Depth 6 } catch { "HTTP $($_.Exception.Response.StatusCode.value__): $($_.ErrorDetails.Message)" } }
```

## Window 2: try these, one at a time

**1. Providers and models with prices.** You should see anthropic with 4 models and `"key_present": false`. The key itself is never shown.
```powershell
Call GET "/llm/providers"
```

**2. The assistants.** You should see general, personal, calendar and tasks, each with its model and prompt version.
```powershell
Call GET "/assistants"
```

**3. The default model.** You should see `claude-opus-5-5` and the fallback order.
```powershell
Call GET "/llm/default-model"
```

**4. Add a model.** You should see the new model with its prices.
```powershell
Call POST "/llm/models" @{ id="my-test-model"; provider="anthropic"; tier=1; input_price="0.05"; output_price="0.25" }
```

**5. Update a model.** You should see `input_price` change to `0.06`.
```powershell
Call PATCH "/llm/models/my-test-model" @{ input_price="0.06" }
```

**6. Unknown default model.** You should see `HTTP 422`: not in the catalog.
```powershell
Call PUT "/llm/default-model" @{ model="nope" }
```

**7. Unavailable default model.** You should see `HTTP 422`: the key is not set, so the change is stopped.
```powershell
Call PUT "/llm/default-model" @{ model="claude-haiku-5-5" }
```

**8. Warnings before switching to a stronger, dearer model.** You should see "stronger model (tier 5 vs 4)" and "costs 2.0 times as much".
```powershell
Call GET "/llm/check?model=claude-fable-5-2"
```

**9. Chat when every model fails.** You should see `HTTP 503 llm_unavailable`, "No model could answer after 3 tries...", and a list of each try.
```powershell
Call POST "/assistants/general/chat" @{ message="hello" }
```

**10. The failed request is recorded.** You should see its input, 3 tries and the error.
```powershell
Call GET "/llm/requests"
```

**11. Total cost.** You should see the requests, failed requests and skipped tries.
```powershell
Call GET "/llm/usage"
```

**12. The retry and fallback settings.**
```powershell
Call GET "/llm/settings"
```

**13. The conversation is saved, although no model answered.**
```powershell
Call GET "/conversations"
```

**14. Memory.** You should see the Friday rule stored.
```powershell
Call POST "/memories" @{ content="Never schedule anything on Fridays"; category="scheduling_rule" }
Call GET "/memories"
```

**15. No token.** You should see `401 unauthorized`.
```powershell
Invoke-RestMethod "$B/llm/models"
```

## In a browser

1. Open http://127.0.0.1:8765/docs
2. Paste `tok-0123456789abcdef0123` into the token box.
3. Press **Send** on any endpoint.

This page is built into the app and loads nothing from the internet.

## Restart check

1. In Window 1, press `Ctrl+C`.
2. Run the `python -m assistant ... serve` line again.
3. In Window 2, run these. The conversation and the memory are still there.

```powershell
Call GET "/conversations"
Call GET "/memories"
```

## When finished

In Window 1, press `Ctrl+C`. Then run:

```powershell
Remove-Item -Recurse -Force "$env:TEMP\m5app"
```

## Optional: real answers with your own key (costs money)

**Window 1.** This uses your real `.env` but still the throwaway data folder:
```powershell
python -m assistant --env-file .env --set data_dir="$env:TEMP\m5app\data" serve
```

**Window 2.** Put the `ASSISTANT_API_TOKEN` from your `.env` into `$H`. Making Haiku the default first keeps it cheap: each message costs a fraction of a cent.
```powershell
$H = @{ Authorization = "Bearer <your token from .env>" }
Call PUT "/llm/default-model" @{ model="claude-haiku-5-5" }
Call POST "/assistants/general/chat" @{ message="hello, keep it short" }
Call GET "/llm/usage"
```
