"""Command-line tool.

    assistant check                      validate settings, show each value and where it came from
    assistant runs [--last N]            list recent runs (newest first) with a short summary
    assistant db status|upgrade|backup   database version, upgrade (with backup), manual backup
    assistant db downgrade REVISION      go back to an earlier schema (backup first)
    assistant retention rules|preview|apply
    assistant search TEXT                full-text search over notes, tasks and messages
    assistant seed check                 is seed_dir pointing at a complete seed folder?
    assistant seed import [--old-todo]   load seed notes, tasks, events, conversations (safe to repeat)
    assistant llm models                 models, prices (US$ per million tokens), whether each can be used
    assistant llm default [MODEL] [--confirm]   show or change the default model (checked first)
    assistant llm usage [--by day] [--since 2026-03-01] [--explain]   where the money went
    assistant chat ASSISTANT TEXT [--conversation ID] [--model M]  talk to an assistant (calls the model)
    assistant history [CONVERSATION_ID]  read conversations - no model, works offline
    assistant knowledge download-models  the ONE step that downloads: the local embedder and re-ranker (M6)
    assistant knowledge add NAME --workspace W [--path P] [--exclude X ...]   choose a folder to index
    assistant knowledge index NAME [--full]   index it now (a background job: only what changed)
    assistant knowledge status|sources|documents|conflicts|check|repair [--rebuild]
    assistant knowledge search TEXT [--assistant A]   find passages, with why each ranked where it did
    assistant knowledge eval QUESTIONS.json [--label L] | eval --history   the tracked quality score
    assistant token                      print a new random API token to put in .env
    assistant serve                      start the local API on 127.0.0.1 (docs at /docs), with the
                                         background workers and the scheduler (M4)
    assistant --set log_level=DEBUG ...  override any non-secret setting for this run only
"""

import argparse
import secrets
import sys

from assistant import observability
from assistant.bootstrap import open_data, start
from assistant.domain import utc_now
from assistant.seed import check_seed, import_old_todo_csv, import_seed, seed_status_line
from assistant.settings import LIVE_SETTINGS, SECRET_SETTINGS, Settings, SettingsError, setting_sources


def parse_overrides(pairs: list[str]) -> dict:
    overrides = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        name = name.strip()
        if not sep:
            raise SettingsError(f"--set expects NAME=VALUE, got '{pair}'")
        if name in SECRET_SETTINGS:
            raise SettingsError(f"'{name}' is a secret: put it in .env, not on the command line")
        overrides[name] = value.strip()
    return overrides


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="assistant", description="Local Desktop Assistant")
    parser.add_argument("--config", default="config.toml", help="settings file (default: config.toml)")
    parser.add_argument("--env-file", default=".env", help="secrets file (default: .env)")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="override a setting for this run only (repeatable)")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("check", help="validate settings and show where each value came from")
    runs = commands.add_parser("runs", help="list recent runs, newest first")
    runs.add_argument("--last", type=int, default=10)

    db = commands.add_parser("db", help="database version, upgrade, downgrade, backup")
    db.add_argument("action", choices=["status", "upgrade", "downgrade", "backup"])
    db.add_argument("revision", nargs="?", help="target revision for downgrade, e.g. 0001 or base")

    keep = commands.add_parser("retention", help="how long data is kept")
    keep.add_argument("action", choices=["rules", "preview", "apply"])

    find = commands.add_parser("search", help="search notes, tasks and messages")
    find.add_argument("text", nargs="+")

    seed = commands.add_parser("seed", help="seed (sample) data")
    seed.add_argument("action", choices=["check", "import"])
    seed.add_argument("--old-todo", action="store_true", help="also import tasks/old-todo-export.csv")

    llm = commands.add_parser("llm", help="models, the default model, usage and cost")
    llm.add_argument("action", choices=["models", "default", "usage"])
    llm.add_argument("model", nargs="?", help="for 'default': the new default model")
    llm.add_argument("--confirm", action="store_true", help="go ahead although the model is stronger or dearer")
    llm.add_argument("--by", default="model", help="usage: model, provider, assistant, purpose, day, prompt_version")
    llm.add_argument("--since", help="usage: first day, e.g. 2026-03-01")
    llm.add_argument("--explain", action="store_true", help="usage: the costliest turns and why")

    chat = commands.add_parser("chat", help="send one message to an assistant (calls the model)")
    chat.add_argument("assistant", choices=["general", "personal", "calendar", "tasks", "documents", "research",
                                            "tables"])
    chat.add_argument("text", nargs="+")
    chat.add_argument("--conversation", help="continue this conversation")
    chat.add_argument("--model", help="use this model for this message")
    chat.add_argument("--confirm", action="store_true")

    kb = commands.add_parser("knowledge", help="documents: index folders, search, contradictions, quality (M6)")
    kb.add_argument("action", choices=["download-models", "sources", "add", "remove", "index", "status", "documents",
                                       "search", "conflicts", "check", "repair", "eval"])
    kb.add_argument("words", nargs="*", help="add/remove/index: the source name; search: the question; "
                                             "eval: the question-set file")
    kb.add_argument("--workspace", help="add: the workspace (from config.toml) the folder is in")
    kb.add_argument("--path", default="", help="add: the folder inside the workspace (default: all of it)")
    kb.add_argument("--exclude", nargs="*", default=[], help="add: folders or patterns to stay out of")
    kb.add_argument("--full", action="store_true", help="index: read every file again")
    kb.add_argument("--rebuild", action="store_true", help="repair: empty the index and read everything again")
    kb.add_argument("--assistant", help="search: within this assistant's reach")
    kb.add_argument("--label", default="", help="eval: a note for this run (what you changed)")
    kb.add_argument("--history", action="store_true", help="eval: show earlier scores")

    history = commands.add_parser("history", help="read conversations (offline)")
    history.add_argument("conversation", nargs="?")

    commands.add_parser("token", help="print a new random API token for .env")
    commands.add_parser("serve", help="start the local API (127.0.0.1 only)")
    return parser


def cmd_check(settings, sources) -> int:
    width = max(len(name) for name in Settings.model_fields)
    print(f"{'setting':<{width}} {'value':<28} {'from':<22} applies")
    for name in Settings.model_fields:
        value = getattr(settings, name)
        shown = ("set" if value is not None else "not set") if name in SECRET_SETTINGS else str(value)
        applies = "live" if name in LIVE_SETTINGS else "after restart"
        print(f"{name:<{width}} {shown:<28} {sources[name]:<22} {applies}")
    print()
    print(f"data folder : {settings.data_dir.resolve()}")
    print(f"seed data   : {seed_status_line(settings.seed_dir)}")
    print(f"logs        : {settings.logs_dir.resolve()}")
    print(f"this run    : {observability.get_recorder().run_dir.resolve()}")
    return 0


def cmd_runs(settings, last: int) -> int:
    for run_dir in observability.list_runs(settings.runs_dir, last):
        s = observability.summarize_run(run_dir)
        print(f"{s['run_id']}  events={s['events']:<4} errors={s['errors']:<3} cost=${s['total_cost_usd']}")
    return 0


def cmd_db(settings, action: str, revision: str | None) -> int:
    from assistant.storage import migrate

    if action == "status":
        print(f"database : {settings.db_path.resolve()}")
        print(f"version  : {migrate.current_revision(settings.db_path) or 'not created yet'}")
        print(f"latest   : {migrate.head_revision()}")
        return 0
    if action == "upgrade":
        backup = migrate.upgrade(settings.db_path, settings.backups_dir)
        print(f"up to date ({migrate.head_revision()})" + (f"; backup: {backup.name}" if backup else ""))
        return 0
    if action == "backup":
        if not settings.db_path.exists():
            print("no database yet", file=sys.stderr)
            return 1
        print(migrate.backup_database(settings.db_path, settings.backups_dir, "manual"))
        return 0
    if not revision:
        print("db downgrade needs a revision, e.g. `assistant db downgrade 0001`", file=sys.stderr)
        return 2
    backup = migrate.downgrade(settings.db_path, settings.backups_dir, revision)
    print(f"now at {migrate.current_revision(settings.db_path) or 'base (empty)'}; backup: {backup.name}")
    return 0


def cmd_retention(settings, action: str) -> int:
    from assistant.storage import retention

    rules = {"retention_days": settings.retention_days, "trash_days": settings.trash_days}
    if action == "rules":
        print(retention.describe_rules(**rules))
        return 0
    store = open_data(settings)
    try:
        if action == "preview":
            plan = retention.preview(store, utc_now(), **rules)
            for section, items in plan.items():
                print(f"{section} ({len(items)}):")
                for item in items:
                    print(f"  {item['kind']:<13} {item['id']}  {item['title']}")
        else:
            counts = retention.apply(store, utc_now(), **rules, runs_dir=settings.runs_dir)
            for name, count in counts.items():
                print(f"{name}: {count}")
    finally:
        store.close()
    return 0


def cmd_search(settings, words: list[str]) -> int:
    store = open_data(settings)
    try:
        for hit in store.search(" ".join(words)):
            print(f"{hit['kind']:<8} {hit['id']}  {hit['title'] or ''}  {hit['snippet']}")
    finally:
        store.close()
    return 0


def cmd_seed_import(settings, old_todo: bool) -> int:
    if not check_seed(settings.seed_dir)["exists"]:
        print(f"seed folder not found: {settings.seed_dir} (set seed_dir in config.toml)", file=sys.stderr)
        return 1
    store = open_data(settings)
    try:
        reports = [import_seed(store, settings.seed_dir, settings.timezone)]
        if old_todo:
            reports.append(import_old_todo_csv(store, settings.seed_dir / "tasks" / "old-todo-export.csv",
                                               settings.timezone))
    finally:
        store.close()
    for report in reports:
        print("created      :", report.created or "nothing")
        print("already there:", report.already_there or "nothing")
        for problem in report.problems:
            print("  PROBLEM", problem)
        for warning in report.warnings:
            print("  NOTE   ", warning)
    return 1 if any(r.problems for r in reports) else 0


def cmd_seed(settings, action: str = "check", old_todo: bool = False) -> int:
    if action == "import":
        return cmd_seed_import(settings, old_todo)
    report = check_seed(settings.seed_dir)
    print(f"seed_dir: {report['path']}")
    if not report["exists"]:
        print("NOT FOUND. Set it in config.toml, e.g.  seed_dir = 'C:\\Users\\you\\Downloads\\seed-data'",
              file=sys.stderr)
        return 1
    for item in report["found"]:
        print(f"  ok       {item}")
    for item in report["missing"]:
        print(f"  MISSING  {item}")
    return 0 if not report["missing"] else 1


def _llm_services(settings):
    from assistant.services.container import build_services
    from assistant.settings import get_settings

    store = open_data(settings)
    return store, build_services(settings, store, background_hooks=False, settings_provider=get_settings)


def cmd_llm(settings, args) -> int:
    from datetime import date, datetime, time
    from zoneinfo import ZoneInfo

    from assistant.llm import usage as usage_report
    from assistant.services.errors import ServiceError

    store, services = _llm_services(settings)
    try:
        catalog = services.catalog
        if args.action == "models":
            default = catalog.default_model()
            for model in catalog.models():
                mark = "*" if model["id"] == default else " "
                state = "ok" if model["available"] else model["problem"]
                print(f"{mark} {model['id']:<22} {model['provider']:<10} tier {model['tier']}  "
                      f"in ${model['input_price']:<6} out ${model['output_price']:<6} per M  {state}")
            print("* = default model.  Fallback order:", ", ".join(catalog.fallback_order(default)) or "none")
            return 0
        if args.action == "default":
            if not args.model:
                print(catalog.default_model())
                return 0
            try:
                result = catalog.set_default(args.model, args.confirm)
            except ServiceError as exc:
                print(exc.message, file=sys.stderr)
                return 1
            print(f"default model: {result['previous']} -> {result['default_model']}")
            for warning in result["warnings"]:
                print("  confirmed:", warning["message"])
            return 0
        zone = ZoneInfo(settings.timezone)
        since = datetime.combine(date.fromisoformat(args.since), time(0), zone) if args.since else None
        if args.explain:
            report = usage_report.explain(store, since, usable=lambda m: catalog.problem(m)[0] is None)
            print(f"total ${report['total_cost_usd']} over {report['turns']} turn(s), "
                  f"${report['average_turn_cost_usd']} per turn on average")
            for row in report["costliest"]:
                print(f"\n${row['cost_usd']}  {row['assistant'] or '-'}  {row['started_at']:%Y-%m-%d %H:%M}  "
                      f"({row['model_calls']} model call(s), {row['input_tokens']} in / {row['output_tokens']} out)")
                for reason in row["why"]:
                    print("   -", reason)
            return 0
        report = store.llm.usage(since, None, args.by, zone)
        print(f"total ${report['total_cost_usd']}: {report['requests']} request(s) "
              f"({report['failed_requests']} failed), {report['attempts']} tr(ies) "
              f"({report['failed_attempts']} failed, {report['skipped_attempts']} skipped); "
              f"tokens {report['input_tokens']} in / {report['output_tokens']} out")
        for row in report["groups"]:
            print(f"  {str(row[args.by]):<24} ${row['cost_usd']:<12} {row['requests']} request(s), "
                  f"{row['attempts']} tr(ies): {row['failed_attempts']} failed, {row['skipped_attempts']} skipped")
        return 0
    finally:
        services.close()
        store.close()


def cmd_chat(settings, args) -> int:
    from assistant.services.errors import ServiceError

    store, services = _llm_services(settings)
    try:
        result = services.assistants.chat(args.assistant, " ".join(args.text), args.conversation,
                                          model=args.model, confirm_model=args.confirm,
                                          on_chunk=lambda text: print(text, end="", flush=True))
        print()
        for source in result.get("sources", []):                   # M6: where the answer came from
            mark = "*" if source["cited"] else " "
            extra = ", ".join(x for x in (source.get("version_label"), source.get("modified")) if x)
            stale = "" if source.get("freshness") in (None, "current") else f"  WARNING: {source['freshness']}"
            print(f" {mark}[S{source['n']}] {source['workspace']}/{source['path']}"
                  f"{' - ' + source['location'] if source['location'] else ''}{' (' + extra + ')' if extra else ''}{stale}")
        for conflict in result.get("conflicts", []):
            print(f"  CONFLICT: {conflict['a']['path']} \"{conflict['statement_a']}\" vs "
                  f"{conflict['b']['path']} \"{conflict['statement_b']}\"")
        for warning in result.get("warnings", []):
            print(f"  warning ({warning['kind']}): {warning['message']}", file=sys.stderr)
        print(f"[{result['model']}{' (fallback)' if result['fallback_used'] else ''}, ${result['cost_usd']}, "
              f"conversation {result['conversation_id']}]", file=sys.stderr)
        return 0
    except ServiceError as exc:
        print(f"\n{exc.message}", file=sys.stderr)
        for attempt in exc.details.get("tried", []):
            print(f"  try {attempt['n']}: {attempt['model']} - {attempt['status']} {attempt['error_kind'] or ''}",
                  file=sys.stderr)
        return 1
    finally:
        services.close()
        store.close()


def cmd_knowledge(settings, args) -> int:
    """M6. Indexing goes through the job system (the same job the API queues), run here and now."""
    import json
    import subprocess
    from pathlib import Path

    from assistant.services.errors import ServiceError

    action, words = args.action, args.words
    if action == "download-models":
        root = Path(settings.data_dir) / "models"
        print(f"Downloading {settings.kb_embedding_model} and {settings.kb_reranker_model} into {root}\n"
              "(this is the only step that downloads; the app itself never does)")
        return subprocess.call([sys.executable, "-m", "assistant.knowledge.download", str(root),
                                settings.kb_embedding_model, settings.kb_reranker_model])
    store, services = _llm_services(settings)
    knowledge = services.knowledge
    try:
        if action in ("add", "remove", "index") and len(words) != 1:
            print(f"knowledge {action} needs exactly one source name", file=sys.stderr)
            return 2
        if action == "sources":
            for source in knowledge.sources():
                counts = ", ".join(f"{n} {k}" for k, n in sorted(source["documents"].items())) or "not indexed yet"
                print(f"{source['name']:<16} {source['workspace']}/{source['path'] or '.'}  exclude={source['exclude']}"
                      f"  [{counts}]")
            return 0
        if action == "add":
            if not args.workspace:
                print("knowledge add needs --workspace", file=sys.stderr)
                return 2
            source = knowledge.add_source(words[0], args.workspace, args.path, args.exclude)
            print(f"added {source['name']}: {source['workspace']}/{source['path'] or '.'}; now run "
                  f"`python -m assistant knowledge index {source['name']}`")
            return 0
        if action == "remove":
            print(knowledge.remove_source(words[0]))
            return 0
        if action == "index":
            job, created = knowledge.index(words[0], args.full)
            print(f"job {job['id']} ({'queued' if created else 'already queued'}); running it now...")
            services.jobs.run_now("knowledge.index")
            job = services.jobs.get(job["id"])
            if job["status"] == "running":
                print(f"job {job['id']} is still held by another run of the app (until {job['lease_until']} UTC). "
                      "If that run was stopped or the computer died, run this command again after that time: "
                      "it continues where it stopped.", file=sys.stderr)
                return 1
            if job["status"] == "queued":
                print(f"job {job['id']} failed ({job.get('last_error') or 'see the log'}) and will try again at "
                      f"{job['run_at']} UTC: run this command again then (it continues where it stopped).",
                      file=sys.stderr)
                return 1
            result = job.get("result") or {}
            print(f"{job['status']}: " + ", ".join(f"{k} {result.get(k, 0)}" for k in (
                "files", "indexed", "unchanged", "time_only", "moved", "removed", "copies", "passages", "conflicts")))
            for problem in result.get("problems", []):
                print(f"  {problem['status']:<11} {problem['path']}: {problem.get('reason', '')}")
            if job["status"] != "succeeded":
                print(f"  {job.get('last_error') or job.get('note') or ''}", file=sys.stderr)
                return 1
            return 0
        if action == "status":
            status = knowledge.status()
            print(json.dumps(status, indent=2, default=str))
            return 0
        if action == "documents":
            for doc in knowledge.documents():
                note = f"  - {doc['problem']}" if doc["problem"] else ""
                print(f"{doc['status']:<11} {doc['workspace']}/{doc['path']} ({doc['chunk_count']} passages){note}")
            return 0
        if action == "search":
            result = knowledge.search(" ".join(words), assistant=args.assistant)
            print(f"how: {result['how']}\nreach: {result['workspaces']}; considered {result['considered']} "
                  f"passage(s); best relevance {result['best_relevance']:.2f} (needed {result['min_relevance']})")
            if not result["enough"]:
                print("NOT IN THE DOCUMENTS - closest passages (not an answer):")
            for p in result["passages"]:
                print(f"\n#{p['final_rank']} {p['path']} - {p['location'] or 'start'}  [{p['why']}]")
                if p.get("versions"):
                    v = p["versions"]
                    print(f"   versions: {v['count']}, newest: {v['newest']['path']}" + (" (this one)"
                                                                                          if v["this_is_newest"] else ""))
                if p.get("freshness") not in (None, "current"):
                    print(f"   WARNING: {p['freshness']}")
                print("   " + p["text"][:300].replace("\n", " "))
            for c in result["conflicts"]:
                print(f"\nCONFLICT: {c['a']['path']}: \"{c['statement_a']}\"\n      vs {c['b']['path']}: "
                      f"\"{c['statement_b']}\"")
            return 0
        if action == "conflicts":
            for c in knowledge.conflicts():
                print(f"#{c['id']} {c['a']['path']} ({c['a']['location']}) vs {c['b']['path']} ({c['b']['location']})\n"
                      f"   \"{c['statement_a']}\"\n   \"{c['statement_b']}\"")
            return 0
        if action == "check":
            result = knowledge.check()
            print("index OK" if result["ok"] else json.dumps(result["problems"], indent=2))
            return 0 if result["ok"] else 1
        if action == "repair":
            result = knowledge.repair(args.rebuild)
            print(json.dumps(result, indent=2, default=str))
            services.jobs.run_now("knowledge.index")
            print("after repair:", "index OK" if knowledge.check()["ok"] else knowledge.check()["problems"])
            return 0
        if action == "eval":
            if args.history:
                for run in knowledge.eval_runs():
                    s = run["scores"]
                    print(f"run {run['id']}  {run['started_at']:%Y-%m-%d %H:%M}  {run['question_set']:<18} score "
                          f"{s['score']:>5}  hit {s['hit_at_k']}  mrr {s['mrr']}  none-ok {s['no_answer_correct']}  "
                          f"leaks {s['leaks']}  {run['label']}")
                return 0
            if len(words) != 1:
                print("knowledge eval needs the question-set file", file=sys.stderr)
                return 2
            run = knowledge.evaluate(Path(words[0]), args.label)
            s = run["scores"]
            print(f"{run['question_set']}: score {s['score']} / 100 on {s['questions']} questions  (hit@k "
                  f"{s['hit_at_k']}, recall {s['recall_at_k']}, MRR {s['mrr']}, evidence {s['evidence']}, "
                  f"'not in documents' right {s['no_answer_correct']}, leaks {s['leaks']})")
            for row in run["results"]:
                mark = "ok " if row["score"] >= 75 else "LOW"
                print(f"  {mark} {row['score']:>5}  {row['id']}: {row['question'][:70]}")
            change = run["compared_with_previous"]
            if change:
                print(f"compared with run {change['previous_run']}: {change['verdict']} "
                      f"({change['score_change']:+} points); better: {change['better'] or '-'}; worse: "
                      f"{change['worse'] or '-'}; settings changed: {change['settings_changed'] or 'none'}")
            return 0
        return 2
    except ServiceError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        services.close()
        store.close()


def cmd_history(settings, conversation_id: str | None) -> int:
    """Reads only the local database: works with no network at all."""
    store = open_data(settings)
    try:
        if conversation_id is None:
            for item in sorted(store.conversations.list_items(limit=50), key=lambda c: c["last_activity_at"],
                               reverse=True):
                print(f"{item['id']}  {item['last_activity_at']:%Y-%m-%d %H:%M}  {item['title']}")
            return 0
        for message in store.conversations.messages(conversation_id):
            data = message.get("data") or {}
            print(f"[{message['created_at']:%Y-%m-%d %H:%M}] {message['role']}: {message['content']}")
            for action in data.get("actions") or []:
                print(f"    done: {action['summary']}")
            if data.get("model"):
                print(f"    ({data['assistant']}, {data['model']}, ${data['cost_usd']})")
        return 0
    finally:
        store.close()


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def cmd_token() -> int:
    print(secrets.token_urlsafe(32))
    print("Put it in your .env file as:  ASSISTANT_API_TOKEN=<the line above>", file=sys.stderr)
    return 0


def cmd_serve(settings) -> int:
    """Start the API. Refuses to listen beyond this computer, and refuses to run without a token."""
    if settings.host not in LOOPBACK_HOSTS:
        print(f"host = {settings.host!r} would let other computers reach the assistant. "
              "Only 127.0.0.1 / localhost is allowed.", file=sys.stderr)
        return 1
    if settings.api_token is None or len(settings.api_token.get_secret_value()) < 16:
        print("ASSISTANT_API_TOKEN is missing or shorter than 16 characters.\n"
              "Run `assistant token` and put the result in .env as ASSISTANT_API_TOKEN=...", file=sys.stderr)
        return 1
    import uvicorn

    from assistant.api import create_app
    from assistant.services.container import build_services
    from assistant.settings import get_settings

    store = open_data(settings)
    interrupted = store.llm.mark_interrupted()          # M5: model requests cut off by the last stop
    services = build_services(settings, store, settings_provider=get_settings)
    app = create_app(services, get_settings, settings.api_token.get_secret_value())
    services.schedules.ensure_maintenance()             # nightly clean-up (retention, expired uploads)
    services.jobs.start()                               # workers + scheduler, in their own threads
    missing = [w["name"] for w in services.boundary.describe() if not w["available"]]
    if missing:
        print(f"warning: workspace folder(s) not found: {missing}", file=sys.stderr)
    print(f"Local API on http://{settings.host}:{settings.port}  (docs: http://{settings.host}:{settings.port}/docs)")
    print(f"Run id {observability.current_run_id()} - requests are recorded in {settings.runs_dir.resolve()}")
    counts = store.jobs.counts(services.clock.now())
    print(f"Background work: {settings.job_workers} worker(s); {counts['queued']} job(s) waiting, "
          f"{counts['dead']} failing (GET /api/v2/activity)")
    default = services.catalog.default_model()
    problem = services.catalog.problem(default)[1]
    print(f"Default model: {default}" + (f" - NOT USABLE NOW: {problem}" if problem else "")
          + (f"; {interrupted} model request(s) were cut off by the last stop" if interrupted else ""))
    try:
        uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False,
                    server_header=False)
    finally:
        services.close()
        store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "token":
        return cmd_token()
    try:
        overrides = parse_overrides(args.set)
        settings = start(f"cli.{args.command}", args.config, args.env_file, overrides)
    except SettingsError as exc:
        print(f"Settings error:\n{exc}", file=sys.stderr)
        return 1

    with observability.track(f"cli.{args.command}", overrides=sorted(overrides)):
        if args.command == "check":
            return cmd_check(settings, setting_sources(args.config, args.env_file, overrides))
        if args.command == "runs":
            return cmd_runs(settings, args.last)
        if args.command == "db":
            return cmd_db(settings, args.action, args.revision)
        if args.command == "retention":
            return cmd_retention(settings, args.action)
        if args.command == "seed":
            return cmd_seed(settings, args.action, args.old_todo)
        if args.command == "serve":
            return cmd_serve(settings)
        if args.command == "llm":
            return cmd_llm(settings, args)
        if args.command == "chat":
            return cmd_chat(settings, args)
        if args.command == "history":
            return cmd_history(settings, args.conversation)
        if args.command == "knowledge":
            return cmd_knowledge(settings, args)
        return cmd_search(settings, args.text)
