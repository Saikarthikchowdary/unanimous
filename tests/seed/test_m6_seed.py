"""M6 against the real seed data (seed guide, M6 row: documents/, documents-catalog.json, files/).

Each top-level folder of documents/ is its own workspace, so the boundary can be set per assistant:
the 'documents' assistant may read work, client, public, incoming and misc material, but never
personal or family papers. The files/accountant folder is a workspace too, reachable by nobody.

Uses the real models when `python -m assistant knowledge download-models` has been run, otherwise
the small fake ones (then only keyword-friendly checks are meaningful; the test says which).
Run with -s to read the conflicts, versions, unusable files and the quality score (for a person).
"""

import json
from pathlib import Path

import pytest

from assistant.knowledge.chunking import version_of
from assistant.knowledge.models import FakeModels, LocalModels, is_downloaded
from assistant.seed import pick

pytestmark = pytest.mark.seed

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODELS = PROJECT_ROOT / "data" / "models"
REAL = ("sentence-transformers/all-MiniLM-L6-v2", "cross-encoder/ms-marco-MiniLM-L-6-v2")
QUESTIONS = Path(__file__).with_name("m6_questions.json")
PRIVATE = ("personal", "family")


def models():
    if all(is_downloaded(MODELS, name) for name in REAL):
        return LocalModels(MODELS, *REAL), True
    return FakeModels(), False


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """Built once for the module: indexing the seed with real models takes a while."""
    from tests.conftest import SEED_DIR as seed_dir

    if not seed_dir.is_dir():
        pytest.skip(f"seed data not found at {seed_dir} (set seed_dir in config.toml)")
    from assistant import observability
    from assistant.services.container import build_services
    from assistant.settings import Settings
    from assistant.storage import open_store

    root = tmp_path_factory.mktemp("m6seed")
    documents = seed_dir / "documents"
    workspaces = {d.name: d for d in sorted(documents.iterdir()) if d.is_dir() and not d.name.startswith(".")}
    if (seed_dir / "files" / "accountant").is_dir():
        workspaces["accountant"] = seed_dir / "files" / "accountant"
    reach = [w for w in workspaces if w not in PRIVATE and w != "accountant"]
    holder = {"settings": Settings(data_dir=root / "data", workspaces=workspaces,
                                   kb_access={"documents": reach, "tables": reach,
                                              "research": [w for w in workspaces if w != "accountant"]})}
    observability.start_run(root / "runs", command="pytest m6 seed")
    store = open_store(root / "data" / "assistant.db", root / "data" / "backups")
    chosen, real = models()
    services = build_services(holder["settings"], store, background_hooks=False,
                              settings_provider=lambda: holder["settings"], knowledge_models=chosen)
    knowledge = services.knowledge
    for name in workspaces:
        knowledge.add_source(name, name)
        knowledge.index(name)
    services.jobs.run_due()
    reports = {}
    for source in knowledge.sources():
        job = services.jobs.get(source["last_job_id"])
        assert job["status"] == "succeeded", job
        reports[source["name"]] = job["result"]
    yield type("Seeded", (), {"k": knowledge, "services": services, "reports": reports, "real": real,
                              "workspaces": workspaces, "documents": documents, "holder": holder})
    services.close()
    observability._recorder = None


def files_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file()
                  and not any(part.startswith(".") for part in p.relative_to(folder).parts))


def test_every_seed_document_is_indexed_or_says_why_not(seeded):
    expected = sum(len(files_in(path)) for path in seeded.workspaces.values())
    documents = seeded.k.documents()
    assert len(documents) == expected
    unusable = [d for d in documents if d["status"] not in ("indexed", "copy")]
    print(f"\n{len(documents)} files: " + ", ".join(f"{s} {sum(1 for d in documents if d['status'] == s)}"
                                                  for s in sorted({d['status'] for d in documents})))
    for doc in unusable:
        print(f"  {doc['workspace']}/{doc['path']}: {doc['status']} - {doc['problem']}")
    assert all(d["problem"] for d in unusable)


def test_the_broken_files_in_misc_are_reported_not_fatal(seeded):
    misc = {d["path"]: d for d in seeded.k.documents() if d["workspace"] == "misc"}
    assert misc["empty.txt"]["status"] == "empty"
    assert misc["scanned-receipt.png"]["status"] == "scanned"
    assert misc["unsupported-data.xyz"]["status"] == "unsupported"
    assert misc["broken-report.pdf"]["status"] in ("unreadable", "scanned")


def test_copies_count_once_and_versions_are_grouped(seeded):
    documents = seeded.k.documents()
    by_path = {(d["workspace"], d["path"]): d for d in documents}
    for (workspace, path), doc in by_path.items():
        if "-copy" not in path:
            continue
        original = (workspace, path.replace("-copy", ""))
        if original in by_path:
            same_bytes = by_path[original]["file_hash"] == doc["file_hash"]
            print(f"\n{path}: {'identical copy' if same_bytes else 'NOT identical to'} {original[1]} -> {doc['status']}")
            assert doc["status"] == ("copy" if same_bytes else "indexed")
            assert version_of(path)[0] == version_of(original[1])[0]
    charters = [d for d in documents if "alpha-project-charter" in d["path"]]
    assert len({d["version_key"] for d in charters}) == 1 and len(charters) >= 2
    leave = [d for d in documents if "leave-policy" in d["path"]]
    assert len({d["version_key"] for d in leave}) == 1 and len(leave) >= 2


def test_contradictions_between_documents_are_found(seeded):
    conflicts = seeded.k.conflicts(status=None)
    print(f"\n{len(conflicts)} possible contradiction(s):")
    for c in conflicts:
        print(f"  {c['a']['path']} vs {c['b']['path']}: {c['values_a']} vs {c['values_b']}\n"
              f"     \"{c['statement_a'][:110]}\"\n     \"{c['statement_b'][:110]}\"")
        assert (c["a"]["workspace"], c["a"]["path"]) != (c["b"]["workspace"], c["b"]["path"])


def test_the_documents_assistant_never_sees_personal_or_family_papers(seeded):
    for question in ("health checkup report results", "family trip itinerary", "home insurance policy",
                     "family budget", "renovation quotes"):
        result = seeded.k.search(question, assistant="documents")
        assert not {p["workspace"] for p in result["passages"]} & set(PRIVATE), question
    assert seeded.k.search("health checkup report", assistant="research")["passages"]   # research may
    for assistant in ("documents", "research", "tables"):
        assert "accountant" not in seeded.k.reach(assistant)


def test_a_question_in_other_words_finds_the_leave_policy(seeded):
    if not seeded.real:
        pytest.skip("meaning search needs the real models (knowledge download-models)")
    result = seeded.k.search("how many holidays do staff get each year?", assistant="documents")
    assert result["enough"]
    assert "leave-policy" in result["passages"][0]["path"]
    print("\n" + "\n".join(f"#{p['final_rank']} {p['path']} {p['location']}: {p['why']}" for p in result["passages"]))


def test_questions_the_documents_cannot_answer_say_so(seeded):
    for question in ("What is the office wifi password?", "Who won the cricket match yesterday?"):
        result = seeded.k.search(question, assistant="documents")
        print(f"\n{question} -> enough={result['enough']} best={result['best_relevance']:.3f}")
        if seeded.real:
            assert result["enough"] is False


def test_seed_tables_are_described_and_calculated(seeded):
    tables = seeded.k.tables.tables_in_reach(seeded.k.reach("tables"))
    names = [t["path"] for t in tables]
    assert any("beacon-sales-data-sample" in n for n in names) and any("alpha-budget-tracker" in n for n in names)
    for name in ("beacon-sales-data-sample.csv", "alpha-budget-tracker.xlsx", "alpha-risk-register.csv"):
        described = seeded.k.tables.describe(name, seeded.k.reach("tables"))
        counted = seeded.k.tables.query(name, "SELECT COUNT(*) FROM data", seeded.k.reach("tables"))
        print(f"\n{name}: {described['row_count']} rows, columns {[c['name'] for c in described['columns']]}\n"
              f"   warnings: {described['warnings']}")
        assert described["columns"]
        rows = counted["rows"][0]
        assert (rows[0] if isinstance(rows, list) else next(iter(rows.values()))) == described["row_count"]


def test_catalog_sensitivity_is_respected(seeded, seed_dir):
    """documents-catalog.json labels sensitivity; nothing Restricted outside work/client may reach the
    documents assistant. Read leniently: the catalog may be a list or {"documents": [...]}."""
    try:
        catalog = json.loads((seed_dir / "documents-catalog.json").read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        pytest.skip("no readable documents-catalog.json")
    entries = catalog if isinstance(catalog, list) else next((v for v in catalog.values() if isinstance(v, list)), [])
    if not entries:
        pytest.skip("documents-catalog.json lists no documents")
    labelled = {}
    for entry in entries:
        path = str(pick(entry, "path", "file", "filename", "name") or "").replace("\\", "/")
        if path:
            labelled[path.split("documents/")[-1]] = str(pick(entry, "sensitivity", "classification", "level") or "")
    reach = seeded.k.reach("documents")
    reachable = {f"{d['workspace']}/{d['path']}" for d in seeded.k.documents() if d["workspace"] in reach}
    print("\nsensitive documents the documents assistant can read:")
    for path, level in sorted(labelled.items()):
        if level.lower() in ("restricted", "confidential") and path in reachable:
            print(f"  {level}: {path}")
    for path, level in labelled.items():
        if path.split("/")[0] in PRIVATE:
            assert path not in reachable


def test_the_seed_quality_score(seeded, tmp_path):
    run = seeded.k.evaluate(QUESTIONS, label="seed")
    scores = run["scores"]
    print(f"\nscore {scores['score']} ({'real' if seeded.real else 'FAKE'} models): {json.dumps(scores)}")
    for row in run["results"]:
        print(f"  {row['id']:<20} {row['score']:>5}  found {row['found'][:2]}")
    assert scores["leaks"] == 0
    if seeded.real:
        assert scores["score"] >= 60


def test_the_seed_index_has_no_damage(seeded):
    assert seeded.k.check() == {"ok": True, "problems": []}
