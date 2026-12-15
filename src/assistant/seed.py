"""Seed data: the fictional world of Meera Iyer, used for demos, scenarios and seed tests.

The seed folder is NOT part of the repository. Each machine points the `seed_dir` setting
at its own copy (in config.toml), so the same code works on every machine.

M1 only needs to:
1. check_seed()  - say whether the folder is there, with the layout from the seed guide;
2. read seed files tolerantly - the guide does not document field names, so the readers accept
   the usual spellings (title/name/subject, body/content/text ...).
Loading records into a database comes with M2.
"""

import json
from pathlib import Path

# Key files and folders from the seed guide's folder structure. A trailing "/" means a folder.
SEED_LAYOUT = [
    "README.md",
    "documents-catalog.json",
    "feedback-samples.json",
    "brand/",
    "calendar/events.json",
    "calendar/partner-calendar-export.ics",
    "conversations/",
    "documents/",
    "files/workspace/",
    "inbox/",
    "mail/threads/",
    "meeting-transcripts/",
    "notes/notes.json",
    "phrases/time-phrases.json",
    "profile/profile.json",
    "profile/settings-profiles.json",
    "samples/text-snippets-mixed.txt",
    "tasks/tasks.json",
    "tasks/old-todo-export.csv",
]



# ======================= 1. checking the folder =======================

def check_seed(seed_dir: Path) -> dict:
    """Report whether the seed folder exists and which expected items are present."""
    seed_dir = Path(seed_dir)
    if not seed_dir.is_dir():
        return {"path": seed_dir.resolve(), "exists": False, "found": [], "missing": list(SEED_LAYOUT)}
    found, missing = [], []
    for item in SEED_LAYOUT:
        target = seed_dir / item.rstrip("/")
        ok = target.is_dir() if item.endswith("/") else target.is_file()
        (found if ok else missing).append(item)
    return {"path": seed_dir.resolve(), "exists": True, "found": found, "missing": missing}


def seed_status_line(seed_dir: Path) -> str:
    report = check_seed(seed_dir)
    if not report["exists"]:
        return f"{report['path']}  (NOT FOUND - set seed_dir in config.toml)"
    if report["missing"]:
        return f"{report['path']}  (found, but {len(report['missing'])} expected item(s) missing)"
    return f"{report['path']}  (ok, {len(report['found'])} expected items found)"



# ======================= 2. reading files tolerantly =======================

def read_json(path: Path):
    # utf-8-sig also accepts files saved with a BOM (common on Windows).
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def records_in(data, preferred_keys=()) -> list[dict]:
    """Find the list of records in a JSON document: a top-level list, or a list under a key."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in preferred_keys:
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
        for value in data.values():
            if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
                return value
        return [data]
    return []


def pick(record: dict, *names, default=None):
    """First non-empty value among several possible field names (case-insensitive)."""
    lowered = {str(k).lower(): v for k, v in record.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, "", [], {}):
            return value
    return default


def note_values(record: dict) -> dict | None:
    body = pick(record, "body", "content", "text", "note", "markdown", "description", default="")
    title = pick(record, "title", "name", "subject", "heading")
    if not title and body:
        title = str(body).strip().splitlines()[0][:80]
    if not title:
        return None
    tags = pick(record, "tags", "labels", "categories", default=[])
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    return {"title": str(title), "body": str(body), "tags": [str(t) for t in tags]}
