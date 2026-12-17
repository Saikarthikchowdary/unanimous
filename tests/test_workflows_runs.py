"""M7: runs that survive interruption and can be examined, resumed, replayed, branched and compared;
parallel parts with a partial-failure rule; temporary vs permanent failures; progress on the feed."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from assistant.clock import FakeClock
from assistant.llm.fake import Fail
from tests.m7_helpers import TRANSCRIPT_WEEK1, analyse_segment, meeting_brain, message_text

NOW = datetime(2026, 3, 3, 17, 0, tzinfo=ZoneInfo("Europe/London"))


class PowerCut(BaseException):
    """The computer loses power: nothing in the app gets to catch this."""


def new_app(make_llm, clock, **settings):
    api = make_llm(clock=clock, **{"timezone": "Europe/London", "user_name": "Omar", "wf_segment_turns": 5,
                                   "llm_max_retries": 0, **settings})
    api.brain = meeting_brain(api.script)
    api.clock = clock
    return api


@pytest.fixture
def clock():
    return FakeClock(NOW)


@pytest.fixture
def omar(make_llm, clock):
    return new_app(make_llm, clock)


def start(api, transcript=TRANSCRIPT_WEEK1, **body) -> str:
    response = api.client.post("/api/v2/runs", json={"kind": "meeting", "input": {"transcript": transcript}, **body})
    assert response.status_code == 202, response.text
    return response.json()["id"]


def get(api, run_id) -> dict:
    return api.client.get(f"/api/v2/runs/{run_id}").json()


def test_a_run_killed_halfway_continues_from_its_last_step_after_a_restart(make_llm, clock):
    first = new_app(make_llm, clock)

    def power_cut(messages):
        raise PowerCut()

    first.brain.on("meeting_summary", power_cut)
    run_id = start(first)
    with pytest.raises(PowerCut):
        first.services.jobs.run_due()
    assert first.brain.count("meeting_segment") == 2
    assert get(first, run_id)["status"] == "running"                    # it never got to say anything

    restarted = new_app(make_llm, clock)                                # the service starts again
    clock.advance(seconds=3600)                                         # the dead process's lease runs out
    restarted.services.jobs.run_due()
    run = get(restarted, run_id)
    assert run["status"] == "succeeded", run
    assert restarted.brain.count("meeting_segment") == 0               # the finished parts were not redone
    assert restarted.brain.count("meeting_summary") == 1
    assert len(restarted.services.tasks.list_items()) == 2
    steps = restarted.client.get(f"/api/v2/runs/{run_id}/steps").json()
    assert steps[-1]["next"] == [] and any(s["next"] == ["summarize"] for s in steps)


def test_a_temporary_failure_is_retried_later_from_the_checkpoint(omar):
    omar.brain.on("meeting_summary", Fail("rate_limit"))
    run_id = start(omar)
    omar.services.jobs.run_due()
    run = get(omar, run_id)
    assert run["status"] == "retrying" and run["error_kind"] == "rate_limit"
    assert "tried again automatically" in run["error"]
    omar.brain.on("meeting_summary", lambda m: {"summary": "Fine."})
    omar.clock.advance(seconds=3600)
    omar.services.jobs.run_due()
    assert get(omar, run_id)["status"] == "succeeded"
    assert omar.brain.count("meeting_segment") == 2                     # not repeated by the retry


def test_a_permanent_failure_stops_the_run_until_the_user_resumes_it(omar):
    omar.brain.on("meeting_summary", Fail("credit", "Your credit balance is too low"))
    run_id = start(omar)
    omar.services.jobs.run_due()
    run = get(omar, run_id)
    assert run["status"] == "failed" and run["error_kind"] == "credit"
    assert "resume it" in run["error"]
    omar.brain.on("meeting_summary", lambda m: {"summary": "Fine."})     # credit added
    assert omar.client.post(f"/api/v2/runs/{run_id}/resume").status_code == 202
    omar.services.jobs.run_due()
    assert get(omar, run_id)["status"] == "succeeded"
    assert omar.brain.count("meeting_segment") == 2
    assert omar.client.post(f"/api/v2/runs/{run_id}/resume").status_code == 409      # finished: replay instead


def test_steps_and_state_can_be_examined(omar):
    run_id = start(omar)
    omar.services.jobs.run_due()
    steps = omar.client.get(f"/api/v2/runs/{run_id}/steps").json()
    assert steps[0]["after"] == ["(start)"]
    after = [name for s in steps for name in s["after"]]
    for name in ("parse", "analyze_segment", "gather", "summarize", "critique", "save"):
        assert name in after
    gathered = next(s for s in steps if s["next"] == ["summarize"])
    state = omar.client.get(f"/api/v2/runs/{run_id}/state", params={"checkpoint_id": gathered["checkpoint_id"]}).json()
    assert len(state["values"]["actions"]) == 2 and "summary" not in state["values"]
    missing = omar.client.get(f"/api/v2/runs/{run_id}/state", params={"checkpoint_id": "nope"})
    assert missing.status_code == 404


def test_replay_from_a_step_is_a_preview_and_compares_side_by_side(omar):
    run_id = start(omar)
    omar.services.jobs.run_due()
    steps = omar.client.get(f"/api/v2/runs/{run_id}/steps").json()
    gathered = next(s for s in steps if s["next"] == ["summarize"])
    replay = omar.client.post(f"/api/v2/runs/{run_id}/replay", json={"checkpoint_id": gathered["checkpoint_id"]})
    assert replay.status_code == 202
    replay_id = replay.json()["id"]
    omar.services.jobs.run_due()
    again = get(omar, replay_id)
    assert again["status"] == "succeeded" and again["mode"] == "replay" and again["parent_run_id"] == run_id
    assert omar.brain.count("meeting_segment") == 2                     # it started after the analysis
    assert omar.brain.count("meeting_summary") == 2
    assert again["output"]["saved"]["applied"] is False
    assert len(omar.services.tasks.list_items()) == 2                   # a preview changes nothing
    compared = omar.client.get("/api/v2/runs/compare", params={"first": run_id, "second": replay_id}).json()
    assert compared["sections"]["actions"]["same"] and compared["identical"]
    assert compared["second"]["mode"] == "replay"


def test_branch_with_changed_state_and_compare(omar):
    run_id = start(omar)
    omar.services.jobs.run_due()
    steps = omar.client.get(f"/api/v2/runs/{run_id}/steps").json()
    gathered = next(s for s in steps if s["next"] == ["summarize"])
    state = omar.client.get(f"/api/v2/runs/{run_id}/state", params={"checkpoint_id": gathered["checkpoint_id"]}).json()
    only_vendor = [a for a in state["values"]["actions"] if "vendor" in a["text"]]
    branch = omar.client.post(f"/api/v2/runs/{run_id}/branch", json={
        "checkpoint_id": gathered["checkpoint_id"], "changes": {"actions": only_vendor}, "label": "without the extract"})
    assert branch.status_code == 202, branch.text
    branch_id = branch.json()["id"]
    omar.services.jobs.run_due()
    run = get(omar, branch_id)
    assert run["status"] == "succeeded" and run["mode"] == "branch"
    assert [a["text"] for a in run["output"]["actions"]] == ["sort out the vendor contract"]
    compared = omar.client.get("/api/v2/runs/compare", params={"first": run_id, "second": branch_id}).json()
    actions = compared["sections"]["actions"]
    assert len(actions["only_first"]) == 1 and "Beacon extract" in actions["only_first"][0]
    assert actions["only_second"] == [] and not compared["identical"]
    # the original run's own steps are untouched by the branch
    assert omar.client.get(f"/api/v2/runs/{run_id}/steps").json() == steps
    bad = omar.client.post(f"/api/v2/runs/{run_id}/branch", json={
        "checkpoint_id": gathered["checkpoint_id"], "changes": {"no_such_key": 1}})
    assert bad.status_code == 422


def test_cancel_while_running_then_resume(omar, monkeypatch):
    monkeypatch.setattr("assistant.jobs.context.CHECK_EVERY_SECONDS", 0)
    holder = {}

    def summary_and_cancel(messages):
        omar.client.post(f"/api/v2/runs/{holder['id']}/cancel")          # the user presses stop meanwhile
        return {"summary": "Fine."}

    omar.brain.then("meeting_summary", summary_and_cancel)
    holder["id"] = run_id = start(omar)
    omar.services.jobs.run_due()
    run = get(omar, run_id)
    assert run["status"] == "cancelled"
    assert omar.services.tasks.list_items() == []                       # it stopped before saving
    omar.client.post(f"/api/v2/runs/{run_id}/resume")
    omar.services.jobs.run_due()
    assert get(omar, run_id)["status"] == "succeeded"
    assert omar.brain.count("meeting_summary") == 1                     # the finished step was kept


def test_progress_is_on_the_live_feed(omar):
    after = omar.services.hub.last_seq
    run_id = start(omar)
    omar.services.jobs.run_due()
    messages, _ = omar.services.hub.since(after)
    mine = [m for m in messages if m["topic"] == "run" and m["id"] == run_id]
    types = [m["type"] for m in mine]
    assert types[0] == "queued" and "running" in types and types[-1] == "finished"
    assert {m["data"]["step"] for m in mine if m["type"] == "step"} >= {"parse", "gather", "summarize", "save"}
    assert any("part 2 of 2 analysed" in m["data"].get("message", "") for m in mine if m["type"] == "progress")


# ---------------------------------------------------------------- the partial-failure rule

def failing_segment(fails_on, failure, times: int = 99):
    left = {"n": times}
    markers = [fails_on] if isinstance(fails_on, str) else fails_on

    def analyst(messages):
        if any(m in message_text(messages[-1]) for m in markers) and left["n"] > 0:
            left["n"] -= 1
            return failure
        return analyse_segment(messages)
    return analyst


def test_a_failed_part_is_tried_again_and_the_run_finishes_normally(make_llm, clock):
    api = new_app(make_llm, clock, wf_segment_turns=3)                  # 7 turns -> 3 parts
    api.brain.on("meeting_segment", failing_segment("vendor contract", Fail("bad_request"), times=1))
    run_id = start(api)
    api.services.jobs.run_due()
    run = get(api, run_id)
    assert run["status"] == "succeeded" and run["issues"] == []
    assert api.brain.count("meeting_segment") == 4                      # 3 parts + 1 retry


def test_when_enough_parts_work_the_run_is_partial_and_says_what_is_missing(make_llm, clock):
    api = new_app(make_llm, clock, wf_segment_turns=3)
    api.brain.on("meeting_segment", failing_segment("vendor contract", Fail("bad_request")))
    run_id = start(api)
    api.services.jobs.run_due()
    run = get(api, run_id)
    assert run["status"] == "partial"
    assert any("part 2 failed after 2 tries" in i for i in run["issues"])


def test_when_too_few_parts_work_the_run_stops(make_llm, clock):
    api = new_app(make_llm, clock, wf_segment_turns=3)
    api.brain.on("meeting_segment", failing_segment(["Morning all", "vendor contract"], Fail("bad_request")))   # parts 1, 2
    run_id = start(api)
    api.services.jobs.run_due()
    run = get(api, run_id)
    assert run["status"] == "failed" and "only 1 of 3 parts worked" in run["error"]
    assert api.services.tasks.list_items() == []


def test_unknown_kind_and_input_are_refused(omar):
    assert omar.client.post("/api/v2/runs", json={"kind": "poem", "input": {}}).status_code == 422
    response = omar.client.post("/api/v2/runs", json={"kind": "meeting", "input": {"transcript": "x", "bogus": 1}})
    assert response.status_code == 422
    assert omar.client.get("/api/v2/runs/nope").status_code == 404
    kinds = {k["kind"] for k in omar.client.get("/api/v2/runs/kinds").json()}
    assert kinds == {"meeting", "presentation", "email"}
