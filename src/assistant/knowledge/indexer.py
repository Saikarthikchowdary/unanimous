"""Index one source (a folder inside a workspace): only what changed, safe to stop at any moment.

One run:
 1. LIST the folder through the M3 boundary: hidden files, links leading outside, and anything the
    user excluded are never even opened.
 2. MOVED files: a new path whose bytes equal a vanished document's -> only the path is updated.
 3. REMOVED files (and newly excluded ones) -> their document and passages are deleted.
 4. For every file, in name order:
      unchanged (same size and change time, same settings)  -> skipped, not read
      time changed, bytes the same                           -> time noted, not re-read
      same bytes as another document (a copy)                -> listed as a copy, counted once
      too big / empty / scanned / unreadable / unsupported   -> listed with the reason
      otherwise -> read, cut into passages, vectors made, saved in ONE transaction
    After reading, the file is checked again: if it changed WHILE being read it is read again at
    the end (and left for the next run if it keeps changing) - never stored half old, half new.
 5. New passages are compared with other documents for possible contradictions.

Crash safety: each document is one transaction (storage/knowledge.py) and the job remembers the
last finished file (checkpoint). After a crash or restart the job resumes after that file, and
because step 4 skips what is already done, running it again can never duplicate anything.
"""

import fnmatch
import hashlib
import os
import time
from pathlib import Path, PurePosixPath

from assistant import observability
from assistant.knowledge import conflicts as conflict_finder
from assistant.knowledge.chunking import chunk_sections, version_of
from assistant.knowledge.parsers import ParseProblem, kind_of, parse
from assistant.services.errors import ServiceError
from assistant.storage.knowledge import vector_bytes

PROBLEM_STATUSES = ("empty", "scanned", "unreadable", "unsupported", "too_big", "changing")


class NullContext:
    """Used when indexing runs outside a job (never in the app itself; kept for scripts)."""

    checkpoint: dict = {}

    def progress(self, *args, **kwargs):
        pass

    def stop_if_cancelled(self, result=None):
        pass

    def save_checkpoint(self, checkpoint):
        self.checkpoint = checkpoint


def excluded(relative: str, patterns: list[str]) -> bool:
    """relative: the path inside the source, with '/'. A pattern without wildcards is a file or a
    whole folder ('accountant' or 'accountant/'); with wildcards it is matched against the path and
    the file name ('*.bak', 'drafts/*final*'). Case does not matter."""
    path = relative.lower()
    name = PurePosixPath(path).name
    for raw in patterns:
        pattern = raw.strip().replace("\\", "/").lower().strip("/")
        if not pattern:
            continue
        if any(ch in pattern for ch in "*?["):
            if fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(name, pattern):
                return True
        elif path == pattern or path.startswith(pattern + "/"):
            return True
    return False


class Indexer:
    def __init__(self, knowledge_service):
        self.ks = knowledge_service
        self.store = knowledge_service.store
        self.boundary = knowledge_service.services.boundary
        self.after_each_file = None          # tests: a function(path) called after each file (to crash)

    # ---------------- 1. what is in the folder ----------------

    def list_files(self, source: dict) -> dict[str, os.stat_result]:
        """{path relative to the workspace: stat} for every file the source may use."""
        workspace = source["workspace"]
        root = self.boundary.resolve(workspace, source["path"])
        if not root.is_dir():
            raise ServiceError(f"{source['path'] or '.'} in workspace {workspace!r} is not a folder")
        workspace_root = self.boundary.root(workspace)
        found = {}
        for folder, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(files):
                if name.startswith("."):
                    continue
                full = Path(folder) / name
                in_source = full.relative_to(root).as_posix()
                if excluded(in_source, source.get("exclude") or []):
                    continue
                relative = full.relative_to(workspace_root).as_posix()
                try:
                    real = self.boundary.resolve(workspace, relative)       # links leading outside: refused
                    if not real.is_file():
                        continue
                    found[relative] = real.stat()
                except (ServiceError, OSError):
                    continue
        return found

    # ---------------- the run ----------------

    def run(self, source_name: str, ctx=None, full: bool = False) -> dict:
        ctx = ctx or NullContext()
        started = time.monotonic()
        source = self.store.source(source_name)
        settings = self.ks.settings()
        models = self.ks.require_models()
        embedder = models.embedder
        settings_used = {"chunk_chars": settings.kb_chunk_chars, "chunk_overlap": settings.kb_chunk_overlap,
                         "model": embedder.name}
        report = ctx.checkpoint.get("report") or {
            "source": source_name, "files": 0, "indexed": 0, "unchanged": 0, "time_only": 0, "moved": 0,
            "removed": 0, "copies": 0, "problems": [], "changed_while_reading": [], "passages": 0,
            "conflicts": 0}
        done = set(ctx.checkpoint.get("done") or [])
        if full and not done:
            for doc in self.store.documents(source=source_name):
                self.store.mark_for_reindex([doc["id"]])
        files = self.list_files(source)
        report["files"] = len(files)
        if not done:
            self._moves_and_removals(source, files, report)
        ctx.progress(0, len(files), f"indexing {source_name}", force=True)
        existing = {d["path"]: d for d in self.store.documents(source=source_name)}
        retry: list[str] = []
        # Names that look like copies ("-copy", "(1)") go last, so the original is the one indexed.
        ordered = sorted(files, key=lambda p: ("copy" in version_of(p)[1] or "(" in version_of(p)[1], p))
        for number, path in enumerate(ordered, start=1):
            if path in done:
                continue
            ctx.stop_if_cancelled({**report, "message": f"stopped after {number - 1} of {len(ordered)} files; "
                                                       "run it again to continue where it stopped"})
            outcome = self._one_file(source, path, files[path], existing.get(path), settings_used, settings, report)
            if outcome == "changing":
                retry.append(path)
            done.add(path)
            ctx.save_checkpoint({"done": sorted(done), "report": report})
            ctx.progress(number, len(ordered), f"indexing {source_name}: {path}")
            if self.after_each_file is not None:
                self.after_each_file(path)
        # Copies whose original was deleted or changed during this run: read them now.
        for doc in self.store.documents(source=source_name, status="pending"):
            if doc["path"] in files:
                self._one_file(source, doc["path"], files[doc["path"]], doc, settings_used, settings, report)
        for path in retry:                      # changed while being read: one more try, at the end
            try:
                stat = self.boundary.resolve(source["workspace"], path).stat()
            except (ServiceError, OSError):
                continue
            existing_doc = next((d for d in self.store.documents(source=source_name) if d["path"] == path), None)
            if self._one_file(source, path, stat, existing_doc, settings_used, settings, report) == "changing":
                report["changed_while_reading"].append(path)
                self._save_problem(source, path, stat, "changing", "it kept changing while being read; it will "
                                   "be read on the next run", None)
        self.store.update_source(source_name, last_indexed_at=self.ks.services.clock.now())
        # what is stored now (a pair can be found from both sides while both files are read again)
        report["conflicts"] = len(self.store.conflicts(workspaces=[source["workspace"]]))
        report["seconds"] = round(time.monotonic() - started, 2)
        observability.record("knowledge.indexed", **{k: v for k, v in report.items()
                                                     if k not in ("problems", "changed_while_reading")},
                             problem_files=len(report["problems"]))
        return report

    # ---------------- 2 and 3: moved and removed files ----------------

    def _moves_and_removals(self, source: dict, files: dict, report: dict) -> None:
        documents = self.store.documents(source=source["name"])
        known = {d["path"] for d in documents}
        vanished = [d for d in documents if d["path"] not in files]
        if not vanished:
            return
        new_paths = [p for p in files if p not in known]
        by_size: dict[int, list[str]] = {}
        for path in new_paths:
            by_size.setdefault(files[path].st_size, []).append(path)
        for doc in vanished:
            moved_to = None
            if doc["file_hash"]:
                for path in by_size.get(doc["size"], []):
                    try:
                        data = self.boundary.resolve(source["workspace"], path).read_bytes()
                    except (ServiceError, OSError):
                        continue
                    if hashlib.sha256(data).hexdigest() == doc["file_hash"]:
                        moved_to = path
                        break
            if moved_to:
                stat = files[moved_to]
                self.store.move_document(doc["id"], moved_to, PurePosixPath(moved_to).stem, stat.st_mtime_ns,
                                         stat.st_size)
                by_size[doc["size"]].remove(moved_to)
                report["moved"] += 1
            else:
                self.store.remove_document(doc["id"])
                report["removed"] += 1

    # ---------------- 4: one file ----------------

    def _one_file(self, source, path, stat, doc, settings_used, settings, report) -> str:
        if (doc and doc["file_hash"] and doc["size"] == stat.st_size and doc["mtime_ns"] == stat.st_mtime_ns
                and (doc["status"] != "indexed" or doc.get("settings_used") == settings_used)):
            report["unchanged"] += 1
            return "unchanged"
        if stat.st_size > settings.kb_max_file_mb * 1024 * 1024:
            self._save_problem(source, path, stat, "too_big",
                               f"{stat.st_size / 1_048_576:.0f} MB is over kb_max_file_mb "
                               f"({settings.kb_max_file_mb} MB)", None)
            report["problems"].append({"path": path, "status": "too_big"})
            return "problem"
        try:
            target = self.boundary.resolve(source["workspace"], path)
            data = target.read_bytes()
            after = target.stat()
            self.boundary.note_read("knowledge", source["workspace"], path)
        except (ServiceError, OSError):
            return "gone"                                    # deleted meanwhile: the next run removes it
        if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns) or len(data) != after.st_size:
            return "changing"
        file_hash = hashlib.sha256(data).hexdigest()
        if doc and doc["file_hash"] == file_hash and (doc["status"] != "indexed"
                                                    or doc.get("settings_used") == settings_used):
            self.store.touch_document(doc["id"], after.st_mtime_ns, after.st_size)
            report["time_only"] += 1
            return "time_only"
        original = self.store.find_by_hash(file_hash, self.ks.all_workspaces(), not_id=doc["id"] if doc else None)
        if original is not None:
            self._save_problem(source, path, after, "copy", f"the same content as {original['path']}: "
                               "counted once", file_hash, duplicate_of=original["id"])
            report["copies"] += 1
            return "copy"
        try:
            parsed = parse(Path(path), data)
        except ParseProblem as problem:
            self._save_problem(source, path, after, problem.status, problem.reason, file_hash)
            report["problems"].append({"path": path, "status": problem.status, "reason": problem.reason})
            return "problem"
        title = PurePosixPath(path).stem
        passages = chunk_sections(parsed.sections, settings.kb_chunk_chars, settings.kb_chunk_overlap)
        vectors = self.ks.require_models().embedder.embed(
            [f"{title} | {p['location']}\n{p['text']}" for p in passages]) if passages else []
        key, label = version_of(path)
        values = {"source": source["name"], "workspace": source["workspace"], "path": path, "kind": parsed.kind,
                  "status": "indexed", "problem": "; ".join(parsed.notes) or None, "title": title,
                  "size": after.st_size, "mtime_ns": after.st_mtime_ns, "file_hash": file_hash,
                  "duplicate_of": None, "version_key": key, "version_label": label, "settings_used": settings_used}
        chunks = [{**p, "embedding": vector_bytes(v), "dims": int(len(v)), "model": settings_used["model"]}
                  for p, v in zip(passages, vectors)]
        saved = self.store.save_document(values, chunks)
        report["indexed"] += 1
        report["passages"] += len(chunks)
        new_ids = [c["id"] for c in self.store.chunks_of(saved["id"])]
        found = conflict_finder.find_for(self.store, new_ids, self.ks.all_workspaces(), settings_used["model"],
                                         settings.kb_conflict_overlap)
        self.store.replace_conflicts_for(new_ids, found)
        report["conflicts"] += len(found)
        return "indexed"

    def _save_problem(self, source, path, stat, status, reason, file_hash, duplicate_of=None) -> None:
        key, label = version_of(path)
        self.store.save_document({"source": source["name"], "workspace": source["workspace"], "path": path,
                                  "kind": kind_of(Path(path)) or "-", "status": status, "problem": reason,
                                  "title": PurePosixPath(path).stem, "size": stat.st_size,
                                  "mtime_ns": stat.st_mtime_ns if status != "changing" else 0,
                                  "file_hash": file_hash, "duplicate_of": duplicate_of, "version_key": key,
                                  "version_label": label, "settings_used": None}, [])
