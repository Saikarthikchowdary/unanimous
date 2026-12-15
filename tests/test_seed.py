from assistant.cli import main
from assistant.seed import SEED_LAYOUT, check_seed


def make_seed_folder(root):
    for item in SEED_LAYOUT:
        target = root / item.rstrip("/")
        if item.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}", encoding="utf-8")
    return root


def test_complete_seed_folder_is_ok(tmp_path):
    report = check_seed(make_seed_folder(tmp_path / "seed-data"))
    assert report["exists"] and report["missing"] == []


def test_missing_items_are_named(tmp_path):
    seed = make_seed_folder(tmp_path / "seed-data")
    (seed / "notes" / "notes.json").unlink()
    assert check_seed(seed)["missing"] == ["notes/notes.json"]


def test_wrong_path_is_reported(tmp_path):
    report = check_seed(tmp_path / "nowhere")
    assert report["exists"] is False


def test_seed_check_command(tmp_path, capsys):
    seed = make_seed_folder(tmp_path / "my seed (copy)")      # spaces and brackets in the path
    base = ["--config", str(tmp_path / "none.toml"), "--env-file", str(tmp_path / "none.env"),
            "--set", f"data_dir={tmp_path / 'data'}"]

    assert main([*base, "--set", f"seed_dir={seed}", "seed", "check"]) == 0
    assert "MISSING" not in capsys.readouterr().out

    assert main([*base, "--set", f"seed_dir={tmp_path / 'nowhere'}", "seed", "check"]) == 1
    assert "NOT FOUND" in capsys.readouterr().err


def test_check_command_shows_seed_status(tmp_path, capsys):
    base = ["--config", str(tmp_path / "none.toml"), "--env-file", str(tmp_path / "none.env"),
            "--set", f"data_dir={tmp_path / 'data'}", "--set", f"seed_dir={tmp_path / 'nowhere'}"]
    main([*base, "check"])
    assert "seed data   :" in capsys.readouterr().out


def test_seed_import_command_loads_and_reports(tmp_path, capsys):
    from tests.test_seed_import import make_seed

    seed = make_seed(tmp_path / "seed")
    base = ["--config", str(tmp_path / "none.toml"), "--env-file", str(tmp_path / "none.env"),
            "--set", f"data_dir={tmp_path / 'data'}", "--set", f"seed_dir={seed}"]
    assert main([*base, "seed", "import"]) == 0
    assert "'note': 2" in capsys.readouterr().out
    assert main([*base, "seed", "import"]) == 0
    assert "created      : nothing" in capsys.readouterr().out
