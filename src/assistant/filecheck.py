"""Is an uploaded file what it claims to be, and safe to keep? (M4; decided before testing, gap log)

The NAME only decides which checks apply. The CONTENT decides the answer:

| Problem                                   | Answer                                                     |
|-------------------------------------------|------------------------------------------------------------|
| empty file                                | rejected: "the file is empty"                              |
| type not on the list below                | rejected before any byte is sent: "unsupported type .xyz"  |
| a program (Windows .exe/.dll, Linux, Mac) | rejected whatever its name: "this is a program"            |
| content is another type than the name says| rejected: "named .pdf but the content is a ZIP archive"    |
| damaged (PDF without its end marker,      | rejected: "damaged or incomplete PDF"                      |
|   Office file without its parts)          |                                                            |
| Office file with macros                   | rejected: "contains macros"                                |
| ZIP bomb (expands > 100x, or > 500 MB)    | rejected                                                   |
| text that is not UTF-8 / contains NUL     | rejected: "not readable text"                              |
| image (photo, scan)                       | accepted, note: "its text cannot be searched (no OCR)"     |
| a JPEG named .png (and the like)          | accepted, with a note saying what it really is             |

Nothing is ever run or opened by another program; checks only read bytes.
"""

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

TEXT_TYPES = {".txt": "text", ".md": "markdown", ".csv": "csv", ".json": "json", ".ics": "calendar",
              ".html": "html", ".htm": "html"}
OFFICE_TYPES = {".docx": ("word", "word/"), ".xlsx": ("excel", "xl/"), ".pptx": ("powerpoint", "ppt/")}
IMAGE_TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif"}
ALLOWED = set(TEXT_TYPES) | set(OFFICE_TYPES) | set(IMAGE_TYPES) | {".pdf"}

MAX_EXPANSION = 100
MAX_EXPANDED_BYTES = 500 * 1024 * 1024

# (first bytes, what it is) - checked against every file, whatever its name
SIGNATURES = [
    (b"MZ", "program"), (b"\x7fELF", "program"), (b"\xcf\xfa\xed\xfe", "program"), (b"\xfe\xed\xfa\xcf", "program"),
    (b"\xca\xfe\xba\xbe", "program"), (b"#!", "script"),
    (b"%PDF-", "pdf"), (b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"),
    (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"),
    (b"Rar!", "rar"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"\x1f\x8b", "gzip"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "old office"),
]


@dataclass
class CheckResult:
    accepted: bool
    detected: str
    reason: str = ""
    notes: list = field(default_factory=list)


def extension_problem(filename: str) -> str | None:
    """Checked when the upload starts, so nobody sends 200 MB to hear the type is not supported."""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED:
        shown = suffix or "(no extension)"
        return f"unsupported type {shown}; supported: {', '.join(sorted(ALLOWED))}"
    return None


def sniff(head: bytes) -> str:
    for signature, name in SIGNATURES:
        if head.startswith(signature):
            return name
    return "unknown"


def check_file(path: Path, filename: str) -> CheckResult:
    suffix = Path(filename).suffix.lower()
    size = path.stat().st_size
    if size == 0:
        return CheckResult(False, "empty", "the file is empty")
    problem = extension_problem(filename)
    if problem:
        return CheckResult(False, "unsupported", problem)
    with path.open("rb") as file:
        head = file.read(16)
    found = sniff(head)
    if found in ("program", "script"):
        return CheckResult(False, found, f"named {suffix} but this is a {found}; programs are never accepted")
    if suffix == ".pdf":
        return _check_pdf(path, found, size)
    if suffix in OFFICE_TYPES:
        return _check_office(path, suffix, found, size)
    if suffix in IMAGE_TYPES:
        no_ocr = "an image: text inside it cannot be searched (no OCR)"
        if found == IMAGE_TYPES[suffix]:
            return CheckResult(True, found, notes=[no_ocr])
        if found in IMAGE_TYPES.values():           # a JPEG saved as .png: still just a picture
            return CheckResult(True, found, notes=[f"named {suffix} but it is a {found.upper()} image", no_ocr])
        return CheckResult(False, found, f"named {suffix} but the content is {_describe(found)}")
    return _check_text(path, suffix, found)


def _describe(found: str) -> str:
    return {"unknown": "not a recognised format", "zip": "a ZIP archive", "pdf": "a PDF"}.get(found, f"a {found} file")


def _check_pdf(path: Path, found: str, size: int) -> CheckResult:
    if found != "pdf":
        return CheckResult(False, found, f"damaged or not a PDF: named .pdf but the content is {_describe(found)}")
    with path.open("rb") as file:
        file.seek(max(0, size - 2048))
        tail = file.read()
    if b"%%EOF" not in tail:
        return CheckResult(False, "pdf", "damaged or incomplete PDF (its end marker is missing)")
    return CheckResult(True, "pdf")


def _check_office(path: Path, suffix: str, found: str, size: int) -> CheckResult:
    name, folder = OFFICE_TYPES[suffix]
    if found != "zip":
        return CheckResult(False, found, f"named {suffix} but the content is {_describe(found)}")
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            expanded = sum(info.file_size for info in archive.infolist())
    except (zipfile.BadZipFile, OSError):
        return CheckResult(False, "zip", f"damaged {suffix} file (the archive cannot be read)")
    if expanded > MAX_EXPANDED_BYTES or expanded > MAX_EXPANSION * max(size, 1):
        return CheckResult(False, "zip", "refused: it would expand to far more than its size (zip bomb)")
    if "[Content_Types].xml" not in names or not any(n.startswith(folder) for n in names):
        return CheckResult(False, "zip", f"named {suffix} but it is not a {name} document")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        return CheckResult(False, name, "contains macros (programs); not accepted")
    return CheckResult(True, name)


def _check_text(path: Path, suffix: str, found: str) -> CheckResult:
    kind = TEXT_TYPES[suffix]
    if found not in ("unknown",):
        return CheckResult(False, found, f"named {suffix} but the content is {_describe(found)}")
    raw = path.read_bytes()
    if b"\x00" in raw[:1_000_000] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return CheckResult(False, kind, "not readable text (it contains binary data)")
    try:
        text = raw.decode("utf-16") if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return CheckResult(False, kind, "not readable text (not UTF-8)")
    if not text.strip():
        return CheckResult(False, "empty", "the file is empty (only spaces or blank lines)")
    if kind == "json":
        try:
            json.loads(text)
        except ValueError as exc:
            return CheckResult(False, kind, f"not valid JSON ({exc.msg} at line {exc.lineno})")
    if kind == "calendar" and "BEGIN:VCALENDAR" not in text[:2000].upper():
        return CheckResult(False, kind, "named .ics but it is not a calendar file (no BEGIN:VCALENDAR)")
    notes = []
    if kind == "csv":
        rows = list(csv.reader(io.StringIO(text)))
        widths = {len(r) for r in rows if any(cell.strip() for cell in r)}
        blank = sum(1 for r in rows if not any(cell.strip() for cell in r))
        if len(widths) > 1:
            notes.append(f"rows have different numbers of columns ({sorted(widths)})")
        if blank:
            notes.append(f"{blank} blank row(s)")
    return CheckResult(True, kind, notes=notes)
