"""Uploads that survive a flaky connection, and a content check before a file enters a workspace.

How a client sends a file (also in docs/m4-design.md):

    POST /api/v2/uploads  {"filename", "size", "workspace", "folder", "sha256"?, "action"?}
         -> {"id", "received": 0, "max_chunk_bytes", ...}       (type and size refused here already)
    PUT  /api/v2/uploads/{id}   Content-Range: bytes 0-1048575/5000000   <the bytes>
         -> {"received": 1048576, "next_offset": 1048576, ...}
    ... connection drops ...
    GET  /api/v2/uploads/{id}   -> {"received": 1048576}          (the server says where to go on)
    PUT  /api/v2/uploads/{id}   Content-Range: bytes 1048576-.../5000000
    ... last piece arrives -> status "checking": a background job checks the content ...
    GET  /api/v2/uploads/{id}   -> {"status": "stored", "stored_path": "report.pdf"}
                                or {"status": "rejected", "reason": "damaged or not a PDF ..."}

Rules:
* Pieces are written at their exact offset. A piece we already have is accepted again and changes
  nothing (a retry after a lost answer). A piece that overlaps the end is trimmed. A piece that
  leaves a hole is refused (409) with the offset to continue from.
* The bytes wait in <data_dir>/uploads/<id>.part, OUTSIDE every workspace, until the check passes.
  The progress is in the database, so an upload resumes after the app restarts too.
* The check (assistant/filecheck.py) reads the content, not the name. Refused files are deleted.
* A checked file is moved into its workspace folder and NEVER replaces a file there: if the name
  is taken it becomes "name (2).ext". The move is atomic: the file appears complete or not at all.
* Unfinished uploads expire after upload_expiry_hours (the nightly clean-up removes them).
* action "import_calendar": after a .ics file is stored, an import job is started for it.
"""

import hashlib
import os
import shutil
import threading
import uuid
from datetime import timedelta
from pathlib import Path, PurePath

from assistant import filecheck, observability
from assistant.services.errors import Conflict, InvalidInput, NotFound
from assistant.storage import NotFoundError

ACTIONS = ("store", "import_calendar")
ACTIVE = ("receiving", "checking")
MB = 1024 * 1024


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(MB), b""):
            digest.update(block)
    return digest.hexdigest()


def _place(temp: Path, folder: Path, filename: str) -> Path:
    """Move temp into folder under filename, or "name (2).ext" ... if taken. Never overwrites."""
    stem, suffix = PurePath(filename).stem, PurePath(filename).suffix
    for number in range(1, 1000):
        target = folder / (filename if number == 1 else f"{stem} ({number}){suffix}")
        try:
            if os.name == "nt":
                os.rename(temp, target)              # Windows: refuses if target exists - never overwrites
            else:
                os.link(temp, target)                # POSIX: link refuses if target exists
                temp.unlink()
            return target
        except FileExistsError:
            continue
    raise InvalidInput(f"too many files named like {filename!r} in that folder")


class UploadService:
    def __init__(self, store, boundary, jobs, clock, settings_provider, folder: Path):
        self.store = store
        self.boundary = boundary
        self.jobs = jobs
        self.clock = clock
        self.settings = settings_provider
        self.folder = Path(folder)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    def _lock(self, upload_id: str) -> threading.Lock:
        with self._locks_lock:
            return self._locks.setdefault(upload_id, threading.Lock())

    def part_path(self, upload_id: str) -> Path:
        return self.folder / f"{upload_id}.part"

    def max_chunk_bytes(self) -> int:
        return self.settings().max_request_kb * 1024

    def describe(self, upload: dict) -> dict:
        remaining = upload["size"] - upload["received"]
        return {**upload, "next_offset": upload["received"] if upload["status"] == "receiving" else None,
                "remaining": remaining, "max_chunk_bytes": self.max_chunk_bytes()}

    def get(self, upload_id: str) -> dict:
        try:
            return self.describe(self.store.uploads.get(upload_id))
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None

    def list_items(self, active_only: bool = False, limit: int = 50) -> list[dict]:
        return [self.describe(u) for u in self.store.uploads.list_items(ACTIVE if active_only else None, limit)]

    # ---------------- starting ----------------

    def start(self, filename: str, size: int, workspace: str, folder: str = "", sha256: str | None = None,
              action: str = "store") -> dict:
        """Refuse what can be refused before a single byte is sent: name, type, size, destination."""
        name = (filename or "").strip()
        if not name or name != PurePath(name.replace("\\", "/")).name or name.startswith("."):
            raise InvalidInput("filename must be a plain file name (no folders, not hidden)")
        self.boundary.check_text(name)
        problem = filecheck.extension_problem(name)
        if problem:
            observability.record("upload.refused", filename_type=PurePath(name).suffix.lower(), reason=problem)
            raise InvalidInput(problem)
        limit = self.settings().max_upload_mb * MB
        if size < 0 or size > limit:
            raise InvalidInput(f"size must be 0-{limit} bytes (max_upload_mb = {limit // MB})")
        if action not in ACTIONS:
            raise InvalidInput(f"action must be one of {list(ACTIONS)}")
        if action == "import_calendar" and PurePath(name).suffix.lower() != ".ics":
            raise InvalidInput("import_calendar needs a .ics file")
        if sha256 is not None and (len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256.lower())):
            raise InvalidInput("sha256 must be 64 hexadecimal characters")
        target = self.boundary.resolve(workspace, folder)
        if not target.is_dir():
            raise InvalidInput(f"{folder!r} is a file, not a folder")
        now = self.clock.now()
        upload = self.store.uploads.create({
            "id": uuid.uuid4().hex, "filename": name, "size": size, "sha256": sha256 and sha256.lower(),
            "workspace": workspace, "folder": self.boundary.relative(workspace, target) if folder else "",
            "action": action, "status": "receiving", "notes": [],
            "expires_at": now + timedelta(hours=self.settings().upload_expiry_hours)}, now)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.part_path(upload["id"]).write_bytes(b"")
        observability.record("upload.started", upload_id=upload["id"], size=size, action=action,
                             filename_type=PurePath(name).suffix.lower())
        self.jobs.hub.publish("upload", upload["id"], "started", {"filename": name, "size": size})
        if size == 0:                                   # nothing to send: check it now (it will be refused)
            upload = self._complete(upload)
        return self.describe(upload)

    # ---------------- receiving pieces ----------------

    def receive(self, upload_id: str, start: int, end: int, total: int, data: bytes) -> dict:
        """One piece: bytes start..end (inclusive) of a file of `total` bytes."""
        if len(data) != end - start + 1:
            raise InvalidInput(f"Content-Range says {end - start + 1} bytes but {len(data)} arrived")
        with self._lock(upload_id):
            upload = self.get(upload_id)
            if total != upload["size"]:
                raise InvalidInput(f"this upload is {upload['size']} bytes, not {total}")
            received = upload["received"]
            if upload["status"] != "receiving":
                if end < received:                     # a late retry of a piece of a finished upload
                    return upload
                raise Conflict(f"this upload is {upload['status']}; it takes no more data",
                               status=upload["status"])
            part = self.part_path(upload_id)
            on_disk = part.stat().st_size if part.exists() else 0
            if on_disk < received:                     # the temp file lost data (disk problem): go back
                self.store.uploads.advance(upload_id, received, on_disk, self.clock.now())
                received = on_disk
            if end < received:
                observability.record("upload.duplicate_piece", upload_id=upload_id, start=start, end=end)
                return self.get(upload_id)
            if start > received:
                raise Conflict(f"a piece is missing: continue from byte {received}", resume_from=received)
            new = data[received - start:]
            with part.open("r+b" if part.exists() else "wb") as file:
                file.seek(received)
                file.write(new)
                file.flush()
                os.fsync(file.fileno())                # on disk before we say we have it
            self.store.uploads.advance(upload_id, received, end + 1, self.clock.now())
            observability.record("upload.piece", upload_id=upload_id, offset=received, bytes=len(new))
            upload = self.store.uploads.get(upload_id)
            self.jobs.hub.publish("upload", upload_id, "progress", {"received": upload["received"],
                                                                    "size": upload["size"]})
            if upload["received"] == upload["size"]:
                upload = self._complete(upload)
            return self.describe(upload)

    def _complete(self, upload: dict) -> dict:
        # "checking" FIRST, then the job: a free worker may start the check the moment it is queued.
        self.store.uploads.set(upload["id"], self.clock.now(), status="checking")
        job, _ = self.jobs.enqueue("upload.check", {"upload_id": upload["id"]}, dedupe_key=f"upload:{upload['id']}")
        upload = self.store.uploads.set(upload["id"], self.clock.now(), job_id=job["id"])
        observability.record("upload.received", upload_id=upload["id"], size=upload["size"], job_id=job["id"])
        self.jobs.hub.publish("upload", upload["id"], "checking", {"job_id": job["id"]})
        return upload

    # ---------------- the content check (runs as job upload.check) ----------------

    def check(self, upload_id: str, ctx=None) -> dict:
        upload = self.store.uploads.get(upload_id)
        if upload["status"] != "checking":             # done before, cancelled, or expired
            return {"status": upload["status"], "already_done": True}
        part = self.part_path(upload_id)
        if not part.exists():
            return self._reject(upload, "missing", "the uploaded data is gone (removed or expired)")
        with part.open("r+b") as file:                 # a restart can leave extra bytes after the end
            file.truncate(upload["size"])
        digest = _sha256(part)
        if upload["sha256"] and digest != upload["sha256"]:
            return self._reject(upload, "damaged", "the file arrived damaged (its sha256 is different)")
        with observability.track("upload.check", upload_id=upload_id) as extra:
            result = filecheck.check_file(part, upload["filename"])
            extra.update(accepted=result.accepted, detected=result.detected)
        if not result.accepted:
            return self._reject(upload, result.detected, result.reason)
        if ctx is not None:
            ctx.stop_if_cancelled({"status": "cancelled"})
        if self.store.uploads.get(upload_id)["status"] != "checking":     # cancelled while being checked
            return {"status": "cancelled"}
        try:
            folder = self.boundary.resolve(upload["workspace"], upload["folder"])
        except (NotFound, InvalidInput) as exc:
            return self._reject(upload, result.detected, f"the destination is gone: {exc.message}")
        temp = folder / f".upload-{upload_id}.tmp"     # hidden, so nobody sees half a file
        shutil.copyfile(part, temp)
        try:
            target = _place(temp, folder, upload["filename"])
        finally:
            temp.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
        now = self.clock.now()
        stored_path = self.boundary.relative(upload["workspace"], target)
        upload = self.store.uploads.set(upload_id, now, status="stored", detected=result.detected,
                                        notes=result.notes, stored_path=stored_path, sha256=digest)
        renamed = target.name != upload["filename"]
        message = f"{upload['filename']} is in {upload['workspace']}/{stored_path}"
        if renamed:
            message += " (a file with that name was already there, so it was not replaced)"
        self.store.notifications.add("upload", f"File saved: {upload['filename']}",
                                     "\n".join([message, *result.notes]),
                                     {"upload_id": upload_id, "stored_path": stored_path, "notes": result.notes},
                                     now=now, job_id=ctx.id if ctx else None)
        follow_up = None
        if upload["action"] == "import_calendar":
            job, _ = self.jobs.enqueue("import.calendar", {"workspace": upload["workspace"], "path": stored_path,
                                                           "upload_id": upload_id},
                                       dedupe_key=f"import:{upload_id}")
            follow_up = job["id"]
        self.jobs.hub.publish("upload", upload_id, "stored", {"stored_path": stored_path, "notes": result.notes,
                                                              "import_job_id": follow_up})
        return {"status": "stored", "stored_path": stored_path, "detected": result.detected, "notes": result.notes,
                "import_job_id": follow_up}

    def _reject(self, upload: dict, detected: str, reason: str) -> dict:
        self.part_path(upload["id"]).unlink(missing_ok=True)
        now = self.clock.now()
        self.store.uploads.set(upload["id"], now, status="rejected", detected=detected, reason=reason)
        observability.record("upload.rejected", "error", upload_id=upload["id"], detected=detected, reason=reason)
        self.store.notifications.add("upload", f"File refused: {upload['filename']}", reason,
                                     {"upload_id": upload["id"], "detected": detected}, now=now)
        self.jobs.hub.publish("upload", upload["id"], "rejected", {"reason": reason})
        return {"status": "rejected", "detected": detected, "reason": reason}

    # ---------------- stopping ----------------

    def cancel(self, upload_id: str) -> dict:
        with self._lock(upload_id):
            upload = self.get(upload_id)
            if upload["status"] not in ACTIVE:
                raise InvalidInput(f"this upload is already {upload['status']}")
            if upload["status"] == "checking" and upload["job_id"]:
                try:
                    self.jobs.cancel(upload["job_id"])
                except (InvalidInput, NotFound):
                    pass                                   # the check just finished
            self.part_path(upload_id).unlink(missing_ok=True)
            upload = self.store.uploads.set(upload_id, self.clock.now(), status="cancelled")
        observability.record("upload.cancelled", upload_id=upload_id, received=upload["received"])
        self.jobs.hub.publish("upload", upload_id, "cancelled")
        return self.describe(upload)

    def expire(self, now) -> int:
        """Unfinished uploads past their time: data deleted, marked expired. Returns how many."""
        expired = 0
        for upload in self.store.uploads.expired(now):
            self.part_path(upload["id"]).unlink(missing_ok=True)
            self.store.uploads.set(upload["id"], now, status="expired")
            self.jobs.hub.publish("upload", upload["id"], "expired")
            expired += 1
        if expired:
            observability.record("upload.expired", count=expired)
        return expired
