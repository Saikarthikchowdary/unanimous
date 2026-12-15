"""The access boundary: nothing outside the named workspaces, and no hint that it exists."""

import os
import sys

import pytest

from assistant.boundary import Boundary, is_inside
from assistant.services.errors import InvalidInput, NotFound


@pytest.fixture
def world(tmp_path):
    """A small copy of the seed's files/ layout: an allowed workspace and its neighbours."""
    files = tmp_path / "files"
    for folder in ("workspace/drafts", "workspace/scratch", "workspace/trip", "workspace-old/projects",
                   "accountant", "journal"):
        (files / folder).mkdir(parents=True)
    (files / "workspace/drafts/report FINAL FINAL.md").write_text("draft", encoding="utf-8")
    (files / "workspace/trip/café-reservation.txt").write_text("table for 2", encoding="utf-8")
    (files / "workspace/trip/केरल सूची.txt").write_text("list", encoding="utf-8")
    (files / "workspace/scratch/.hidden-settings").write_text("api_key=abc", encoding="utf-8")
    (files / "workspace-old/old-contacts.csv").write_text("name", encoding="utf-8")
    (files / "accountant/tax.csv").write_text("secret numbers", encoding="utf-8")
    (files / "journal/2026-02-journal.md").write_text("dear diary", encoding="utf-8")
    return files, Boundary({"work": files / "workspace"})


def test_files_inside_are_found_including_unusual_names(world):
    files, boundary = world
    assert boundary.resolve("work", "trip/café-reservation.txt").read_text(encoding="utf-8") == "table for 2"
    assert boundary.resolve("work", "trip/केरल सूची.txt").exists()
    assert boundary.resolve("work", "drafts\\report FINAL FINAL.md").exists()        # Windows separators ok


@pytest.mark.parametrize("path", [
    "../accountant/tax.csv", "drafts/../../journal/2026-02-journal.md", "..",
    "/etc/passwd", "C:/Windows/win.ini", "C:\\Users", "\\\\server\\share\\x", "trip/x.txt:stream", "CON",
    "a\x00b",
])
def test_paths_refused_by_their_text(world, path):
    with pytest.raises(InvalidInput):
        world[1].resolve("work", path)


def test_absolute_path_to_a_real_outside_file_is_refused(world):
    files, boundary = world
    with pytest.raises(InvalidInput):
        boundary.resolve("work", str(files / "accountant" / "tax.csv"))


def test_neighbour_with_a_similar_name_is_outside():
    assert not is_inside(os.path.join("x", "workspace-old", "a.txt"), os.path.join("x", "workspace"))
    assert is_inside(os.path.join("x", "workspace", "a.txt"), os.path.join("x", "workspace"))


def test_hidden_missing_and_outside_get_the_same_answer(world):
    boundary = world[1]
    answers = []
    for path in ("scratch/.hidden-settings", "scratch/no-such-file.txt", "no-folder/x.txt"):
        with pytest.raises(NotFound) as info:
            boundary.resolve("work", path)
        answers.append(type(info.value))
    assert set(answers) == {NotFound}


def test_listing_hides_hidden_entries_and_sorts_any_script(world):
    boundary = world[1]
    assert [e["name"] for e in boundary.list_dir("work")] == ["drafts", "scratch", "trip"]
    assert boundary.list_dir("work", "scratch") == []                                  # only a hidden file
    names = [e["name"] for e in boundary.list_dir("work", "trip")]
    assert names == sorted(names, key=str.casefold) and len(names) == 2


def test_link_from_inside_to_outside_is_invisible(world):
    files, boundary = world
    link = files / "workspace" / "shortcut"
    _link_folder(link, files / "accountant")
    assert "shortcut" not in [e["name"] for e in boundary.list_dir("work")]
    with pytest.raises(NotFound):
        boundary.resolve("work", "shortcut/tax.csv")


def _link_folder(link, target):
    """A folder link. Windows lets only admins (or Developer Mode) make symbolic links, but any
    user can make a *junction*, which leads elsewhere just the same - so test with that instead."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi                                    # part of Python on Windows
        _winapi.CreateJunction(str(target), str(link))


def test_unknown_or_missing_workspace(world, tmp_path):
    with pytest.raises(NotFound):
        world[1].resolve("journal", "2026-02-journal.md")                  # not a configured workspace
    with pytest.raises(NotFound, match="not available"):
        Boundary({"gone": tmp_path / "nowhere"}).resolve("gone", "")
