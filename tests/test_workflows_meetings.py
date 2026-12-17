"""M7: the meeting notes analyzer, run as a LangGraph run under an M4 job (scripted models only)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from assistant.clock import FakeClock
from tests.m7_helpers import TRANSCRIPT_WEEK1, TRANSCRIPT_WEEK2, analyse_segment, meeting_brain

NOW = datetime(2026, 3, 3, 17, 0, tzinfo=ZoneInfo("Europe/London"))


@pytest.fixture
def omar(make_llm):
    api = make_llm(clock=FakeClock(NOW), timezone="Europe/London", user_name="Omar", wf_segment_turns=5)
    api.brain = meeting_brain(api.script)
    return api


def run(api, kind="meeting", **values):
    response = api.client.post("/api/v2/runs", json={"kind": kind, "input": values})
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    api.services.jobs.run_due()
    return api.client.get(f"/api/v2/runs/{run_id}").json()


def test_transcript_becomes_summary_decisions_actions_and_tasks(omar):
    result = run(omar, transcript=TRANSCRIPT_WEEK1)
    assert result["status"] == "succeeded", result
    out = result["output"]
    assert out["title"] == "Beacon weekly sync - week 1" and out["date"] == "2026-03-03"
    assert out["series"] == "beacon weekly sync"
    # parallel: 7 turns in parts of 5 -> 2 segments, each analysed by the model
    assert omar.brain.count("meeting_segment") == 2
    assert any("April 14" in d["text"] for d in out["decisions"])
    actions = {a["text"]: a for a in out["actions"]}
    extract = next(a for a in out["actions"] if "Beacon extract" in a["text"])
    # the owner changed halfway: Priya took it over from Omar, and that is kept
    assert extract["owner"] == "Priya"
    assert extract["owner_history"][0]["owner"] == "Omar"
    assert extract["due"] == "by Friday" and extract["due_at"].startswith("2026-03-06")
    vendor = next(a for a in out["actions"] if "vendor" in a["text"])
    assert vendor["owner"] == "Asha" and vendor["due"] is None and vendor["due_note"] == "no date was given"
    assert len(actions) == 2
    # tasks: other people's commitments become follow-ups in the user's task list
    tasks = omar.services.tasks.list_items()
    titles = sorted(t["title"] for t in tasks)
    assert titles == ["Follow up with Asha: sort out the vendor contract",
                      "Follow up with Priya: send the Beacon extract"]
    assert all("said (turn" in t["notes"] for t in tasks)
    saved = omar.client.get(f"/api/v2/meetings/{out['meeting_id']}").json()
    assert saved["by_person"]["Asha"][0]["quote"] == "Sounds good, the budget is 42000 for this quarter."
    assert len(saved["commitments"]) == 2


def test_running_the_same_transcript_twice_creates_nothing_twice(omar):
    first = run(omar, transcript=TRANSCRIPT_WEEK1)
    second = run(omar, transcript=TRANSCRIPT_WEEK1 + "\n\n")          # pasted again an hour later
    assert first["output"]["meeting_id"] == second["output"]["meeting_id"]
    assert len(omar.services.tasks.list_items()) == 2
    assert len(omar.client.get("/api/v2/meetings").json()) == 1
    assert len(omar.client.get("/api/v2/commitments").json()) == 2
    assert second["output"]["saved"]["tasks_created"] == []
    assert len(second["output"]["saved"]["already_saved"]) == 2


def test_commitments_are_followed_across_meetings_until_closed(omar):
    run(omar, transcript=TRANSCRIPT_WEEK1)
    week2 = run(omar, transcript=TRANSCRIPT_WEEK2)
    assert week2["status"] == "succeeded"
    saved = week2["output"]["saved"]
    # the vendor contract is reported done: Asha's commitment from week 1 is closed, and its task
    assert [c["text"] for c in saved["closed"]] == ["sort out the vendor contract"]
    # the Beacon extract comes back: the same commitment (no new task), now seen in two meetings
    assert saved["same_as_earlier"][0]["text"] == "send the Beacon extract"
    assert saved["tasks_created"] == []
    commitments = omar.client.get("/api/v2/commitments?status=open").json()
    assert [c["text"] for c in commitments] == ["send the Beacon extract"]
    assert len(commitments[0]["seen_in"]) == 2
    vendor_task = next(t for t in omar.services.tasks.list_items() if "vendor" in t["title"])
    assert vendor_task["status"] == "done"
    trends = omar.client.get("/api/v2/meetings/trends?series=beacon weekly sync").json()
    assert [m["date"] for m in trends["meetings"]] == ["2026-03-03", "2026-03-10"]
    assert "beacon" in trends["recurring_topics"] and "budget" in trends["recurring_topics"]
    assert trends["slipping"][0]["text"] == "send the Beacon extract"
    assert trends["owner_changes"][0]["now"] == "Priya"
    assert trends["closed"][0]["text"] == "sort out the vendor contract"


def test_completing_the_task_closes_the_commitment(omar):
    run(omar, transcript=TRANSCRIPT_WEEK1)
    task = next(t for t in omar.services.tasks.list_items() if "Beacon" in t["title"])
    omar.services.tasks.complete(task["id"], task["version"])
    open_ = omar.client.get("/api/v2/commitments?status=open").json()
    assert [c["text"] for c in open_] == ["sort out the vendor contract"]


def test_quotes_are_checked_against_the_speaker(omar):
    def lying_analyst(messages):
        result = analyse_segment(messages)
        result["actions"].append({"text": "buy a boat", "owner": "Omar", "said_by": "Omar", "turn": 1,
                                  "quote": "I'll buy a boat", "due": None})          # nobody said this
        result["decisions"].append({"text": "budget", "speaker": "Omar", "turn": 4,
                                    "quote": "the budget is 42000 for this quarter"})  # Asha said it
        return result

    omar.brain.on("meeting_segment", lying_analyst)
    out = run(omar, transcript=TRANSCRIPT_WEEK1)["output"]
    assert all("boat" not in a["text"] for a in out["actions"])
    assert any(u["text"] == "buy a boat" and "not in the transcript" in u["why"] for u in out["unverified"])
    budget = next(d for d in out["decisions"] if d["text"] == "budget")
    assert budget["speaker"] == "Asha"


def test_self_check_revises_within_the_limit_and_reports_what_is_left(omar):
    omar.brain.then("meeting_critique", {"problems": ["names the wrong owner"]},
                    {"problems": ["still too vague"]}, {"problems": ["still too vague"]})
    result = run(omar, transcript=TRANSCRIPT_WEEK1)
    assert omar.brain.count("meeting_revise") == 2              # wf_max_revisions = 2, never more
    assert omar.brain.count("meeting_critique") == 3
    assert result["output"]["revisions"] == 2
    assert any("still wrong after 2 revision(s): still too vague" in i for i in result["issues"])


def test_no_user_name_means_follow_ups_and_a_note(make_llm):
    api = make_llm(clock=FakeClock(NOW), timezone="Europe/London")
    meeting_brain(api.script)
    result = run(api, transcript=TRANSCRIPT_WEEK1)
    assert any("user_name is not set" in i for i in result["issues"])


def test_bad_transcript_is_refused_at_once(omar):
    response = omar.client.post("/api/v2/runs", json={"kind": "meeting", "input": {"transcript": "just some words"}})
    assert response.status_code == 422
    assert "who said what" in response.json()["error"]["message"]


def test_the_users_own_items_become_their_tasks(omar):
    run(omar, transcript="Omar: I'll book the venue by Friday.\nPriya: Great.")
    assert [t["title"] for t in omar.services.tasks.list_items()] == ["book the venue"]
