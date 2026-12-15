"""M2 demonstration: Marcus's year with the assistant, replayed in a throw-away folder.

Run:  python scripts/demo_m2.py
It never touches your real data/ folder.
"""

import sqlite3
import tempfile
from datetime import timedelta
from pathlib import Path

from assistant import observability
from assistant.domain import utc_now
from assistant.storage import ConflictError, migrate, open_store, retention


def say(title: str) -> None:
    print(f"\n=== {title} ===")


def main() -> None:
    folder = Path(tempfile.mkdtemp(prefix="assistant-demo-m2-"))
    observability.start_run(folder / "runs", command="demo_m2")
    db_path, backups = folder / "assistant.db", folder / "backups"

    say("1. An old release (schema 0001) with yesterday's data")
    migrate.upgrade(db_path, backups, "0001")
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO tasks VALUES ('old1', 1, '2026-01-02 00:00:00', '2026-01-10 09:30:00', NULL,"
                     " NULL, 'Send Alpha charter', '', 'done', 'normal', NULL)")
    print("schema:", migrate.current_revision(db_path), "| tasks: 1 (done)")

    say("2. Marcus upgrades without reading release notes")
    store = open_store(db_path, backups)                     # migrates to the latest version, backs up first
    old = store.tasks.get("old1")
    print("schema:", migrate.current_revision(db_path), "| backup made:", [p.name for p in backups.iterdir()])
    print("old task still there:", old["title"], "| completed_at filled in:", old["completed_at"])

    say("3. Notes, a project, a conversation")
    alpha = store.projects.create({"name": "Alpha"})
    task = store.tasks.create({"title": "Migrate connectors", "project_id": alpha["id"]})
    note = store.notes.create({"title": "Vendor idea", "body": "Kestrel offers a 99.9% uptime SLA",
                               "project_id": alpha["id"]})
    chat = store.conversations.create({"title": "Planning"})
    store.conversations.add_message(chat["id"], "user", "Never schedule anything on Fridays")
    print("created project, task, note, conversation")

    say("4. He rewrites the note, then wants the old wording back")
    store.notes.update(note["id"], {"body": "Kestrel is fine I guess"})
    for h in store.notes.history(note["id"]):
        print(f"  v{h['version']} {h['action']:<7} {h['snapshot']['body']}")
    restored = store.notes.restore_version(note["id"], 1)
    print("restored ->", restored["body"], f"(now version {restored['version']})")

    say("5. He searches for something he wrote months ago")
    for hit in store.search("uptime") + store.search("friday"):
        print(f"  {hit['kind']:<8} {hit['snippet']}")

    say("6. A background job and Marcus edit the same note at once")
    seen = store.notes.get(note["id"])["version"]
    store.notes.update(note["id"], {"tags": ["vendor"]}, expected_version=seen, actor="job:tagger")
    merged = store.notes.update(note["id"], {"title": "Vendor idea (Kestrel)"}, expected_version=seen)
    print("different fields -> merged:", merged["title"], merged["tags"])
    try:
        store.notes.update(note["id"], {"title": "Something else"}, expected_version=seen)
    except ConflictError as exc:
        print("same field -> conflict:", exc)

    say("7. He deletes the old project")
    store.projects.delete(alpha["id"])
    print("task in trash:", [t["title"] for t in store.tasks.list_items(deleted=True)])
    print("note kept    :", store.notes.get(note["id"])["title"])
    store.projects.undelete(alpha["id"])
    print("undo -> task back:", store.tasks.get(task["id"])["title"])

    say("8. What retention would do a year and a half from now")
    store.tasks.update(task["id"], {"status": "done"})
    print(retention.describe_rules(365, 30))
    plan = retention.preview(store, utc_now() + timedelta(days=540), retention_days=365, trash_days=30)
    for section, items in plan.items():
        print(f"  {section}: {[i['title'] for i in items]}")

    store.close()
    summary = observability.summarize_run(observability.get_recorder().run_dir)
    print(f"\nRun record: {observability.get_recorder().run_dir}  ({summary['events']} events)")


if __name__ == "__main__":
    main()
