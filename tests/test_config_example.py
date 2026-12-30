"""config.example.toml is what users copy: it must load as it is, with every plain setting at the top
level (a setting written below a [section] heading would silently belong to that section)."""

import tomllib
from pathlib import Path

from assistant.settings import Settings

EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.toml"


def test_the_example_config_loads_and_has_no_stray_workspaces():
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert data.get("workspaces", {}) == {}
    Settings(**data)                                   # every value is accepted
    assert {"user_name", "wf_max_revisions", "memory_learning"} <= set(data)
