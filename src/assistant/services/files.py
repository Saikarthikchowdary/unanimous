"""Files inside the user's workspaces: list, read and write text files. Nothing outside.

Every path goes through assistant.boundary (see the rules there). On top of that:
* Reading gives the text and an ETag (a fingerprint of the content).
* Overwriting an existing file needs the ETag the caller read (If-Match), so a stale copy never
  silently replaces newer content. Creating a new file needs no ETag; "create only" (If-None-Match: *)
  refuses if the file appeared in the meantime.
* Writes are atomic: the new content goes to a temporary file that then replaces the old one,
  so a crash never leaves half a file.
* M3 offers list/read/write only. Deleting and moving files come with M8's dry-run and approvals.
"""

import hashlib
import os
import tempfile
from datetime import UTC, datetime

from assistant import observability
from assistant.boundary import Boundary
from assistant.services.errors import InvalidInput, PreconditionFailed, PreconditionRequired

MAX_READ_BYTES = 5 * 1024 * 1024


def etag_of(data: bytes) -> str:
    return '"sha256-' + hashlib.sha256(data).hexdigest()[:32] + '"'


class FileService:
    def __init__(self, boundary: Boundary, max_read_bytes: int = MAX_READ_BYTES):
        self.boundary = boundary
        self.max_read_bytes = max_read_bytes

    def workspaces(self) -> list[dict]:
        return self.boundary.describe()

    def list_folder(self, workspace: str, path: str = "") -> list[dict]:
        with observability.track("files.list", workspace=workspace):
            return self.boundary.list_dir(workspace, path)

    def read(self, workspace: str, path: str) -> dict:
        with observability.track("files.read", workspace=workspace):
            target = self.boundary.resolve(workspace, path)
            if target.is_dir():
                raise InvalidInput(f"{path!r} is a folder; list it instead")
            size = target.stat().st_size
            if size > self.max_read_bytes:
                raise InvalidInput(f"{path!r} is too large to read here ({size} bytes, limit {self.max_read_bytes})")
            data = target.read_bytes()
            self.boundary.note_read("files", workspace, path)
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise InvalidInput(f"{path!r} is not a UTF-8 text file") from None
            return {"workspace": workspace, "path": self.boundary.relative(workspace, target), "content": text,
                    "etag": etag_of(data), "size": size,
                    "modified_at": datetime.fromtimestamp(target.stat().st_mtime, UTC).isoformat()}

    def write(self, workspace: str, path: str, content: str, if_match: str | None = None,
              create_only: bool = False) -> dict:
        with observability.track("files.write", workspace=workspace) as extra:
            target = self.boundary.resolve(workspace, path, must_exist=False)
            if target.is_dir():
                raise InvalidInput(f"{path!r} is a folder")
            if target.exists():
                if create_only:
                    raise PreconditionFailed(f"{path!r} already exists")
                if if_match is None:
                    raise PreconditionRequired(f"{path!r} exists: send the ETag you read (If-Match) to replace it")
                if if_match != "*" and if_match != etag_of(target.read_bytes()):
                    raise PreconditionFailed(f"{path!r} changed since you read it; read it again")
            data = content.encode("utf-8")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Write next to the target, then swap: readers see the old or the new file, never half.
            handle, temp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=".part")
            try:
                with os.fdopen(handle, "wb") as temp:
                    temp.write(data)
                    temp.flush()
                    os.fsync(temp.fileno())
                os.replace(temp_name, target)
            except BaseException:
                if os.path.exists(temp_name):
                    os.remove(temp_name)
                raise
            extra["bytes"] = len(data)
            return {"workspace": workspace, "path": self.boundary.relative(workspace, target),
                    "etag": etag_of(data), "size": len(data)}
