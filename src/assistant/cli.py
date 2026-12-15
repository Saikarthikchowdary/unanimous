"""Command-line tool.

    assistant check                      validate settings, show each value and where it came from
    assistant runs [--last N]            list recent runs (newest first) with a short summary
    assistant --set log_level=DEBUG ...  override any non-secret setting for this run only
"""

import argparse
import sys

from assistant import observability
from assistant.bootstrap import start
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
    return parser


def cmd_check(settings, sources) -> int:
    print(f"{'setting':<18} {'value':<28} {'from':<22} applies")
    for name in Settings.model_fields:
        value = getattr(settings, name)
        shown = ("set" if value is not None else "not set") if name in SECRET_SETTINGS else str(value)
        applies = "live" if name in LIVE_SETTINGS else "after restart"
        print(f"{name:<18} {shown:<28} {sources[name]:<22} {applies}")
    print()
    print(f"data folder : {settings.data_dir.resolve()}")
    print(f"logs        : {settings.logs_dir.resolve()}")
    print(f"this run    : {observability.get_recorder().run_dir.resolve()}")
    return 0


def cmd_runs(settings, last: int) -> int:
    for run_dir in observability.list_runs(settings.runs_dir, last):
        s = observability.summarize_run(run_dir)
        print(f"{s['run_id']}  events={s['events']:<4} errors={s['errors']:<3} cost=${s['total_cost_usd']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        overrides = parse_overrides(args.set)
        settings = start(f"cli.{args.command}", args.config, args.env_file, overrides)
    except SettingsError as exc:
        print(f"Settings error:\n{exc}", file=sys.stderr)
        return 1

    with observability.track(f"cli.{args.command}", overrides=sorted(overrides)):
        if args.command == "check":
            return cmd_check(settings, setting_sources(args.config, args.env_file, overrides))
        return cmd_runs(settings, args.last)
