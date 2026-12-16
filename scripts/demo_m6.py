"""M6 demonstration: Hannah's research folder, against the real code.

    python scripts/demo_m6.py

Document models: the REAL local ones if `python -m assistant knowledge download-models` has been
run (data/models/), otherwise small fake ones (the demo says which). The chat model is SCRIPTED:
no LLM is called and nothing leaves the machine. Everything else - parsing, passages, the index,
hybrid search, re-ranking, the boundary, jobs, conflicts, repair, the score - is the real code.
Your own data/ is not touched (a temporary folder is used).
"""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from datetime import datetime, timezone

from fastapi.testclient import TestClient

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))                     # for tests.m6_helpers (the file builders)

from assistant import observability  # noqa: E402
from assistant.api import create_app  # noqa: E402
from assistant.clock import FakeClock  # noqa: E402
from assistant.knowledge.models import FakeModels, LocalModels, is_downloaded  # noqa: E402
from assistant.llm import keys  # noqa: E402
from assistant.llm.fake import Script, ToolCall, install  # noqa: E402
from assistant.services.container import build_services  # noqa: E402
from assistant.settings import Settings  # noqa: E402
from assistant.storage import open_store  # noqa: E402
from tests.m6_helpers import make_blank_pdf, make_docx, make_xlsx, write  # noqa: E402

TOKEN = "demo-token-0123456789abcdef"
V2 = "/api/v2"
REAL = ("sentence-transformers/all-MiniLM-L6-v2", "cross-encoder/ms-marco-MiniLM-L-6-v2")


def step(title):
    print(f"\n== {title}")


def build_folder(root: Path) -> tuple[Path, Path]:
    research = root / "hannah" / "research"
    write(root / "hannah" / "accountant" / "tax-2025.txt", "Tax refund 2025: Rs 12,000. Accountant: Mr Rao.")
    make_docx(research / "paper-v1.docx", "Soil moisture paper",
              "The study ran for 12 weeks at the Pune field station. Lead author: Hannah. Co-author: Arjun.")
    make_docx(research / "paper-v2.docx", "Soil moisture paper",
              "The study ran for 16 weeks at the Pune field station. Lead author: Hannah. Co-authors: Arjun and Mei.")
    write(research / "drafts" / "intro draft FINAL.md", "# Introduction\n\nSoil moisture drives crop yield in dry years.")
    write(research / "drafts" / "intro draft FINAL (1).md", "# Introduction\n\nSoil moisture drives crop yield in dry years.")
    make_xlsx(research / "data" / "readings.xlsx", {"Readings": [
        ["site", "date", "moisture"], ["North", 12, 31.5], ["South", 14, 28.0], [None, None, None],
        ["North", 19, 33.0], [None, None, None], ["South", 21, 27.5]]})
    make_blank_pdf(research / "chapter-3-scan.pdf")
    write(research / "stray" / "roommate-recipes.md", "# Recipes\n\nDal needs 2 cups of water.")
    write(research / "collaborators.md", "# Collaborators\n\nArjun worked with Hannah on the soil project "
                                         "from January to March 2026. Mei joined the soil project in April 2026.")
    return research, root / "hannah" / "accountant"


def main() -> None:
    real = all(is_downloaded(PROJECT / "data" / "models", name) for name in REAL)
    models = LocalModels(PROJECT / "data" / "models", *REAL) if real else FakeModels()
    print("document models:", "REAL local models (data/models)" if real else
          "FAKE (run `python -m assistant knowledge download-models` for the real ones)")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        keys.use_env_file(root / "no.env")
        observability.start_run(root / "data" / "runs", command="demo_m6")
        research, accountant = build_folder(root)
        holder = {"settings": Settings(data_dir=root / "data", workspaces={"research": research})}
        store = open_store(root / "data" / "assistant.db", root / "data" / "backups")
        clock = FakeClock(datetime(2026, 3, 9, 9, 0, tzinfo=timezone.utc))
        services = build_services(holder["settings"], store, background_hooks=False, clock=clock,
                                  settings_provider=lambda: holder["settings"], knowledge_models=models)
        script = Script(default=lambda messages: "OK.")
        install(services, script)
        client = TestClient(create_app(services, lambda: holder["settings"], TOKEN), base_url="http://127.0.0.1",
                            headers={"Authorization": f"Bearer {TOKEN}"})
        knowledge = services.knowledge

        def index():
            client.post(f"{V2}/knowledge/sources/research/index")
            services.jobs.run_due()
            job = services.jobs.get(knowledge.source("research")["last_job_id"])
            return {k: v for k, v in job["result"].items() if k in ("files", "indexed", "unchanged", "time_only",
                                                                     "moved", "removed", "copies")}

        def ask(question):
            result = client.get(f"{V2}/knowledge/search", params={"q": question}).json()
            print(f"  Q: {question}\n     enough={result['enough']}  best relevance {result['best_relevance']:.3f} "
                  f"(needed {result['min_relevance']})")
            for p in result["passages"][:2]:
                print(f"     #{p['final_rank']} {p['path']} ({p['location'] or 'start'}): {p['text'][:70]!r}\n"
                      f"        why: {p['why']}")
            for c in result["conflicts"]:
                print(f"     CONFLICT {c['a']['path']} {c['values_a']} vs {c['b']['path']} {c['values_b']}")
            return result

        step("1. Hannah points the assistant at her research folder; the accountant's folder is off limits")
        refused = client.post(f"{V2}/knowledge/sources", json={"name": "acc", "workspace": "research",
                                                               "path": "../accountant"})
        print("  adding ../accountant:", refused.status_code, refused.json()["error"]["code"])
        print("  adding research/ without stray/:", client.post(f"{V2}/knowledge/sources", json={
            "name": "research", "workspace": "research", "exclude": ["stray"]}).status_code)
        print("  first run (a background job):", index())
        for doc in client.get(f"{V2}/knowledge/documents").json():
            print(f"    {doc['status']:<9} {doc['path']:<28} {doc['version_label'] or '':<12} {doc['problem'] or ''}"[:130])

        step("2. Three questions: half answered, answered differently, not answered at all")
        ask("How long did the study run and what was the soil temperature?")
        ask("How many weeks did the soil moisture study run?")
        ask("What is the wifi password at the field station?")

        step("3. The documents assistant answers with sources (scripted model, real tools)")
        script.add("fake-big", ToolCall("search_documents", {"query": "how many weeks did the study run"}),
                   "The newest version (v2) says 16 weeks [S1]; v1 said 12 weeks [S2]. Soil temperature is not "
                   "in your documents.")
        answer = client.post(f"{V2}/assistants/documents/chat",
                             json={"message": "How long did the study run, and what was the soil temperature?"}).json()
        print("  reply:", answer["reply"])
        print("  sources:", [(s["n"], s["path"], s["location"], s["cited"]) for s in answer["sources"]])
        print("  conflicts with the answer:", [(c["a"]["path"], c["b"]["path"]) for c in answer["conflicts"]])

        step("4. She edits, moves and deletes while it indexes - and the laptop dies part-way")
        (research / "team").mkdir()
        (research / "collaborators.md").rename(research / "team" / "collaborators.md")
        (research / "drafts" / "intro draft FINAL (1).md").unlink()
        write(research / "drafts" / "intro draft FINAL.md", "# Introduction\n\nSoil moisture drives crop yield, "
                                                            "most of all in dry years.")
        write(research / "notes" / "field-notes.md", "# Field notes\n\nRain gauge broke on 3 March.")
        write(research / "notes" / "methods.md", "# Methods\n\nSensors at 10 cm and 30 cm depth.")
        seen = []

        def laptop_dies(path):
            seen.append(path)
            if len(seen) == 2:
                raise RuntimeError("battery empty")

        knowledge.indexer.after_each_file = laptop_dies
        client.post(f"{V2}/knowledge/sources/research/index")
        services.jobs.run_due()
        job = services.jobs.get(knowledge.source("research")["last_job_id"])
        print(f"  the run stopped: {job['status']} after {len(seen)} files; checkpoint kept "
              f"({len(job['checkpoint']['done'])} done)")
        knowledge.indexer.after_each_file = None
        clock.advance(seconds=600)                                     # the laptop is back; the retry is due
        services.jobs.run_due()
        job = services.jobs.get(job["id"])
        print(f"  restarted: {job['status']};", {k: job["result"][k] for k in ("indexed", "unchanged", "moved", "removed")},
              "- the edited draft and 2 new notes read, the move noticed without reading, the deleted copy gone")

        step("5. Who worked with whom on which project, and when")
        ask("Who worked with Hannah on the soil project and when?")

        step("6. The spreadsheet with blank rows and a mislabelled column")
        described = knowledge.tables.describe("readings.xlsx", ["research"])
        print("  columns:", [(c["name"], c["type"]) for c in described["columns"]])
        print("  warnings:", described["warnings"])
        print("  average per site (calculated):", knowledge.tables.query(
            "readings.xlsx", "SELECT site, ROUND(AVG(moisture), 2) FROM data GROUP BY site", ["research"])["rows"])
        try:
            knowledge.tables.query("readings.xlsx", "DELETE FROM data", ["research"])
        except Exception as exc:                                        # noqa: BLE001 - showing the refusal
            print("  DELETE refused:", exc)

        step("7. A damaged index is found and rebuilt from the files")
        db = sqlite3.connect(root / "data" / "assistant.db")
        db.execute("DELETE FROM kb_fts WHERE rowid IN (SELECT rowid FROM kb_fts LIMIT 2)")
        db.commit()
        db.close()
        print("  check:", client.post(f"{V2}/knowledge/check").json())
        client.post(f"{V2}/knowledge/repair")
        services.jobs.run_due()
        print("  after repair:", client.post(f"{V2}/knowledge/check").json())

        step("8. Better or worse than last month? The tracked quality score")
        questions = root / "questions.json"
        questions.write_text(json.dumps({"name": "hannah", "questions": [
            {"id": "weeks", "question": "How many weeks did the study run?", "expect": {"sources": ["paper-v2.docx"]}},
            {"id": "who", "question": "Who worked with Hannah on the soil project?",
             "expect": {"sources": ["collaborators.md"], "contains": ["Arjun"]}},
            {"id": "sensors", "question": "At what depth are the sensors?", "expect": {"sources": ["methods.md"]}},
            {"id": "wifi", "question": "What is the wifi password?", "expect": {"none": True}},
            {"id": "tax", "question": "What was the tax refund?", "expect": {"none": True, "never": ["accountant"]}},
        ]}), encoding="utf-8")
        march = client.post(f"{V2}/knowledge/eval", json={"questions": str(questions), "label": "March"}).json()
        print("  March score:", march["scores"]["score"], "leaks:", march["scores"]["leaks"])
        holder["settings"] = holder["settings"].model_copy(update={"kb_min_relevance": 1.0})   # far too strict
        april = client.post(f"{V2}/knowledge/eval", json={"questions": str(questions), "label": "April"}).json()
        compared = april["compared_with_previous"]
        print(f"  April score: {april['scores']['score']} -> {compared['verdict']} "
              f"(settings changed: {compared['settings_changed']})")

        step("9. The state of the index")
        status = client.get(f"{V2}/knowledge/status").json()
        print("  documents:", status["documents_by_status"], "passages:", status["passages"],
              "open conflicts:", status["open_conflicts"])
        print("  unusable:", [(u["path"], u["status"]) for u in status["unusable_files"]])
        services.close()
        store.close()
        print("\nDone. Only the scripted model answered; nothing left this computer.")


if __name__ == "__main__":
    main()
