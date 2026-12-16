"""Read a file into sections of text, each with WHERE it is (page, slide, sheet and rows, heading).

Supported: .txt .md .csv .tsv .json .html .htm .pdf .docx .xlsx .xlsm .pptx
A file that cannot be used is not an error for the whole run: it gets a status and a reason the user
can read, and the next files go on:

    empty        nothing in it (or only spaces)
    scanned      an image, or a PDF without a text layer: there is no text to read (no OCR, gap log G88)
    unreadable   damaged, password-protected, or not what its name says
    unsupported  a kind of file we do not read (the reason says which kinds we do)

Spreadsheets also come back as TABLES (header + rows) for the table assistant: totals must be
calculated from the cells, not guessed from text.
"""

import csv
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

TEXT_KINDS = {"txt": "txt", "text": "txt", "log": "txt", "md": "md", "markdown": "md", "csv": "csv",
              "tsv": "tsv", "json": "json", "html": "html", "htm": "html", "pdf": "pdf", "docx": "docx",
              "xlsx": "xlsx", "xlsm": "xlsx", "pptx": "pptx"}
IMAGE_KINDS = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff", "webp", "heic"}
OLD_OFFICE = {"doc": "Word 97-2003", "xls": "Excel 97-2003", "ppt": "PowerPoint 97-2003"}
SUPPORTED = ", ".join(sorted(f".{k}" for k in TEXT_KINDS))
ROWS_PER_PASSAGE = 15


class ParseProblem(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass
class Section:
    text: str
    location: str = ""


@dataclass
class Table:
    name: str                     # sheet name, or the file name for a CSV
    header: list[str]
    rows: list[list]              # blank rows already left out
    blank_rows: int = 0
    first_row: int = 2            # spreadsheet row number of rows[0] (row 1 is the header)
    row_numbers: list[int] = field(default_factory=list)


@dataclass
class Parsed:
    kind: str
    sections: list[Section]
    tables: list[Table] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def kind_of(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def parse(path: Path, data: bytes) -> Parsed:
    """data: the bytes already read (the indexer hashes the same bytes it parses)."""
    extension = kind_of(path)
    if extension in IMAGE_KINDS:
        raise ParseProblem("scanned", f"an image ({extension}): no text layer to read (text in images is not "
                                      "read - OCR is not part of this app)")
    if extension in OLD_OFFICE:
        raise ParseProblem("unsupported", f"old {OLD_OFFICE[extension]} format: save it as .{extension}x to "
                                          "have it read")
    kind = TEXT_KINDS.get(extension)
    if kind is None:
        what = f"'.{extension}' files" if extension else "files without an extension"
        raise ParseProblem("unsupported", f"{what} are not read; supported: {SUPPORTED}")
    if not data.strip():
        raise ParseProblem("empty", "the file is empty")
    reader = {"txt": _text, "md": _markdown, "csv": _csv, "tsv": _csv, "json": _json, "html": _html,
              "pdf": _pdf, "docx": _docx, "xlsx": _xlsx, "pptx": _pptx}[kind]
    try:
        parsed = reader(path, data)
    except ParseProblem:
        raise
    except Exception as exc:                          # noqa: BLE001 - a damaged file of any kind
        raise ParseProblem("unreadable", f"could not be read as .{extension}: {type(exc).__name__}: "
                                         f"{str(exc)[:160]}") from None
    parsed.kind = kind
    if not any(s.text.strip() for s in parsed.sections):
        raise ParseProblem("empty", "no text found in the file")
    return parsed


# ---------------------------------------------------------------- plain text

def decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        if encoding == "utf-16" and not data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", errors="replace")


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if p.strip()]


def _text(path: Path, data: bytes) -> Parsed:
    return Parsed("txt", [Section(p) for p in _paragraphs(decode(data))])


def _markdown(path: Path, data: bytes) -> Parsed:
    sections, heading, lines = [], "", []

    def flush():
        body = "\n".join(lines).strip()
        if body:
            sections.extend(Section(p, f"section: {heading}" if heading else "") for p in _paragraphs(body))
        lines.clear()

    for line in decode(data).replace("\r\n", "\n").split("\n"):
        match = re.match(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if match:
            flush()
            heading = match.group(1).strip()
            lines.append(heading)                  # the heading's words belong to its section
        else:
            lines.append(line)
    flush()
    return Parsed("md", sections)


def _json(path: Path, data: bytes) -> Parsed:
    value = json.loads(decode(data))
    lines: list[str] = []

    def walk(item, prefix):
        if isinstance(item, dict):
            for key, inner in item.items():
                walk(inner, f"{prefix}.{key}" if prefix else str(key))
        elif isinstance(item, list):
            for index, inner in enumerate(item):
                walk(inner, f"{prefix}[{index}]")
        else:
            lines.append(f"{prefix}: {item}")

    walk(value, "")
    groups = [lines[i:i + 20] for i in range(0, len(lines), 20)]
    return Parsed("json", [Section("\n".join(g), f"items {i * 20 + 1}-{i * 20 + len(g)}") for i, g in enumerate(groups)])


# ---------------------------------------------------------------- tables (csv, tsv, xlsx)

def _clean_header(header: list) -> list[str]:
    names, seen = [], {}
    for index, cell in enumerate(header):
        name = str(cell).strip() if cell is not None and str(cell).strip() else f"column_{index + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        names.append(name)
    return names


def make_table(name: str, raw_rows: list[list], first_row: int = 1) -> Table | None:
    """The first non-blank row is the header; fully blank rows are counted and left out."""
    rows = [[("" if c is None else c) for c in r] for r in raw_rows]
    start = 0
    while start < len(rows) and not any(str(c).strip() for c in rows[start]):
        start += 1
    if start >= len(rows):
        return None
    header = _clean_header(rows[start])
    width = len(header)
    kept, numbers, blank = [], [], 0
    for offset, row in enumerate(rows[start + 1:], start=start + 1):
        if not any(str(c).strip() for c in row):
            blank += 1
            continue
        row = list(row[:width]) + [""] * (width - len(row))
        kept.append(row)
        numbers.append(first_row + offset)
    return Table(name, header, kept, blank, first_row + start + 1, numbers)


def table_sections(table: Table, prefix: str = "") -> list[Section]:
    sections = []
    for start in range(0, len(table.rows), ROWS_PER_PASSAGE):
        part = table.rows[start:start + ROWS_PER_PASSAGE]
        numbers = table.row_numbers[start:start + ROWS_PER_PASSAGE]
        lines = ["; ".join(f"{h}: {v}" for h, v in zip(table.header, row) if str(v).strip()) for row in part]
        where = f"{prefix}rows {numbers[0]}-{numbers[-1]}"
        sections.append(Section(f"Columns: {', '.join(table.header)}\n" + "\n".join(lines), where))
    if not sections:
        sections.append(Section(f"Columns: {', '.join(table.header)} (no rows)", f"{prefix}header"))
    return sections


def _csv(path: Path, data: bytes) -> Parsed:
    text = decode(data)
    if kind_of(path) == "tsv":
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    table = make_table(path.name, list(csv.reader(io.StringIO(text), delimiter=delimiter)))
    if table is None:
        raise ParseProblem("empty", "the file has no rows")
    notes = [f"{table.blank_rows} blank row(s) left out"] if table.blank_rows else []
    return Parsed("csv", table_sections(table), [table], notes)


def _xlsx(path: Path, data: bytes) -> Parsed:
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sections, tables, notes = [], [], []
    try:
        for sheet in book.worksheets:
            table = make_table(sheet.title, [list(r) for r in sheet.iter_rows(values_only=True)])
            if table is None:
                continue
            tables.append(table)
            sections += table_sections(table, f"sheet {sheet.title}, ")
            if table.blank_rows:
                notes.append(f"sheet {sheet.title}: {table.blank_rows} blank row(s) left out")
    finally:
        book.close()
    return Parsed("xlsx", sections, tables, notes)


# ---------------------------------------------------------------- html

class _HtmlText(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    BLOCK = {"p", "div", "li", "tr", "br", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th",
             "table", "ul", "ol", "dd", "dt", "pre", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sections: list[Section] = []
        self.heading = ""
        self.title = ""
        self._buffer: list[str] = []
        self._skip = 0
        self._in_heading = False
        self._in_title = False
        self._heading_words: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if re.fullmatch(r"h[1-6]", tag):
            self._flush()
            self._in_heading, self._heading_words = True, []
        elif tag in self.BLOCK:
            self._buffer.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if re.fullmatch(r"h[1-6]", tag) and self._in_heading:
            self._in_heading = False
            self.heading = " ".join(self._heading_words).strip()
            self._buffer.append(self.heading + "\n")
        elif tag in self.BLOCK:
            self._buffer.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip:
            return
        if self._in_heading:
            self._heading_words.append(data.strip())
        else:
            self._buffer.append(data)

    def _flush(self):
        text = re.sub(r"[ \t]+", " ", "".join(self._buffer))
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
        if text:
            where = f"section: {self.heading}" if self.heading else ""
            self.sections.extend(Section(p, where) for p in _paragraphs(text))
        self._buffer = []

    def close(self):
        super().close()
        self._flush()


def _html(path: Path, data: bytes) -> Parsed:
    parser = _HtmlText()
    parser.feed(decode(data))
    parser.close()
    return Parsed("html", parser.sections)


# ---------------------------------------------------------------- pdf, docx, pptx

def _pdf(path: Path, data: bytes) -> Parsed:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ParseProblem("unreadable", "the PDF is password-protected")
            except ParseProblem:
                raise
            except Exception:                     # noqa: BLE001
                raise ParseProblem("unreadable", "the PDF is password-protected") from None
        pages = list(reader.pages)
    except PdfReadError as exc:
        raise ParseProblem("unreadable", f"not a readable PDF (damaged?): {str(exc)[:160]}") from None
    sections = []
    for number, page in enumerate(pages, start=1):
        text = (page.extract_text() or "").strip()
        sections.extend(Section(p, f"page {number}") for p in _paragraphs(text))
    if pages and not sections:
        raise ParseProblem("scanned", f"a PDF of {len(pages)} page(s) with no text layer (a scan?): no text to "
                                      "read (OCR is not part of this app)")
    if not pages:
        raise ParseProblem("unreadable", "the PDF has no pages")
    return Parsed("pdf", sections)


def _docx(path: Path, data: bytes) -> Parsed:
    import docx

    document = docx.Document(io.BytesIO(data))
    sections, heading = [], ""
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name or "").lower() if paragraph.style is not None else ""
        if style.startswith("heading") or style == "title":
            heading = text
        sections.append(Section(text, f"section: {heading}" if heading else ""))
    tables = []
    for number, grid in enumerate(document.tables, start=1):
        rows = [[cell.text.strip() for cell in row.cells] for row in grid.rows]
        table = make_table(f"table {number}", rows)
        if table is not None:
            tables.append(table)
            sections += table_sections(table, f"table {number}, ")
    return Parsed("docx", _merge_short(sections), tables)


_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml$")
_DRAWING_TEXT = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"
_DRAWING_PARA = "{http://schemas.openxmlformats.org/drawingml/2006/main}p"


def _pptx(path: Path, data: bytes) -> Parsed:
    """A .pptx is a zip of XML files: one per slide. Read with the standard library (gap log G87)."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        slides = sorted(((int(m.group(1)), name) for name in archive.namelist() if (m := _SLIDE.match(name))))
        if not slides:
            raise ParseProblem("unreadable", "no slides found: not a PowerPoint (.pptx) file?")
        sections = []
        for number, name in slides:
            root = ElementTree.fromstring(archive.read(name))
            lines = []
            for paragraph in root.iter(_DRAWING_PARA):
                line = "".join(t.text or "" for t in paragraph.iter(_DRAWING_TEXT)).strip()
                if line:
                    lines.append(line)
            if lines:
                sections.append(Section("\n".join(lines), f"slide {number}"))
    return Parsed("pptx", sections)


def _merge_short(sections: list[Section], at_least: int = 200) -> list[Section]:
    """Word paragraphs can be one line each: join neighbours in the same place into paragraphs."""
    merged: list[Section] = []
    for section in sections:
        if merged and merged[-1].location == section.location and len(merged[-1].text) < at_least:
            merged[-1] = Section(merged[-1].text + "\n" + section.text, section.location)
        else:
            merged.append(section)
    return merged
