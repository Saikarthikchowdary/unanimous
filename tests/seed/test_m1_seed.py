"""M1 against the real seed data (seed guide, M1 row: profile/, samples/, secret-looking values).

Skipped automatically when the seed folder is not on this machine.
"""

import json
import logging
from zoneinfo import ZoneInfo

import pytest

from assistant import observability
from assistant.domain import Note, clean_text
from assistant.redact import NAMED_SECRET, SECRET_PATTERNS, redact_text
from assistant.seed import SEED_LAYOUT, check_seed, note_values, read_json, records_in
from assistant.settings import SECRET_SETTINGS, Settings, SettingsError, load_settings
from tests.seed.helpers import (
    log_file_text, log_messages, read_lines, searchable_word, start_logging, text_files,
)

pytestmark = pytest.mark.seed


def test_seed_folder_has_the_layout_from_the_guide(seed_dir):
    report = check_seed(seed_dir)
    assert report["missing"] == [], f"missing from {seed_dir}: {report['missing']}"
    assert len(report["found"]) == len(SEED_LAYOUT)


# ---------- samples/text-snippets-mixed.txt: odd characters and long pasted text ----------

@pytest.fixture
def snippets(seed_dir):
    return read_lines(seed_dir / "samples" / "text-snippets-mixed.txt")


def test_every_snippet_round_trips_through_a_saved_note(snippets):
    for line in snippets:
        saved = json.dumps(Note(title="snippet", body=line).to_dict(), ensure_ascii=False)
        assert Note.from_dict(json.loads(saved)).body == clean_text(line), line


def test_every_snippet_survives_the_log_file(tmp_path, snippets):
    settings = start_logging(tmp_path)
    for line in snippets:
        logging.getLogger("assistant.seedtest").info(line)
    assert log_messages(settings) == [redact_text(line) for line in snippets]


def test_every_snippet_is_stored_and_found_by_search(store, snippets):
    not_found = []
    for number, line in enumerate(snippets, start=1):
        note = store.notes.create({"title": f"snippet {number}", "body": line})
        word = searchable_word(line)
        if word and note["id"] not in {hit["id"] for hit in store.search(word)}:
            not_found.append(f"line {number}: searched {word!r} in {line[:60]!r}")
    assert not_found == [], "\n".join(not_found)


def test_the_whole_snippet_file_pasted_as_one_long_message(store, seed_dir):
    pasted = (seed_dir / "samples" / "text-snippets-mixed.txt").read_text(encoding="utf-8-sig") * 20
    conversation = store.conversations.create({"title": "Long paste"})
    store.conversations.add_message(conversation["id"], "user", pasted)
    [message] = store.conversations.messages(conversation["id"])
    assert message["content"] == clean_text(pasted)


def test_run_records_stay_small_even_for_a_long_paste(seed_dir, isolated_run):
    pasted = (seed_dir / "samples" / "text-snippets-mixed.txt").read_text(encoding="utf-8-sig") * 20
    observability.record("seed.paste", text=pasted)
    entry = observability.read_events(isolated_run.run_dir)[-1]
    assert len(entry["details"]["text"]) < 400


# ---------- secret-looking values (Tomas must not stumble on Meera's keys) ----------

def _secret_lines(seed_dir):
    found = []
    for path in text_files(seed_dir):
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
        except OSError:
            continue
        for line in lines:
            values = [m.group(2) for m in NAMED_SECRET.finditer(line)]
            values += [m.group(0) for pattern in SECRET_PATTERNS for m in pattern.finditer(line)]
            if values:
                found.append((path.relative_to(seed_dir).as_posix(), line, values))
    return found


def test_secret_looking_values_in_the_seed_never_reach_logs_or_run_records(tmp_path, seed_dir, isolated_run):
    candidates = _secret_lines(seed_dir)
    if not candidates:
        pytest.skip("no secret-looking values found in the seed files")
    settings = start_logging(tmp_path)
    for source, line, _ in candidates:
        logging.getLogger("assistant.seedtest").warning("from %s: %s", source, line)
        observability.record("seed.secret_line", source=source, line=line)

    written = log_file_text(settings) + isolated_run.events_file.read_text(encoding="utf-8")
    leaked = [f"{source}: {value}" for source, _, values in candidates for value in values if value in written]
    assert leaked == [], "secret-looking values reached logs/run records:\n" + "\n".join(leaked)


# ---------- profile/: settings profiles and the user's time zone ----------

def _as_setting_name(key: str) -> str:
    return str(key).strip().lower().replace("-", "_").replace(" ", "_")


def test_each_settings_profile_loads_or_fails_with_a_clear_message(tmp_path, seed_dir):
    data = read_json(seed_dir / "profile" / "settings-profiles.json")
    profiles = records_in(data, ("profiles", "settings_profiles", "items"))
    checked, keys_seen, unclear = 0, set(), []
    for index, profile in enumerate(profiles):
        values = profile.get("settings") if isinstance(profile.get("settings"), dict) else profile
        keys_seen |= {str(k) for k in values}
        ours = {_as_setting_name(k): v for k, v in values.items()
                if _as_setting_name(k) in Settings.model_fields and _as_setting_name(k) not in SECRET_SETTINGS}
        if not ours:
            continue
        checked += 1
        name = profile.get("name") or profile.get("id") or index
        try:
            load_settings(tmp_path / "none.toml", tmp_path / "none.env", overrides=ours)
        except SettingsError as error:
            if not any(setting in str(error) for setting in ours):
                unclear.append(f"profile {name}: error does not name the setting: {error}")
    if checked == 0:
        pytest.skip(f"no profile uses a setting name this app knows; keys seen: {sorted(keys_seen)}")
    assert unclear == [], "\n".join(unclear)


def _find_timezones(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            if any(word in str(key).lower() for word in ("timezone", "time_zone")) or str(key).lower() == "tz":
                yield inner
            else:
                yield from _find_timezones(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _find_timezones(inner)


def test_profile_time_zone_is_one_the_app_accepts(seed_dir):
    zones = [z for z in _find_timezones(read_json(seed_dir / "profile" / "profile.json")) if isinstance(z, str)]
    if not zones:
        pytest.skip("profile.json has no time zone field")
    for zone in zones:
        ZoneInfo(zone)
        assert Settings(timezone=zone).timezone == zone


# ---------- models that change over time: a day-one note still opens ----------

def test_seed_notes_saved_in_the_first_release_shape_still_open(seed_dir):
    records = records_in(read_json(seed_dir / "notes" / "notes.json"), ("notes", "items"))
    upgraded = 0
    for record in records:
        values = note_values(record)
        if values is None:
            continue
        release_one_shape = {"schema_version": 1, "title": values["title"], "text": values["body"]}
        note = Note.from_dict(release_one_shape)
        assert note.body == clean_text(values["body"])
        upgraded += 1
    assert upgraded > 0, "no notes could be read from notes/notes.json"
