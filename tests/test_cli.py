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
    assert "anthropic_api_key  not set" in out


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
    assert "version  : 0003" in capsys.readouterr().out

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
