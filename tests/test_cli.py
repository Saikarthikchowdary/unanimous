import re

from assistant.cli import main


def run_cli(tmp_path, *args, config_text=""):
    config = tmp_path / "config.toml"
    config.write_text(config_text, encoding="utf-8")
    base = ["--config", str(config), "--env-file", str(tmp_path / "none.env"),
            "--set", f"data_dir={tmp_path / 'data'}"]
    return main([*base, *args])


def test_check_shows_values_sources_and_hides_secrets(tmp_path, capsys):
    code = run_cli(tmp_path, "check", config_text='log_level = "WARNING"\n')
    out = capsys.readouterr().out

    assert code == 0
    assert "log_level" in out and "WARNING" in out and "config file" in out
    assert "data_dir" in out and "override" in out
    assert re.search(r"anthropic_api_key\s+not set", out)
    assert re.search(r"job_retry_base_seconds\s+30\s", out)          # long names still line up


def test_typo_gives_clear_error_and_exit_code_1(tmp_path, capsys):
    code = run_cli(tmp_path, "check", config_text='timezone = "Asia/Kolkatta"\n')

    assert code == 1
    assert "timezone = 'Asia/Kolkatta' (from config file)" in capsys.readouterr().err


def test_secrets_cannot_be_passed_on_the_command_line(tmp_path, capsys):
    code = run_cli(tmp_path, "--set", "anthropic_api_key=sk-ant-x", "check")

    assert code == 1
    assert "put it in .env" in capsys.readouterr().err


def test_runs_lists_the_current_run(tmp_path, capsys):
    run_cli(tmp_path, "check")
    capsys.readouterr()

    run_cli(tmp_path, "runs")
    lines = capsys.readouterr().out.strip().splitlines()

    assert len(lines) == 2           # the earlier "check" run and this "runs" run
    assert "events=" in lines[0]


def test_secret_name_with_spaces_is_still_refused(tmp_path, capsys):
    code = run_cli(tmp_path, "--set", " anthropic_api_key =sk-ant-x", "check")

    assert code == 1
    assert "put it in .env" in capsys.readouterr().err


def test_db_commands_create_upgrade_and_report(tmp_path, capsys):
    assert run_cli(tmp_path, "db", "status") == 0
    assert "not created yet" in capsys.readouterr().out

    assert run_cli(tmp_path, "db", "upgrade") == 0
    run_cli(tmp_path, "db", "status")
    assert "version  : 0007" in capsys.readouterr().out

    assert run_cli(tmp_path, "db", "downgrade", "0001") == 0
    assert "now at 0001" in capsys.readouterr().out


def test_search_and_retention_commands(tmp_path, capsys):
    from assistant.storage import open_store

    store = open_store(tmp_path / "data" / "assistant.db", tmp_path / "data" / "backups")
    store.notes.create({"title": "Kestrel reference call", "body": "ask about uptime"})
    store.close()

    assert run_cli(tmp_path, "search", "uptime") == 0
    assert "Kestrel reference call" in capsys.readouterr().out

    assert run_cli(tmp_path, "retention", "rules") == 0
    assert "stay until YOU delete them" in capsys.readouterr().out

    assert run_cli(tmp_path, "retention", "preview") == 0
    assert "to_trash (0)" in capsys.readouterr().out


def test_search_text_is_not_written_to_run_records(tmp_path, isolated_run):
    run_cli(tmp_path, "search", "my", "private", "query")
    from assistant import observability
    run_dir = observability.get_recorder().run_dir
    assert "private" not in (run_dir / "events.jsonl").read_text(encoding="utf-8")


def test_token_prints_a_long_random_value(capsys):
    assert main(["token"]) == 0
    first = capsys.readouterr().out.strip()
    main(["token"])
    assert len(first) >= 40 and first != capsys.readouterr().out.strip()


def test_serve_refuses_to_listen_beyond_this_computer(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("ASSISTANT_API_TOKEN", "a-long-enough-token-123456")
    assert run_cli(tmp_path, "--set", "host=0.0.0.0", "serve") == 1
    assert "Only 127.0.0.1" in capsys.readouterr().err


def test_serve_refuses_to_run_without_a_token(tmp_path, capsys):
    assert run_cli(tmp_path, "serve") == 1
    assert "assistant token" in capsys.readouterr().err


def test_workspaces_and_hooks_come_from_config_toml(tmp_path, capsys):
    config = ("[workspaces]\nwork = 'C:\\\\files\\\\workspace'\n\n[[hooks]]\nname = \"done\"\n"
              "events = [\"task.completed\"]\ncommand = [\"python\", \"x.py\"]\n")
    assert run_cli(tmp_path, "check", config_text=config) == 0
    out = capsys.readouterr().out
    assert "workspaces" in out and "hooks" in out and "rate_limit_per_minute" in out


def test_unknown_hook_event_is_a_clear_settings_error(tmp_path, capsys):
    config = '[[hooks]]\nname = "x"\nevents = ["task.finished"]\ncommand = ["python"]\n'
    assert run_cli(tmp_path, "check", config_text=config) == 1
    assert "unknown hook event 'task.finished'" in capsys.readouterr().err
