"""Small helpers shared by the M6 tests: real files of every supported format, made with the same
libraries the app reads them with (no binary fixtures in the repository)."""

import zipfile
from pathlib import Path

from openpyxl import Workbook
from pypdf import PdfWriter

V2 = "/api/v2"
SLIDE_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_docx(path: Path, heading: str, *paragraphs: str, table: list[list[str]] | None = None) -> Path:
    import docx

    path.parent.mkdir(parents=True, exist_ok=True)
    document = docx.Document()
    document.add_heading(heading, 1)
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                grid.cell(r, c).text = value
    document.save(path)
    return path


def make_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def make_blank_pdf(path: Path) -> Path:
    """A PDF page with no text layer: what a scan looks like to a text extractor."""
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.write(str(path))
    return path


def make_text_pdf(path: Path, text: str) -> Path:
    """A one-page PDF with real text (hand-written content stream; pypdf can read it back)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def make_pptx(path: Path, *slides: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for number, text in enumerate(slides, start=1):
            archive.writestr(f"ppt/slides/slide{number}.xml",
                             f'<p:sld xmlns:p="p" xmlns:a="{SLIDE_NS}"><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>')
    return path


def build_library(root: Path) -> Path:
    """A small document folder like the seed's: policies in two versions, a copy, a charter in two
    versions, a spreadsheet, a CSV, unusable files, and a private folder that must stay out."""
    hr = root / "hr"
    write(hr / "leave-policy-2025.md", "# Leave policy 2025\n\nEmployees get 20 days of paid annual leave per year.\n\n"
                                       "Carry over is up to 5 days.")
    write(hr / "leave-policy-2026.md", "# Leave policy 2026\n\nEmployees get 24 days of paid annual leave per year.\n\n"
                                       "Carry over is up to 5 days.")
    write(hr / "leave-policy-2026-copy.md", (hr / "leave-policy-2026.md").read_text(encoding="utf-8"))
    make_docx(root / "projects" / "alpha-charter-v1.docx", "Alpha charter",
              "The Alpha project owner is Priya. Launch is planned for the spring.")
    make_docx(root / "projects" / "alpha-charter-v2.docx", "Alpha charter",
              "The Alpha project owner is Priya. Launch is planned for the summer.")
    make_xlsx(root / "finance" / "budget.xlsx", {"Budget": [["item", "date", "amount"], ["Laptops", 1200, 50000],
                                                            [None, None, None], ["Cloud", 300, 20000]]})
    write(root / "finance" / "sales.csv", "region,month,sales\nNorth,Jan,100\nSouth,Jan,250\nNorth,Feb,150\n")
    make_pptx(root / "projects" / "architecture.pptx", "Architecture: three connectors feed the warehouse")
    write(root / "help" / "faq.html", "<html><head><title>FAQ</title><script>steal()</script></head><body>"
                                      "<h2>Refunds</h2><p>Refunds take 7 working days.</p></body></html>")
    write(root / "misc" / "empty.txt", "")
    (root / "misc" / "receipt.png").write_bytes(b"\x89PNG not really")
    write(root / "misc" / "notes.xyz", "unknown format")
    (root / "misc" / "broken.pdf").write_bytes(b"%PDF-1.4 cut off")
    make_blank_pdf(root / "misc" / "scanned-contract.pdf")
    write(root / "accountant" / "tax-2025.txt", "The tax refund for 2025 was Rs 12,000.")
    return root
