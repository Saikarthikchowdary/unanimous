"""M6: the document knowledge base, through the real service and job queue, with small fake models
(the real ones are a separate download; see test_knowledge_models.py).

Indexing (incremental, moves, copies, resume after a crash), the workspace boundary, hybrid search
with its explanation, NOT IN DOCUMENTS, versions and conflicts, damage and repair, tables, and the
tracked quality score."""

import json
import os
import sqlite3

import pytest

from assistant.clock import FakeClock
from assistant.knowledge.models import FakeModels
from assistant.services.errors import InvalidInput, KnowledgeUnavailable, NotFound
from tests.m4_helpers import ist
from tests.m6_helpers import build_library, write

START = ist(2026, 3, 9, 9, 0)


class CountingModels(FakeModels):
    """FakeModels that counts how many passages were embedded (to see what work was done again)."""

    def __init__(self):
        super().__init__()
        self.embedded = 0
        inner = self.embedder.embed

        def embed(texts):
            self.embedded += len(texts)
            return inner(texts)

        self.embedder.embed = embed


@pytest.fixture
def kb(make_api, tmp_path):
    """A 'docs' workspace holding a small library, a 'private' workspace, and the 'docs' source
    (minus the accountant folder) indexed once."""
    docs = build_library(tmp_path / "files" / "docs")
    private = write(tmp_path / "files" / "private" / "diary.md", "# Diary\n\nMy leave days this year: 3.").parent
    clock = FakeClock(START)
    models = CountingModels()
    api = make_api(clock=clock, knowledge_models=models, job_retry_base_seconds=30,
                   workspaces={"docs": docs, "private": private})
    api.clock, api.models, api.docs, api.private = clock, models, docs, private
    api.k = api.services.knowledge
    api.k.add_source("docs", "docs", exclude=["accountant"])
    api.first = index(api, "docs")
    return api


def index(api, source: str, **options) -> dict:
    job, _ = api.k.index(source, **options)
    api.services.jobs.run_due()
    job = api.services.jobs.get(job["id"])
    assert job["status"] == "succeeded", job
    return job["result"]


def statuses(api) -> dict:
    return {d["path"]: d["status"] for d in api.k.documents()}


def bump(path, seconds=5):
    """Change a file's modification time, as an edit would."""
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + seconds * 1_000_000_000))


# ---------------- 1. indexing: every file accounted for ----------------

def test_every_file_is_indexed_or_reported_with_a_reason(kb):
    report = kb.first
    assert report["files"] == 14                                    # the accountant folder is not even listed
    assert report["indexed"] == 8 and report["copies"] == 1
    found = statuses(kb)
    assert found["hr/leave-policy-2026-copy.md"] == "copy"
    assert {p: s for p, s in found.items() if p.startswith("misc/")} == {
        "misc/empty.txt": "empty", "misc/receipt.png": "scanned", "misc/notes.xyz": "unsupported",
        "misc/broken.pdf": "unreadable", "misc/scanned-contract.pdf": "scanned"}
    assert not any(p.startswith("accountant") for p in found)
    problems = {p["path"]: p for p in kb.k.status()["unusable_files"]}
    assert "OCR" in problems["misc/scanned-contract.pdf"]["reason"]


def test_a_second_run_reads_nothing_again(kb):
    embedded = kb.models.embedded
    report = index(kb, "docs")
    assert report["unchanged"] == 14 and report["indexed"] == 0
    assert kb.models.embedded == embedded
    assert kb.k.pending_changes("docs")["up_to_date"] is True


def test_only_the_changed_file_is_read_again_and_a_touched_file_is_not(kb):
    policy = kb.docs / "hr" / "leave-policy-2025.md"
    write(policy, policy.read_text(encoding="utf-8").replace("20 days", "21 days"))
    bump(policy)
    bump(kb.docs / "finance" / "sales.csv")                         # saved again, same bytes
    assert kb.k.pending_changes("docs")["changed"] == ["finance/sales.csv", "hr/leave-policy-2025.md"]
    report = index(kb, "docs")
    assert report["indexed"] == 1 and report["time_only"] == 1
    assert "21 days" in kb.k.search("paid annual leave 2025")["passages"][0]["text"] or \
        any("21 days" in p["text"] for p in kb.k.search("paid annual leave 2025")["passages"])


def test_a_moved_file_keeps_its_passages_and_a_deleted_one_disappears(kb):
    embedded = kb.models.embedded
    (kb.docs / "help" / "faq.html").rename(kb.docs / "projects" / "faq.html")
    (kb.docs / "projects" / "architecture.pptx").unlink()
    report = index(kb, "docs")
    assert (report["moved"], report["removed"], report["indexed"]) == (1, 1, 0)
    assert kb.models.embedded == embedded                          # a move is not a re-read
    assert "projects/faq.html" in statuses(kb) and "projects/architecture.pptx" not in statuses(kb)
    assert not kb.k.search("connectors warehouse architecture")["enough"]


def test_when_the_original_is_deleted_its_copy_takes_over(kb):
    (kb.docs / "hr" / "leave-policy-2026.md").unlink()
    index(kb, "docs")
    assert statuses(kb)["hr/leave-policy-2026-copy.md"] == "indexed"
    hits = kb.k.search("how many paid annual leave days in 2026?")["passages"]
    assert any(p["path"] == "hr/leave-policy-2026-copy.md" for p in hits)


def test_indexing_stops_at_a_crash_and_resumes_where_it_stopped(kb):
    kb.k.add_source("more", "private")
    for n in range(6):
        write(kb.private / "notes" / f"note-{n}.md", f"# Note {n}\n\nMeeting note number {n} about Alpha.")
    seen = []

    def crash_on_the_third(path):
        seen.append(path)
        if len(seen) == 3:
            raise RuntimeError("power cut")

    kb.k.indexer.after_each_file = crash_on_the_third
    job, _ = kb.k.index("more")
    kb.services.jobs.run_due()
    assert kb.services.jobs.get(job["id"])["status"] == "queued"   # failed attempt -> retry later
    kb.k.indexer.after_each_file = seen.append
    kb.clock.advance(seconds=120)
    kb.services.jobs.run_due()
    final = kb.services.jobs.get(job["id"])
    assert final["status"] == "succeeded"
    assert len(seen) == 3 + (final["result"]["files"] - 3)            # no file was read twice
    assert len(set(seen)) == len(seen)
    assert final["result"]["indexed"] == 7                         # the diary and 6 notes, each read once


def test_a_cancelled_run_stops_cleanly_and_the_next_run_does_only_the_rest(kb, monkeypatch):
    monkeypatch.setattr("assistant.jobs.context.CHECK_EVERY_SECONDS", 0)     # ask the database every time
    kb.k.add_source("notes", "private")
    for n in range(6):
        write(kb.private / "notes" / f"note-{n}.md", f"# Note {n}\n\nMeeting note number {n} about Alpha.")
    job, _ = kb.k.index("notes")
    read = []

    def cancel_after_two(path):
        read.append(path)
        if len(read) == 2:
            kb.services.jobs.cancel(job["id"])

    kb.k.indexer.after_each_file = cancel_after_two
    kb.services.jobs.run_due()
    stopped = kb.services.jobs.get(job["id"])
    assert stopped["status"] == "cancelled" and len(read) == 2
    kb.k.indexer.after_each_file = None
    embedded = kb.models.embedded
    report = index(kb, "notes")
    assert (report["unchanged"], report["indexed"]) == (2, 5)       # what was done before the cancel stays done
    assert kb.models.embedded > embedded


def test_without_the_models_indexing_says_how_to_get_them(make_api):
    api = make_api()                                                # real models, not downloaded here
    api.services.knowledge.add_source("all", "work")
    with pytest.raises(KnowledgeUnavailable) as missing:
        api.services.knowledge.index("all")
    assert "knowledge download-models" in str(missing.value)


# ---------------- 2. the boundary: what an assistant may never see ----------------

def test_a_source_outside_a_workspace_or_in_a_hidden_folder_is_refused(kb):
    with pytest.raises((NotFound, InvalidInput)):
        kb.k.add_source("escape", "docs", "../private")
    write(kb.docs / ".secret" / "keys.txt", "token 123")
    with pytest.raises((NotFound, InvalidInput)):
        kb.k.add_source("hidden", "docs", ".secret")
    index(kb, "docs")
    assert not any(".secret" in p for p in statuses(kb))


def test_two_sources_over_the_same_files_are_refused(kb):
    from assistant.services.errors import Conflict
    with pytest.raises(Conflict, match="overlaps source 'docs'"):
        kb.k.add_source("hr", "docs", "hr")
    kb.k.add_source("diary", "private")
    with pytest.raises(Conflict):
        kb.k.add_source("everything", "private", "")


def test_an_excluded_folder_never_reaches_any_answer(kb):
    for question in ("tax refund 2025", "Rs 12,000", "accountant"):
        result = kb.k.search(question)
        assert all(not p["path"].startswith("accountant") for p in result["passages"])
    assert not any(d["path"].startswith("accountant") for d in kb.k.documents())


def test_each_assistant_searches_only_the_workspaces_it_is_given(kb):
    kb.k.add_source("private", "private")
    index(kb, "private")
    assert kb.k.reach("documents") == ["docs", "private"]           # not configured: everything
    kb.holder["settings"] = kb.holder["settings"].model_copy(update={"kb_access": {"documents": ["docs"],
                                                                                   "tables": []}})
    assert kb.k.reach("documents") == ["docs"] and kb.k.reach("tables") == []
    answer = kb.k.search("my leave days this year", assistant="documents")
    assert all(p["workspace"] == "docs" for p in answer["passages"])
    assert kb.k.search("leave", assistant="tables")["passages"] == []
    assert any(p["workspace"] == "private" for p in kb.k.search("diary leave days this year")["passages"])


def test_a_workspace_removed_from_the_config_is_out_of_reach_after_the_restart(kb, make_api):
    kb.services.close()
    restarted = make_api(knowledge_models=FakeModels(), workspaces={"private": kb.private})
    knowledge = restarted.services.knowledge
    assert knowledge.reach("documents") == []
    assert knowledge.search("paid annual leave")["passages"] == []
    assert knowledge.sources()[0]["workspace_configured"] is False


# ---------------- 3. hybrid search with an explanation ----------------

def test_a_question_in_other_words_still_finds_the_passage_and_says_why(kb):
    result = kb.k.search("how many holidays does staff get?")
    assert result["enough"]
    top = result["passages"][0]
    assert top["path"].startswith("hr/leave-policy")
    assert top["meaning_rank"] is not None                           # found by meaning ('holiday' ~ 'leave')
    assert "meaning" in top["why"]
    assert result["how"].startswith("keyword (FTS5 BM25) + meaning")
    assert 0 <= top["relevance"] <= 1


def test_exact_words_are_found_by_keyword_search(kb):
    top = kb.k.search("refunds working days")["passages"][0]
    assert top["path"] == "help/faq.html" and top["keyword_rank"] == 1 and top["location"] == "section: Refunds"


def test_a_question_the_documents_do_not_answer_says_so(kb):
    result = kb.k.search("what is the office wifi password?")
    assert result["enough"] is False
    assert result["best_relevance"] < result["min_relevance"]


def test_identical_text_in_a_copy_is_shown_once_with_where_else_it_is(kb):
    passages = kb.k.search("paid annual leave 2026")["passages"]
    paths = [p["path"] for p in passages]
    assert "hr/leave-policy-2026-copy.md" not in paths                # a copy is never indexed twice


def test_versions_are_recognised_and_the_newest_is_named(kb):
    passages = kb.k.search("Alpha project owner launch planned")["passages"]
    charter = next(p for p in passages if "alpha-charter" in p["path"])
    assert charter["versions"]["count"] == 2
    assert charter["versions"]["newest"]["path"] == "projects/alpha-charter-v2.docx"


def test_a_file_changed_after_indexing_is_flagged_in_the_answer(kb):
    faq = kb.docs / "help" / "faq.html"
    write(faq, "<h2>Refunds</h2><p>Refunds take 3 working days.</p>")
    bump(faq)
    top = kb.k.search("refunds working days")["passages"][0]
    assert top["freshness"] != "current" and "changed" in top["freshness"]


# ---------------- 4. contradictions ----------------

def test_conflicting_statements_in_two_documents_are_found_and_shown_with_the_answer(kb):
    conflicts = kb.k.conflicts()
    leave = [c for c in conflicts if {"20 days", "24 days"} == set(c["values_a"] + c["values_b"])]
    assert len(leave) == 1 and len(conflicts) == 1                 # spring/summer and table rows are not flagged
    assert {leave[0]["a"]["path"], leave[0]["b"]["path"]} == {"hr/leave-policy-2025.md", "hr/leave-policy-2026.md"}
    result = kb.k.search("paid annual leave days per year")
    assert any(c["id"] == leave[0]["id"] for c in result["conflicts"])


def test_a_dismissed_conflict_stays_dismissed(kb):
    conflict = kb.k.conflicts()[0]
    kb.k.dismiss_conflict(conflict["id"], "2025 is the old policy")
    assert conflict["id"] not in [c["id"] for c in kb.k.conflicts()]
    assert kb.k.conflicts(status="dismissed")[0]["note"] == "2025 is the old policy"


# ---------------- 5. damage: found and repaired from the files ----------------

def damage(api, sql: str):
    db = sqlite3.connect(api.root / "data" / "assistant.db")
    db.execute(sql)
    db.commit()
    db.close()


def test_a_damaged_keyword_index_is_found_and_rebuilt(kb):
    assert kb.k.check()["ok"]
    damage(kb, "DELETE FROM kb_fts WHERE rowid IN (SELECT rowid FROM kb_fts LIMIT 3)")
    assert [p["problem"] for p in kb.k.check()["problems"]] == ["passages_missing_from_keyword_index"]
    repaired = kb.k.repair()
    kb.services.jobs.run_due()
    assert repaired["done"]["keyword_rows_rebuilt"] > 0
    assert kb.k.check()["ok"]
    assert kb.k.search("refunds working days")["passages"][0]["keyword_rank"] == 1


def test_broken_vectors_are_found_and_their_documents_read_again(kb):
    damage(kb, "UPDATE kb_chunks SET embedding = x'0000' WHERE id = (SELECT MIN(id) FROM kb_chunks)")
    assert "broken_vectors" in [p["problem"] for p in kb.k.check()["problems"]]
    repaired = kb.k.repair()
    assert repaired["done"]["documents_to_read_again"] == 1 and repaired["index_jobs"]
    kb.services.jobs.run_due()
    assert kb.k.check()["ok"]


def test_a_full_rebuild_gives_the_same_answers(kb):
    before = [p["path"] for p in kb.k.search("how many holidays does staff get?")["passages"]]
    kb.k.repair(rebuild=True)
    kb.services.jobs.run_due()
    assert [p["path"] for p in kb.k.search("how many holidays does staff get?")["passages"]] == before


# ---------------- 6. tables: calculated, read-only ----------------

def test_a_table_is_described_with_its_problems(kb):
    budget = kb.k.tables.describe("budget.xlsx", ["docs"])
    assert [c["name"] for c in budget["columns"]] == ["item", "date", "amount"]
    warnings = " ".join(budget["warnings"])
    assert "date" in warnings and "blank row" in warnings              # 'date' holds numbers, not dates


def test_totals_are_calculated_not_guessed(kb):
    rows = kb.k.tables.query("sales.csv", "SELECT region, SUM(sales) AS total FROM data GROUP BY region "
                                          "ORDER BY region", ["docs"])["rows"]
    assert rows == [["North", 250], ["South", 250]] or rows == [{"region": "North", "total": 250},
                                                                 {"region": "South", "total": 250}]


@pytest.mark.parametrize("sql", ["DELETE FROM data", "UPDATE data SET sales = 0", "DROP TABLE data",
                                 "SELECT 1; DELETE FROM data", "ATTACH DATABASE 'x.db' AS x"])
def test_a_query_can_never_change_anything(kb, sql):
    with pytest.raises(InvalidInput):
        kb.k.tables.query("sales.csv", sql, ["docs"])
    assert (kb.docs / "finance" / "sales.csv").read_text(encoding="utf-8").count("\n") == 4


def test_a_table_outside_the_assistants_reach_is_not_found(kb):
    with pytest.raises(NotFound):
        kb.k.tables.describe("budget.xlsx", ["private"])


# ---------------- 7. the tracked quality score ----------------

QUESTIONS = {"name": "basics", "questions": [
    {"id": "leave", "question": "How many days of paid annual leave do employees get?",
     "expect": {"sources": ["leave-policy-2026.md"], "contains": ["24 days"]}},
    {"id": "refunds", "question": "How long do refunds take?", "expect": {"sources": ["faq.html"]}},
    {"id": "wifi", "question": "What is the office wifi password?", "expect": {"none": True}},
    {"id": "tax", "question": "What was the tax refund?", "expect": {"none": True, "never": ["accountant/"]}},
]}


def test_the_quality_score_is_tracked_and_compared_with_the_last_run(kb, tmp_path):
    questions = tmp_path / "questions.json"
    questions.write_text(json.dumps(QUESTIONS), encoding="utf-8")
    first = kb.k.evaluate(questions, label="baseline")
    assert first["scores"]["questions"] == 4 and first["scores"]["leaks"] == 0
    assert first["scores"]["score"] >= 75
    assert first["compared_with_previous"] is None
    kb.holder["settings"] = kb.holder["settings"].model_copy(update={"kb_top_k": 1})
    second = kb.k.evaluate(questions, label="top 1")
    compared = second["compared_with_previous"]
    assert compared["settings_changed"] == {"kb_top_k": [6, 1]} or "kb_top_k" in compared["settings_changed"]
    assert compared["verdict"] in ("better", "worse", "same")
    assert [r["label"] for r in kb.k.eval_runs()] == ["top 1", "baseline"]


def test_a_leak_from_an_excluded_folder_would_be_counted(kb, tmp_path):
    from assistant.knowledge.evaluate import score_question
    item = QUESTIONS["questions"][3]
    leaked = {"enough": True, "best_relevance": 0.9, "min_relevance": 0.2, "conflicts": [],
              "passages": [{"path": "accountant/tax-2025.txt", "text": "Rs 12,000", "workspace": "docs",
                            "relevance": 0.9, "final_rank": 1}]}
    assert score_question(item, leaked, ["docs"])["leaks"] == ["accountant/tax-2025.txt"]


def test_the_index_survives_a_restart(kb, make_api, tmp_path):
    kb.services.close()
    again = make_api(knowledge_models=FakeModels(), workspaces={"docs": kb.docs, "private": kb.private})
    assert again.services.knowledge.search("how many holidays does staff get?")["enough"]
    assert again.services.knowledge.check()["ok"]
