"""Command-line tool.

    assistant check                      validate settings, show each value and where it came from
    assistant runs [--last N]            list recent runs (newest first) with a short summary
    assistant db status|upgrade|backup   database version, upgrade (with backup), manual backup
    assistant db downgrade REVISION      go back to an earlier schema (backup first)
    assistant retention rules|preview|apply
    assistant search TEXT                full-text search over notes, tasks and messages
    assistant seed check                 is seed_dir pointing at a complete seed folder?
    assistant seed import [--old-todo]   load seed notes, tasks, events, conversations (safe to repeat)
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
        return cmd_search(settings, args.text)
