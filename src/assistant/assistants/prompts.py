"""The wording each assistant works from, and its version.

Prompts are plain files (assistants/prompts/<name>.md) so a teammate can rewrite one without touching
code. A file of the same name in <data_dir>/prompts/ replaces the built-in one (to try a new wording
without changing the installed app). The version is the first 12 characters of the text's SHA-256:
any change to the wording gives a new version. Every request records the version it used, and
feedback is counted per version (GET /api/v2/assistants/prompts) - so "is the new wording better
or worse?" has an answer in numbers.
"""

import hashlib
from pathlib import Path

BUILT_IN = Path(__file__).parent / "prompts"


def prompt_version(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def load_prompt(name: str, override_dir: Path | None = None) -> tuple[str, str, str]:
    """(text, version, where it came from)."""
    if override_dir is not None:
        custom = Path(override_dir) / f"{name}.md"
        if custom.is_file():
            text = custom.read_text(encoding="utf-8").strip()
            return text, prompt_version(text), str(custom)
    text = (BUILT_IN / f"{name}.md").read_text(encoding="utf-8").strip()
    return text, prompt_version(text), "built-in"
