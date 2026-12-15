# M3 plan: Service layer and local API

**Builds on:** M1 (settings, observability, redaction) and M2 (repositories, history, merge rule, search, retention).

## What I will build
| Brief item | How |
|---|---|
| Service layer for calendar, tasks, notes, files | `assistant/services/`: plain Python classes, no HTTP inside; the API and later agents call the same methods |
| Local HTTP API + docs you can try in the browser | FastAPI under `/api/v1` and `/api/v2`; `/docs` is our own small page (no CDN, see G31) |
| Consistent, safe errors | One JSON shape `{"error": {code, message, details, request_id}}`; 500s never show internals |
| Single-token access | `Authorization: Bearer <ASSISTANT_API_TOKEN>`, compared in constant time; server refuses to start without one |
| Access boundary | `[workspaces]` in config.toml; every file operation goes through `assistant/boundary.py` |
| Out-of-date updates + safe retries | ETag/If-Match on every record (M2 merge rule); `Idempotency-Key` header stored in SQLite |
| Recurring events with exceptions, DST-safe | RRULE expanded in the event's own time zone (wall clock), exceptions keyed by the original local start |
| Rate and size limits | token bucket per client -> 429 + Retry-After; body over the limit -> 413 |
| API versions + phase-out plan | v1 (bare lists, deprecated, Sunset header) and v2 (paged envelope) |
| Event hooks for local scripts | `[[hooks]]` commands get a JSON event on stdin; every delivery is recorded and listable |
| Request-level observability | middleware records each request (run id, ts, duration, route, status, request id) |
| API tests with no network | FastAPI TestClient (in memory) |

## Seed items used (Seed Data Guide, M3 row)
| Seed item | Situation | Expected behaviour (decided before testing) |
|---|---|---|
| `calendar/events.json` | one-off, repeating, all-day, multi-zone | every occurrence ends after it starts; repeating events keep their local clock time across DST |
| `calendar/events.json` | clashes vs time-zone illusions | a clash is reported only when the UTC times really overlap |
| `calendar/partner-calendar-export.ics` | second tool's export | every VEVENT imports; importing twice adds nothing |
| `phrases/time-phrases.json` | how people phrase dates | the parser gives the expected answer or says "not understood", never a wrong time |
| `files/workspace` vs `workspace-old/`, `accountant/`, `journal/` | "restrict it to my work folder" | nothing outside is readable or even confirmed to exist; error identical to "no such file" |
| awkward names in `files/workspace` | accents, Hindi, spaces, long chains, hidden files | all normal files list and read; hidden files are invisible |

## Risks
* Boundary escapes: `..`, absolute paths, symlinks/junctions, `workspace-old` looking like `workspace` (string prefix). -> resolve links, then compare folder by folder (`os.path.commonpath`), uniform 404.
* DST: times that do not exist or happen twice. -> documented rule (RFC 5545 behaviour), tests for both.
* Duplicate writes when a script restarts. -> idempotency keys.
* Docs page pulling JavaScript from the internet (breaks "only LLM calls leave the machine"). -> own page.
* Hooks blocking requests or leaking secrets. -> run in a background thread, no shell, secrets removed from the script's environment.

## Assumptions / could not tell from the brief
See gap log G29–G42 (what the API may touch, hidden files, docs offline, what a clash is, DST rules, limits, v1 sunset, hook format, date phrases).

## Done when
* Every row above has a passing test (`python -m pytest`), and seed tests pass on the seed laptop.
* `assistant serve` starts on 127.0.0.1 only, `/docs` works offline, `scripts/demo_m3.py` runs the Aisha scenario.
* All M1/M2 tests still pass.
