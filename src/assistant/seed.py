"""Seed data: the fictional world of Meera Iyer used for demos and scenarios.

The seed folder is NOT part of the repository. Each machine points the `seed_dir` setting
at its own copy (in config.toml), so the same code works on every machine.

This module only checks that the folder is there and has the expected shape
(from "Seed Data Guide and Folder Structure"). Importing the records comes later,
once the file formats have been confirmed.
"""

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
