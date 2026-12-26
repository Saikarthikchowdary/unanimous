"""UI M7 additions (docs/ui/gap-log.md U-B14, U-B15): replay with another model, and steps that ran
side by side say which parts worked and which failed."""

from assistant.llm.fake import Fail
from tests.test_workflows_runs import clock, failing_segment, get, new_app, start  # noqa: F401 - fixtures


def test_a_replay_can_use_another_model_and_compares(make_llm, clock):
    api = new_app(make_llm, clock)
    run_id = start(api)
    api.services.jobs.run_due()
    replay = api.client.post(f"/api/v2/runs/{run_id}/replay", json={"model": "fake-small"})
    assert replay.status_code == 202, replay.text
    assert replay.json()["variant"] == {"model": "fake-small"}
    api.services.jobs.run_due()
    assert get(api, replay.json()["id"])["status"] == "succeeded"
    compared = api.client.get("/api/v2/runs/compare", params={"first": run_id, "second": replay.json()["id"]}).json()
    assert compared["second"]["variant"] == {"model": "fake-small"}
    assert api.client.post(f"/api/v2/runs/{run_id}/replay", json={"model": "nope"}).status_code == 422


def test_parallel_steps_list_their_parts(make_llm, clock):
    api = new_app(make_llm, clock, wf_segment_turns=3)                  # 3 parts, one keeps failing
    api.brain.on("meeting_segment", failing_segment("vendor contract", Fail("bad_request")))
    run_id = start(api)
    api.services.jobs.run_due()
    steps = api.client.get(f"/api/v2/runs/{run_id}/steps").json()
    parallel = next(s for s in steps if len(s["after"]) > 1)
    assert [p["ok"] for p in parallel["parts"]] == [True, False, True]
    assert parallel["parts"][1]["error"] and parallel["parts"][1]["kind"] == "bad_request"
    assert all("parts" not in s for s in steps if len(s["after"]) == 1)
