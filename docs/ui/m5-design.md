# UI M5: models, cost and first assistants

## What was built

| Brief deliverable | Where | Checked by |
|---|---|---|
| Chat with each assistant: general, personal, calendar and task | Assistant buttons above the chat (`features/chat/ChatScreen.tsx`, `assistants.ts`); a conversation stays with the assistant that answered in it; `/assistants` lists every assistant, its model, and opens its chat | "the calendar assistant moves an event…", "each assistant can get its own model" |
| A card of what changed, with a link to it | `ActionCards` in `features/chat/TurnParts.tsx`: one card per change, "View task / event / note" (no link for a deleted record), "Done" | same |
| Markdown shown, scripts and hidden links cannot run | `components/SafeMarkdown.tsx` (react-markdown + remark-gfm), `lib/links.ts` | "shows Markdown, but scripts, risky links and images cannot run or load" |
| Models screen: providers, models, prices; choose the default; if not available, stop and say why | `features/models/ModelsScreen.tsx`, `useModelSwitch.tsx`, `SwitchDialog.tsx` | "an unavailable model cannot become the default…", "a stronger model needs a yes…" |
| Cost per message and in total; failed tries, fallbacks and what was tried | `CostLine` under every reply ("Show cost detail": every call and try, why that model, the exact sum); `features/models/UsageScreen.tsx` (today, week, month, per day, by model, every call with its tries) | "the first model times out and the fallback answers…", "totals are exact…" |
| A clear error when every model has failed | `FailedReply` in `TurnParts.tsx`: "None of the models could answer", each model and what went wrong, "not charged", Send again | "when every model fails, shows every try…" |

## The hard parts

**Safe display of text we do not control.** Model text goes through react-markdown, which never turns raw HTML into elements, so `<script>`, `onerror=` or `<iframe>` cannot run. Links are judged one by one (`lib/links.ts`): only http(s) and mailto open (new tab, `noopener noreferrer`, no referrer), app paths stay in the app, and everything else (`javascript:`, `data:`, `file:`…) becomes "link blocked: this type of link is not allowed". If a link's words hide where it goes, the real address is shown next to it. Images are not loaded (loading one would contact the internet); their description is shown. The user's own messages stay plain text.

**Cost numbers must add up exactly.** The backend sends money as exact decimal text. The UI never turns it into a float: `sumUsd` adds amounts as whole numbers of 10⁻¹² dollars (BigInt), and `formatUsdExact` shows every digit ("$0.00138", not "$0.00"). The cost detail adds all tries and says "= the cost of this reply"; the by-model table says "the rows add up exactly". If they ever did not, the screen would say so instead of hiding it.

**The scenario.** The first model times out and the fallback answers. Under the reply: "model claude-sonnet (fallback) · $0.00138 · Show cost detail" → "Try 1 · gpt-4o · failed: timeout (timed out after 20 s) · $0.00", "Try 2 · claude-sonnet · answered in 3.1 s · $0.00138 — why this model: fallback 1 after timeout", "All tries together: $0.00138 = the cost of this reply". Usage & cost shows the same call with a "fallback" badge and the total time with waits.

## Not done

Stretch (two models side by side). "Add model" from the design: the backend can (POST /llm/models) but the brief does not ask for it, so it is left for later.
