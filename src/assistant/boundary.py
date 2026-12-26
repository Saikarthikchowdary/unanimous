"""The access boundary: the folders (workspaces) the assistant may touch. Nothing else.

The user names workspaces in config.toml:

    [workspaces]
    work = 'C:\\Users\\meera\\files\\workspace'

EVERY file operation in the project goes through Boundary.resolve() or Boundary.list_dir().
The rules (also in docs/m3-design.md):

1. Callers name a workspace and a path RELATIVE to it. Absolute paths, drive letters, "..",
   NUL characters, ":" (Windows streams) and device names (CON, NUL...) are refused - this
   check looks only at the text, so the answer never depends on what exists on disk.
2. The real location is worked out (symlinks and junctions followed) and must still be inside
   the workspace. "workspace-old" is NOT inside "workspace", even though the name starts the same.
3. Anything outside, anything hidden (a name starting with "."), and anything that does not exist
   gets the SAME answer: "not found in this workspace". The question is not only "may I read it?"
   but "was I ever allowed to know it exists?", so the error must not tell those cases apart.
4. Listing a folder never shows hidden entries or links that lead outside.
"""

import os
import re
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath

from assistant.services.errors import InvalidInput, NotFound

_DEVICE_NAMES = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)


def _normcase(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def is_inside(path: Path, root: Path) -> bool:
    """True if path is root itself or somewhere below it (compares whole folder names)."""
    path_text, root_text = _normcase(path), _normcase(root)
    try:
        return os.path.commonpath([path_text, root_text]) == root_text
    except ValueError:                       # different drives on Windows
        return False


def is_hidden(name: str) -> bool:
    return name.startswith(".")


class Boundary:
    def __init__(self, workspaces: dict[str, Path]):
        self.on_refused = None            # UI M8: told when a path tries to leave its folder (audit, alerts)
        self.on_read = None               # UI M8: told when a file is read (counted for the file-access alert)
        self.replace(workspaces)

    def replace(self, workspaces: dict[str, Path]) -> None:
        """Use a new set of allowed folders (UI M3: the Files screen adds and removes them). Every service
        shares this one object, so the change applies everywhere at once."""
        self._roots = {name: Path(folder).expanduser().resolve() for name, folder in workspaces.items()}

    def names(self) -> list[str]:
        return sorted(self._roots)

    def describe(self) -> list[dict]:
        return [{"name": name, "available": root.is_dir(), "path": str(root)}
                for name, root in sorted(self._roots.items())]

    def locate(self, absolute: str) -> dict:
        """Which allowed folder holds this absolute path, judged by its text only (nothing outside the
        allowed folders is ever looked at on disk). The browser then opens it through resolve(), which
        does the real checks. {"inside": False} when no allowed folder holds it."""
        text = os.path.normpath(os.path.expanduser(absolute.strip().strip('"')))
        if "\x00" in text or not os.path.isabs(text):
            return {"inside": False}
        best = None
        for name, root in self._roots.items():
            if is_inside(Path(text), root) and (best is None or len(str(root)) > len(str(self._roots[best]))):
                best = name
        if best is None:
            return {"inside": False}
        relative = os.path.relpath(text, self._roots[best]).replace("\\", "/")
        relative = "" if relative == "." else relative
        if any(part == ".." or is_hidden(part) for part in relative.split("/") if part):
            return {"inside": False}
        return {"inside": True, "workspace": best, "path": relative}

    def root(self, workspace: str) -> Path:
        root = self._roots.get(workspace)
        if root is None:
            raise NotFound(f"no workspace named {workspace!r}", workspace=workspace)
        if not root.is_dir():
            raise NotFound(f"workspace {workspace!r} is not available (its folder is missing)", workspace=workspace)
        return root

    @staticmethod
    def check_text(relative: str) -> list[str]:
        """Rule 1: refuse paths by their text alone. Returns the path's parts."""
        if not isinstance(relative, str):
            raise InvalidInput("path must be text")
        if "\x00" in relative:
            raise InvalidInput("path contains a NUL character")
        text = relative.replace("\\", "/").strip()
        if PurePosixPath(text).is_absolute() or PureWindowsPath(text).drive or PureWindowsPath(text).is_absolute():
            raise InvalidInput("use a path relative to the workspace, not an absolute path")
        parts = [part for part in text.split("/") if part not in ("", ".")]
        for part in parts:
            if part == "..":
                raise InvalidInput("'..' is not allowed in paths")
            if ":" in part:
                raise InvalidInput("':' is not allowed in path names")
            if _DEVICE_NAMES.match(part):
                raise InvalidInput(f"{part!r} is a reserved device name")
        return parts

    def resolve(self, workspace: str, relative: str = "", must_exist: bool = True) -> Path:
        """The real path for (workspace, relative path), or NotFound / InvalidInput."""
        parts = self.check_text(relative)
        root = self.root(workspace)
        not_found = NotFound(f"{'/'.join(parts) or '.'!r} not found in workspace {workspace!r}",
                             workspace=workspace)
        if any(is_hidden(part) for part in parts):
            raise not_found                                       # rule 3: hidden == not there
        target = root.joinpath(*parts).resolve()                  # follows symlinks / junctions
        if not is_inside(target, root):
            if self.on_refused is not None:
                self.on_refused(workspace, "/".join(parts))
            raise not_found                                       # rule 2 + 3
        if any(is_hidden(part) for part in target.relative_to(root).parts):
            raise not_found                                       # a link that leads to a hidden item
        if must_exist and not target.exists():
            raise not_found
        return target

    def note_read(self, actor: str, workspace: str, relative: str) -> None:
        if self.on_read is not None:
            self.on_read(actor, f"{workspace}/{relative}")

    def relative(self, workspace: str, path: Path) -> str:
        return path.relative_to(self.root(workspace)).as_posix()

    def list_dir(self, workspace: str, relative: str = "") -> list[dict]:
        folder = self.resolve(workspace, relative)
        root = self.root(workspace)
        if not folder.is_dir():
            raise InvalidInput(f"{relative!r} is a file, not a folder")
        entries = []
        for child in folder.iterdir():
            if is_hidden(child.name):
                continue                                          # rule 4
            real = child.resolve()
            if not is_inside(real, root):
                continue                                          # link leading outside: invisible
            try:
                info = child.stat()
            except OSError:
                continue
            entries.append({
                "name": child.name,
                "path": child.relative_to(root).as_posix(),
                "type": "folder" if child.is_dir() else "file",
                "size": None if child.is_dir() else info.st_size,
                "modified_at": datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
            })
        # Folders first, then names in a stable, case-insensitive order that works for any script.
        return sorted(entries, key=lambda e: (e["type"] != "folder", e["name"].casefold(), e["name"]))
