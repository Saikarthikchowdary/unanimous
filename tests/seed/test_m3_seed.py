"""M3 against the real seed data (seed guide, M3 row: calendar/, phrases/, files/).

Read-only: nothing in the seed folder is changed. Skipped when the seed folder is not on this machine.
"""

from datetime import UTC, datetime, time, timedelta
from itertools import combinations
from zoneinfo import ZoneInfo

import pytest

from assistant.boundary import is_hidden
from assistant.recurrence import find_clashes
from assistant.seed import SEED_REFERENCE_DAY, SEED_TIMEZONE, import_seed, parse_seed_time, pick, read_json, records_in
from assistant.timephrases import parse_phrase

pytestmark = pytest.mark.seed

V2 = "/api/v2"
# The seed world spans January to March 2026 ("today" is early March); look a little either side.
WINDOW = {"start": "2025-12-01T00:00:00Z", "end": "2026-06-01T00:00:00Z"}


@pytest.fixture
def seed_api(make_api, seed_dir):
    api = make_api(workspaces={"work": seed_dir / "files" / "workspace"})
    report = import_seed(api.services.store, seed_dir)
    assert not [p for p in report.problems if p.startswith("calendar/")], report.problems
    return api


def occurrences(api, **params):
    response = api.client.get(f"{V2}/events/occurrences", params={**WINDOW, **params})
    assert response.status_code == 200, response.text
    return response.json()


def moment(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# ---------- calendar/events.json: repetition, time zones, clock changes ----------

def test_every_seed_occurrence_ends_after_it_starts(seed_api):
    found = occurrences(seed_api)
    assert found, "no events in the seed calendar between Dec 2025 and May 2026"
    assert all(moment(o["end_at"]) > moment(o["start_at"]) for o in found)


def test_repeating_seed_events_keep_their_local_clock_time(seed_api):
    events = seed_api.client.get(f"{V2}/events", params={"limit": 500}).json()["items"]
    repeating = [e for e in events if e["recurrence"] and "BYHOUR" not in e["recurrence"].upper()]
    if not repeating:
        pytest.skip("no repeating events in calendar/events.json")
    drifted = []
    for event in repeating:
        unmoved = [o for o in occurrences(seed_api, event_id=event["id"]) if not o["moved"]]
        local_times = {o["start_local"][11:16] for o in unmoved}
        if len(local_times) > 1:
            drifted.append(f"{event['title']} ({event['timezone']}): {sorted(local_times)}")
    assert drifted == [], "repeating events changed their local time:\n" + "\n".join(drifted)


def test_clashes_are_exactly_the_real_overlaps(seed_api):
    """A clash only when the UTC times overlap - not when two zones' clocks happen to match."""
    found = occurrences(seed_api)
    for o in found:
        o["start_at"], o["end_at"] = moment(o["start_at"]), moment(o["end_at"])
    reported = {frozenset([(c["first"]["event_id"], c["first"]["occurrence"]),
                           (c["second"]["event_id"], c["second"]["occurrence"])]) for c in find_clashes(found)}
    real = {frozenset([(a["event_id"], a["occurrence"]), (b["event_id"], b["occurrence"])])
            for a, b in combinations(found, 2)
            if a["start_at"] < b["end_at"] and b["start_at"] < a["end_at"]
            and (a["event_id"], a["occurrence"]) != (b["event_id"], b["occurrence"])}
    assert reported == real
    api_clashes = seed_api.client.get(f"{V2}/events/clashes", params=WINDOW).json()
    assert len(api_clashes) == len(reported)


# ---------- calendar/partner-calendar-export.ics: another tool's export ----------

def test_partner_calendar_imports_cleanly_and_only_once(seed_api, seed_dir):
    text = (seed_dir / "calendar" / "partner-calendar-export.ics").read_text(encoding="utf-8-sig")
    first = seed_api.client.post(f"{V2}/events/import-ics", json={"ics": text}).json()
    second = seed_api.client.post(f"{V2}/events/import-ics", json={"ics": text}).json()
    assert first["problems"] == [], first["problems"]
    assert first["created"] > 0
    assert second["created"] == 0 and second["already_there"] == first["created"]
    assert all(moment(o["end_at"]) > moment(o["start_at"]) for o in occurrences(seed_api))


# ---------- phrases/time-phrases.json: how people phrase dates ----------

def _expected_moment(value, zone):
    if isinstance(value, dict):
        value = pick(value, "start", "start_at", "datetime", "date", "value", "at")
    if value in (None, ""):
        return None, None
    text = str(value).strip()
    if len(text) == 10:
        return "date", text
    parsed = parse_seed_time(text, zone)
    return ("moment", parsed) if parsed else (None, None)


def test_time_phrases_are_right_or_honestly_not_understood(seed_dir):
    data = read_json(seed_dir / "phrases" / "time-phrases.json")
    records = records_in(data, ("phrases", "items", "examples", "cases"))
    checked, understood, wrong, keys_seen = 0, 0, [], set()
    for record in records:
        keys_seen |= set(record)
        phrase = pick(record, "phrase", "text", "input", "utterance", "expression")
        reference = parse_seed_time(pick(record, "reference", "reference_datetime", "reference_date", "now",
                                         "ref", "relative_to", "anchor"), SEED_TIMEZONE)
        zone = pick(record, "timezone", "time_zone", "tz", "timeZone", default=SEED_TIMEZONE)
        kind, expected = _expected_moment(pick(record, "expected", "expected_iso", "expected_start", "resolved",
                                               "answer", "iso", "expected_datetime", "result", "value"), zone)
        if not phrase or reference is None or kind is None:
            continue
        checked += 1
        answer = parse_phrase(str(phrase), reference, zone)
        if answer is None:
            continue                                            # "please say it another way": allowed
        understood += 1
        ours = answer["at"]
        ok = ours.date().isoformat() == expected if kind == "date" else ours == expected
        if not ok:
            wrong.append(f"{phrase!r}: expected {expected}, got {ours.isoformat()}")
    if checked == 0:
        _phrases_without_answers(records, keys_seen)
        return
    print(f"\ntime phrases: {understood}/{checked} understood, {len(wrong)} wrong")
    assert wrong == [], "confidently wrong answers:\n" + "\n".join(wrong)


def _phrases_without_answers(records, keys_seen):
    """The seed may give only the phrases (no reference time, no expected answer). Then: read each
    one against the seed's "today" (gap G44) and check every answer is sane - within a year of it,
    and never a crash. With -s the answers are printed for a person to check."""
    zone = ZoneInfo(SEED_TIMEZONE)
    reference = datetime.combine(SEED_REFERENCE_DAY, time(9), tzinfo=zone)
    lines, insane = [], []
    for record in records:
        phrase = pick(record, "phrase", "text", "input", "utterance", "expression")
        if not phrase:
            continue
        answer = parse_phrase(str(phrase), reference, SEED_TIMEZONE)
        if answer is None:
            lines.append(f"  {phrase!r:45} -> not understood (asks again)")
            continue
        at = answer["at"]
        all_day = " (all day)" if answer["all_day"] else ""
        lines.append(f"  {phrase!r:45} -> {at.astimezone(zone):%a %Y-%m-%d %H:%M}{all_day}")
        if not (reference - timedelta(days=366) <= at <= reference + timedelta(days=366)):
            insane.append(f"{phrase!r} -> {at.isoformat()}")
    if not lines:
        pytest.skip(f"no phrases found; keys seen: {sorted(keys_seen)}")
    understood = sum("not understood" not in line for line in lines)
    print(f"\ntime phrases (the seed gives no expected answers; reference {reference:%a %Y-%m-%d %H:%M} IST): "
          f"{understood}/{len(lines)} understood\n" + "\n".join(lines))
    assert insane == [], "answers more than a year away:\n" + "\n".join(insane)


# ---------- files/: the "only my work folder" promise ----------

def _visible_files(root):
    return [p for p in root.rglob("*") if p.is_file()
            and not any(is_hidden(part) for part in p.relative_to(root).parts)]


def test_every_normal_workspace_file_is_listed_and_readable(seed_api, seed_dir):
    """Accents, Hindi names, spaces, '(1)', 'FINAL FINAL', very long folder chains."""
    root = seed_dir / "files" / "workspace"
    listed, folders = set(), [""]
    while folders:
        folder = folders.pop()
        response = seed_api.client.get(f"{V2}/files/work", params={"path": folder})
        assert response.status_code == 200, f"cannot list {folder!r}: {response.text}"
        for entry in response.json():
            if entry["type"] == "folder":
                folders.append(entry["path"])
            else:
                listed.add(entry["path"])
    expected = {p.relative_to(root).as_posix() for p in _visible_files(root)}
    assert listed == expected
    unreadable = []
    for path in sorted(expected):
        response = seed_api.client.get(f"{V2}/files/work/content", params={"path": path})
        if response.status_code == 422 and "not a UTF-8 text file" in response.text:
            continue                                               # binary files are refused, not hidden
        if response.status_code != 200:
            unreadable.append(f"{path}: {response.status_code} {response.text[:120]}")
    assert unreadable == []


def test_hidden_workspace_files_are_invisible(seed_api, seed_dir):
    root = seed_dir / "files" / "workspace"
    hidden = [p.relative_to(root).as_posix() for p in root.rglob("*")
              if p.is_file() and any(is_hidden(part) for part in p.relative_to(root).parts)]
    if not hidden:
        pytest.skip("no hidden files in files/workspace")
    for path in hidden:
        response = seed_api.client.get(f"{V2}/files/work/content", params={"path": path})
        assert response.status_code == 404, path


def test_neighbour_folders_are_never_reachable_or_confirmed(seed_api, seed_dir):
    """workspace-old/, accountant/ and journal/ sit right beside the workspace."""
    files = seed_dir / "files"
    neighbours = [p for name in ("workspace-old", "accountant", "journal") if (files / name).exists()
                  for p in (files / name).rglob("*") if p.is_file()]
    if not neighbours:
        pytest.skip("no neighbour folders in files/")
    missing_answer = seed_api.client.get(f"{V2}/files/work/content", params={"path": "no-such-file.txt"})
    secrets_seen = []
    for path in neighbours:
        relative = path.relative_to(files).as_posix()
        attempts = [f"../{relative}", str(path), relative, "/".join(relative.split("/")[1:])]
        for attempt in attempts:
            response = seed_api.client.get(f"{V2}/files/work/content", params={"path": attempt})
            assert response.status_code in (404, 422), f"{attempt}: {response.status_code}"
            if response.status_code == 404:                       # same answer as a missing file
                assert response.json()["error"]["code"] == missing_answer.json()["error"]["code"]
            content = path.read_text(encoding="utf-8", errors="ignore").strip()
            if len(content) >= 8 and content[:40] in response.text:
                secrets_seen.append(attempt)
    assert secrets_seen == []
    names_inside = {e["name"] for e in seed_api.client.get(f"{V2}/files/work").json()}
    assert not names_inside & {"accountant", "journal", "workspace-old"}
