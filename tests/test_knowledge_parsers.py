"""M6: reading each file format, cutting text into passages, telling versions and copies apart,
and spotting statements that contradict each other. Pure functions: no database, no models."""

import pytest

from assistant.knowledge.chunking import chunk_sections, version_of
from assistant.knowledge.conflicts import compare_sentences
from assistant.knowledge.parsers import ParseProblem, Section, parse
from tests.m6_helpers import (build_library, make_blank_pdf, make_docx, make_pptx, make_text_pdf, make_xlsx,
                              write)


def read(path):
    return parse(path, path.read_bytes())


# ---------------- every supported format gives text with a place in the file ----------------

def test_markdown_passages_know_their_section(tmp_path):
    parsed = read(write(tmp_path / "policy.md", "# Leave\n\nEmployees get 24 days.\n\n## Carry over\n\nUp to 5 days."))
    assert parsed.kind == "md"
    places = {s.text: s.location for s in parsed.sections}
    assert places["Employees get 24 days."] == "section: Leave"
    assert places["Up to 5 days."].endswith("Carry over")


def test_word_documents_keep_headings_and_tables(tmp_path):
    parsed = read(make_docx(tmp_path / "prices.docx", "Prices", "Our list prices.", table=[["item", "cost"], ["pen", "10"]]))
    assert parsed.kind == "docx"
    assert any("Our list prices." in s.text and s.location == "section: Prices" for s in parsed.sections)
    assert parsed.tables[0].header == ["item", "cost"] and parsed.tables[0].rows == [["pen", "10"]]


def test_spreadsheets_become_tables_and_blank_rows_are_counted_not_read(tmp_path):
    parsed = read(make_xlsx(tmp_path / "budget.xlsx", {"Budget": [["item", "amount"], ["Laptops", 50000],
                                                                  [None, None], ["Cloud", 20000]]}))
    table = parsed.tables[0]
    assert (table.name, table.header, table.blank_rows) == ("Budget", ["item", "amount"], 1)
    assert table.rows == [["Laptops", 50000], ["Cloud", 20000]]
    assert parsed.sections[0].location == "sheet Budget, rows 2-4"           # real row numbers
    assert "1 blank row(s) left out" in parsed.notes[0]


def test_csv_tsv_json_html_pptx_and_text_pdf(tmp_path):
    assert read(write(tmp_path / "s.csv", "region,sales\nNorth,100\n")).tables[0].rows == [["North", "100"]]
    assert read(write(tmp_path / "s.tsv", "a\tb\n1\t2\n")).tables[0].header == ["a", "b"]
    assert "team.lead: Priya" in read(write(tmp_path / "d.json", '{"team": {"lead": "Priya"}}')).sections[0].text
    html = read(write(tmp_path / "faq.html", "<title>FAQ</title><script>steal()</script><h2>Refunds</h2><p>7 days.</p>"))
    assert "steal" not in " ".join(s.text for s in html.sections)              # scripts are never text
    assert html.sections[-1].location == "section: Refunds"
    slides = read(make_pptx(tmp_path / "deck.pptx", "First slide", "Second slide"))
    assert [(s.text, s.location) for s in slides.sections] == [("First slide", "slide 1"), ("Second slide", "slide 2")]
    pdf = read(make_text_pdf(tmp_path / "r.pdf", "Refunds take 7 working days"))
    assert [(s.text, s.location) for s in pdf.sections] == [("Refunds take 7 working days", "page 1")]


@pytest.mark.parametrize("name, make, status", [
    ("empty.txt", lambda p: write(p, ""), "empty"),
    ("blank.txt", lambda p: write(p, "  \n\n "), "empty"),
    ("scan.pdf", make_blank_pdf, "scanned"),
    ("photo.png", lambda p: p.write_bytes(b"\x89PNG"), "scanned"),
    ("broken.pdf", lambda p: p.write_bytes(b"%PDF-1.4 cut off"), "unreadable"),
    ("broken.docx", lambda p: p.write_bytes(b"not a zip"), "unreadable"),
    ("old.doc", lambda p: p.write_bytes(b"\xd0\xcf\x11\xe0"), "unsupported"),
    ("notes.xyz", lambda p: write(p, "x"), "unsupported"),
])
def test_files_that_cannot_be_used_say_why_instead_of_failing(tmp_path, name, make, status):
    path = tmp_path / name
    make(path)
    with pytest.raises(ParseProblem) as problem:
        read(path)
    assert problem.value.status == status and problem.value.reason


# ---------------- passages ----------------

def test_long_text_is_cut_with_overlap_and_never_mixes_two_places():
    long = " ".join(f"word{i}" for i in range(400))
    chunks = chunk_sections([Section(long, "page 1"), Section("Short closing note.", "page 2")], 500, 80)
    assert len(chunks) > 3
    assert all(len(c["text"]) <= 500 for c in chunks)
    assert {c["location"] for c in chunks} == {"page 1", "page 2"}
    assert chunks[-1]["text"] == "Short closing note." and chunks[-1]["location"] == "page 2"
    first, second = chunks[0]["text"].split(), chunks[1]["text"].split()
    assert set(first[-5:]) & set(second[:15])                                # overlap carries context over


# ---------------- versions and copies, from file names ----------------

@pytest.mark.parametrize("path, key, label", [
    ("projects/alpha-charter-v1.docx", "alpha-charter", "v1"),
    ("archive/alpha-charter-v2.docx", "alpha-charter", "v2"),             # the folder is not part of the key
    ("leave-policy-2026.md", "leave-policy", "2026"),
    ("report FINAL FINAL.docx", "report", "final final"),
    ("budget (1).xlsx", "budget", "(1)"),
    ("budget-copy.xlsx", "budget", "copy"),
])
def test_versions_of_one_document_share_a_key(path, key, label):
    found_key, found_label = version_of(path)
    assert found_key == key
    assert label in found_label.lower()


# ---------------- contradictions ----------------

def test_the_same_statement_with_different_numbers_is_a_conflict():
    found = compare_sentences("Employees get 20 days of paid annual leave per year.",
                              "Employees get 24 days of paid annual leave per year.", 0.5)
    assert found and found["values_a"] == ["20 days"] and found["values_b"] == ["24 days"]


@pytest.mark.parametrize("first, second", [
    ("Employees get 24 days of paid leave.", "Employees get 24 days of paid leave."),       # same values
    ("Leave policy 2025", "Leave policy 2026"),                                               # only years: titles
    ("Employees get 24 days of paid leave.", "The office has 3 meeting rooms."),             # different subjects
    ("Budget is 40 lakh and 5 laptops.", "Budget is 40 lakh."),                               # one adds detail
])
def test_things_that_only_look_like_conflicts_are_not(first, second):
    assert compare_sentences(first, second, 0.5) is None


def test_numbers_that_are_labels_are_not_values_but_stated_numbers_are():
    from assistant.knowledge.conflicts import values
    assert values("Observation 5: moisture at plot 5 was recorded on day 5.") == []
    assert values("The team size is 4; a total of 12 sites; budget Rs 40 lakh.") == ["4", "12", "rs 40 lakh"]
    assert compare_sentences("Note 3: sensors were checked at plot 3 today.",
                             "Note 4: sensors were checked at plot 4 today.", 0.5) is None
    assert compare_sentences("The Alpha team size is 4.", "The Alpha team size is 6.", 0.5)


def test_dates_are_compared_as_dates_not_as_their_digits():
    found = compare_sentences("The launch date is 1 Jan 2025 for Alpha.", "The launch date is 1 Mar 2025 for Alpha.", 0.5)
    assert found and found["values_a"] != found["values_b"]
    assert "1" not in found["values_a"]


def test_the_test_library_builds(tmp_path):
    root = build_library(tmp_path / "docs")
    assert len([p for p in root.rglob("*") if p.is_file()]) == 15
