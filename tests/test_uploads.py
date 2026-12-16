"""M4: uploads that resume after an interruption, a content check that reads the bytes (not the
name), and files that never replace what is already in the workspace."""

import hashlib
import io
import os
import zipfile
from datetime import timedelta

import pytest

from assistant.clock import FakeClock
from assistant.filecheck import check_file
from assistant.services.container import build_services
from tests.m4_helpers import V2, ist

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 64


def office_file(folder="word/", extra=None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(folder + "document.xml", "<doc>hello</doc>")
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture
def up(make_api):
    clock = FakeClock(ist(2026, 3, 6, 10, 0))
    api = make_api(clock=clock, max_request_kb=4)                 # small pieces: 4 KB
    api.clock = clock
    return api


def start(api, name, data, **extra):
    body = {"filename": name, "size": len(data), "workspace": "work", **extra}
    response = api.client.post(f"{V2}/uploads", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def put(api, upload_id, data, first, last=None):
    last = len(data) - 1 if last is None else last
    return api.client.put(f"{V2}/uploads/{upload_id}", content=data[first:last + 1],
                          headers={"Content-Range": f"bytes {first}-{last}/{len(data)}"})


def send_all(api, upload, data, piece=4096):
    offset = upload["received"]
    while offset < len(data):
        response = put(api, upload["id"], data, offset, min(len(data), offset + piece) - 1)
        assert response.status_code == 200, response.text
        offset = response.json()["received"]
    api.services.jobs.run_due()
    return api.client.get(f"{V2}/uploads/{upload['id']}").json()


# ---------------- resuming ----------------

def test_a_large_file_on_a_flaky_connection_arrives_byte_for_byte(up):
    data = os.urandom(3000) + PDF + os.urandom(20_000) + b"\n%%EOF\n"
    data = PDF[:9] + data                                          # starts like a PDF, ends like one
    upload = start(up, "board-pack.pdf", data, sha256=hashlib.sha256(data).hexdigest())
    assert upload["max_chunk_bytes"] == 4096 and upload["next_offset"] == 0

    assert put(up, upload["id"], data, 0, 4095).status_code == 200
    # the connection drops; the client is not sure what arrived and jumps ahead by mistake
    gap = put(up, upload["id"], data, 8192, 12287)
    assert gap.status_code == 409 and gap.json()["error"]["details"]["resume_from"] == 4096
    # it asks where to go on
    assert up.client.get(f"{V2}/uploads/{upload['id']}").json()["next_offset"] == 4096
    # it re-sends a piece that already arrived (its answer was lost): accepted, nothing changes
    again = put(up, upload["id"], data, 0, 4095)
    assert again.status_code == 200 and again.json()["received"] == 4096
    # an overlapping piece: only the new part is written
    assert put(up, upload["id"], data, 2048, 6143).json()["received"] == 6144

    done = send_all(up, up.client.get(f"{V2}/uploads/{upload['id']}").json(), data)
    assert done["status"] == "stored" and done["stored_path"] == "board-pack.pdf"
    assert (up.workspace / "board-pack.pdf").read_bytes() == data
    assert not list(up.workspace.glob(".upload-*"))                 # no temporary file left behind


def test_an_upload_resumes_after_the_app_restarts(up, tmp_path):
    data = b"line of text\n" * 2000
    upload = start(up, "notes.txt", data)
    put(up, upload["id"], data, 0, 4095)
    settings = up.holder["settings"]
    restarted = build_services(settings, up.services.store, background_hooks=False, clock=up.clock,
                               settings_provider=lambda: settings)
    status = restarted.uploads.get(upload["id"])
    assert status["next_offset"] == 4096
    offset = status["received"]
    while offset < len(data):
        end = min(len(data), offset + 4096) - 1
        offset = restarted.uploads.receive(upload["id"], offset, end, len(data), data[offset:end + 1])["received"]
    restarted.jobs.run_due()
    assert (up.workspace / "notes.txt").read_bytes() == data


def test_a_damaged_transfer_is_caught_by_the_checksum(up):
    data = b"amount,date\n12,2026-03-01\n"
    upload = start(up, "money.csv", data, sha256=hashlib.sha256(b"something else").hexdigest())
    done = send_all(up, upload, data)
    assert done["status"] == "rejected" and "sha256" in done["reason"]
    assert not (up.workspace / "money.csv").exists()


# ---------------- what is refused, and when ----------------

def test_type_and_size_are_refused_before_any_byte_is_sent(up):
    for name in ("data.xyz", "setup.exe", "script.ps1", "no-extension"):
        response = up.client.post(f"{V2}/uploads", json={"filename": name, "size": 10, "workspace": "work"})
        assert response.status_code == 422, name
        assert "unsupported type" in response.json()["error"]["message"]
    too_big = up.client.post(f"{V2}/uploads", json={"filename": "big.csv", "size": 10 ** 12, "workspace": "work"})
    assert too_big.status_code == 422
    for name in ("../escape.txt", "sub/dir.txt", ".hidden.txt"):
        response = up.client.post(f"{V2}/uploads", json={"filename": name, "size": 1, "workspace": "work"})
        assert response.status_code == 422, name
    assert up.client.post(f"{V2}/uploads", json={"filename": "a.txt", "size": 1, "workspace": "elsewhere"}
                          ).status_code == 404


def test_a_piece_larger_than_the_limit_is_refused_unread(up):
    upload = start(up, "big.txt", b"x" * 10_000)
    response = put(up, upload["id"], b"x" * 10_000, 0, 9999)
    assert response.status_code == 413


@pytest.mark.parametrize("name, data, reason", [
    ("empty.txt", b"", "the file is empty"),
    ("blank.md", b"   \n\n", "the file is empty"),
    ("report.pdf", b"MZ\x90\x00" + b"\x00" * 100, "this is a program"),
    ("report.pdf", b"PK\x03\x04" + b"\x00" * 100, "damaged or not a PDF"),
    ("report.pdf", b"just some text pretending", "damaged or not a PDF"),
    ("report.pdf", b"%PDF-1.7\n1 0 obj\n", "damaged or incomplete PDF"),
    ("photo.png", b"<html>not an image</html>", "named .png"),
    ("notes.txt", b"#!/bin/sh\nrm -rf /\n", "this is a script"),
    ("notes.txt", b"hello\x00\x01\x02binary", "not readable text"),
    ("notes.txt", "café".encode("latin-1"), "not readable text"),
    ("data.json", b"{\"a\": 1,", "not valid JSON"),
    ("meeting.ics", b"BEGIN:VEVENT\nEND:VEVENT\n", "not a calendar file"),
    ("plan.docx", b"not a zip at all", "named .docx"),
    ("plan.docx", b"PK\x03\x04broken", "damaged .docx"),
    ("plan.docx", office_file("xl/"), "not a word document"),
    ("plan.docx", office_file(extra={"word/vbaProject.bin": b"macro"}), "contains macros"),
    ("plan.xlsx", office_file("xl/", extra={"xl/big.xml": b"0" * 3_000_000}), "zip bomb"),
])
def test_the_content_decides_not_the_name(tmp_path, name, data, reason):
    path = tmp_path / "upload.part"
    path.write_bytes(data)
    result = check_file(path, name)
    assert not result.accepted and reason in result.reason, result


@pytest.mark.parametrize("name, data, detected, note", [
    ("receipt.png", PNG, "png", "no OCR"),
    ("plan.docx", office_file(), "word", None),
    ("sheet.xlsx", office_file("xl/"), "excel", None),
    ("deck.pptx", office_file("ppt/"), "powerpoint", None),
    ("report.pdf", PDF, "pdf", None),
    ("notes.md", "Meera's notes – café, केरल".encode(), "markdown", None),
    ("rows.csv", b"a,b\n1,2\n3\n", "csv", "different numbers of columns"),
    ("page.html", b"<!DOCTYPE html><p>hi</p>", "html", None),
    ("cal.ics", b"BEGIN:VCALENDAR\nEND:VCALENDAR\n", "calendar", None),
])
def test_good_files_are_accepted_with_honest_notes(tmp_path, name, data, detected, note):
    path = tmp_path / "upload.part"
    path.write_bytes(data)
    result = check_file(path, name)
    assert result.accepted and result.detected == detected
    if note:
        assert any(note in n for n in result.notes)


def test_a_refused_file_never_reaches_the_workspace_and_the_user_is_told(up):
    upload = start(up, "invoice.pdf", b"MZ" + b"\x00" * 50)
    done = send_all(up, upload, b"MZ" + b"\x00" * 50)
    assert done["status"] == "rejected" and done["detected"] == "program"
    assert list(up.workspace.iterdir()) == []
    assert not up.services.uploads.part_path(upload["id"]).exists()
    [note] = up.client.get(f"{V2}/notifications", params={"kind": "upload"}).json()["items"]
    assert note["title"] == "File refused: invoice.pdf"


def test_an_empty_file_is_checked_at_once(up):
    upload = start(up, "empty.txt", b"")
    assert upload["status"] == "checking"
    up.services.jobs.run_due()
    done = up.client.get(f"{V2}/uploads/{upload['id']}").json()
    assert done["status"] == "rejected" and done["reason"] == "the file is empty"


# ---------------- arriving safely ----------------

def test_an_existing_file_is_never_replaced(up):
    (up.workspace / "agenda.md").write_text("mine - do not touch", encoding="utf-8")
    done = send_all(up, start(up, "agenda.md", b"# new agenda\n"), b"# new agenda\n")
    assert done["stored_path"] == "agenda (2).md"
    assert (up.workspace / "agenda.md").read_text(encoding="utf-8") == "mine - do not touch"
    assert (up.workspace / "agenda (2).md").read_bytes() == b"# new agenda\n"


def test_into_a_folder_of_the_workspace(up):
    (up.workspace / "inbox").mkdir()
    done = send_all(up, start(up, "poll.txt", b"Lunch: Thai or pizza?\n", folder="inbox"), b"Lunch: Thai or pizza?\n")
    assert done["stored_path"] == "inbox/poll.txt"
    response = up.client.post(f"{V2}/uploads", json={"filename": "a.txt", "size": 1, "workspace": "work",
                                                     "folder": "../.."})
    assert response.status_code == 422


def test_cancel_stops_an_upload_and_deletes_its_data(up):
    data = b"z" * 9000
    upload = start(up, "half.txt", data)
    put(up, upload["id"], data, 0, 4095)
    response = up.client.delete(f"{V2}/uploads/{upload['id']}")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert not up.services.uploads.part_path(upload["id"]).exists()
    assert put(up, upload["id"], data, 4096, 8191).status_code == 409
    assert up.client.delete(f"{V2}/uploads/{upload['id']}").status_code == 422


def test_unfinished_uploads_expire_in_the_nightly_clean_up(up):
    data = b"q" * 6000
    upload = start(up, "forgotten.txt", data)
    put(up, upload["id"], data, 0, 4095)
    up.clock.advance(hours=25)
    up.services.jobs.enqueue("maintenance.daily", {})
    up.services.jobs.run_due()
    assert up.client.get(f"{V2}/uploads/{upload['id']}").json()["status"] == "expired"
    assert not up.services.uploads.part_path(upload["id"]).exists()


def test_an_uploaded_calendar_can_be_imported_straight_away(up):
    ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:partner-1\r\nSUMMARY:Partner sync\r\n"
           "DTSTART:20260310T100000Z\r\nDTEND:20260310T103000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n").encode()
    upload = start(up, "partner.ics", ics, action="import_calendar")
    done = send_all(up, upload, ics)
    assert done["status"] == "stored"
    up.services.jobs.run_due()
    titles = [e["title"] for e in up.client.get(f"{V2}/events").json()["items"]]
    assert titles == ["Partner sync"]


def test_uploads_show_in_the_activity_view(up):
    data = b"w" * 5000
    upload = start(up, "slow.txt", data)
    put(up, upload["id"], data, 0, 4095)
    activity = up.client.get(f"{V2}/activity").json()
    [shown] = activity["uploads"]
    assert shown["id"] == upload["id"] and shown["received"] == 4096 and shown["remaining"] == 904
    assert timedelta(hours=24) == timedelta(hours=up.holder["settings"].upload_expiry_hours)
