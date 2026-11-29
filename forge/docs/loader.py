import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Iterable

SUPPORTED = {".pdf", ".md", ".markdown", ".txt", ".docx", ".csv", ".tsv", ".xlsx"}
BRIEF_SUFFIXES = {".md", ".markdown", ".txt", ".docx"}


@dataclass
class Document:
    doc_id: str  # file name, used as the citation key everywhere
    kind: str
    # list of (page_number, text). Non-paged formats are a single page 1.
    pages: list[tuple[int, str]]
    table: list[dict] | None = None
    columns: list[str] = field(default_factory=list)
    # text that sits above a spreadsheet's header row (a title, "prices in USD")
    notes: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join(t for _, t in self.pages)

    @property
    def n_words(self) -> int:
        return len(self.text.split())


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace(" ", " ")
    text = re.sub(r"-\n(?=[a-z])", "", text)  # hyphenated line breaks from PDFs
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _load_pdf(path: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        t = _clean(page.extract_text() or "")
        if t:
            pages.append((i, t))
    return pages


def _load_docx(path: Path) -> list[tuple[int, str]]:
    import docx

    d = docx.Document(str(path))
    paras = []
    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        if p.style is not None and p.style.name.lower().startswith("heading"):
            t = "# " + t
        paras.append(t)
    for table in d.tables:
        for row in table.rows:
            paras.append(" | ".join(c.text.strip() for c in row.cells))
    return [(1, _clean("\n\n".join(paras)))]


def _load_csv(path: Path) -> tuple[list[dict], list[str]]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() == ".tsv":
        dialect = csv.excel_tab
    else:
        try:
            dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
    reader = csv.DictReader(io.StringIO(raw), dialect=dialect)
    rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in reader]
    return rows, [c.strip() for c in (reader.fieldnames or [])]


def csv_row_text(row: dict) -> str:
    return "; ".join(f"{k}: {v}" for k, v in row.items() if v)


def _table(doc_id: str, kind: str, rows: list[dict], columns: list[str], notes: str = "") -> Document:
    text = "\n".join([notes] * bool(notes) + [csv_row_text(r) for r in rows])
    return Document(doc_id, kind, [(1, text)], table=rows, columns=columns, notes=notes)


def _cell(cell) -> str:
    """A spreadsheet value as a person would read it, not as Python stores it."""
    v = cell.value
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "%" in cell.number_format:
            return f"{v * 100:g}%"
        return str(int(v)) if v == int(v) else f"{v:.12g}"
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time.min else v.isoformat(sep=" ", timespec="minutes")
    if isinstance(v, date):
        return v.isoformat()
    return " ".join(str(v).split())


def _sheet(ws, doc_id: str) -> Document:
    grid = [[_cell(c) for c in row] for row in ws.iter_rows()]
    grid = [row for row in grid if any(row)]
    # the header is the first row with two or more filled cells; titles above it are kept as notes
    head = next((i for i, row in enumerate(grid) if sum(map(bool, row)) >= 2), None)
    if head is None or head == len(grid) - 1:
        return Document(doc_id, "xlsx", [(1, _clean("\n\n".join(" ".join(filter(None, row)) for row in grid)))])
    used = [i for i in range(len(grid[head])) if any(row[i] for row in grid[head:])]
    columns: list[str] = []
    for i in used:
        name = grid[head][i] or f"column {i + 1}"
        columns.append(f"{name} ({i + 1})" if name in columns else name)
    rows = [dict(zip(columns, (row[i] for i in used))) for row in grid[head + 1:]]
    return _table(doc_id, "xlsx", rows, columns, "\n".join(" ".join(filter(None, row)) for row in grid[:head]))


def _load_xlsx(path: Path) -> list[Document]:
    import openpyxl

    # data_only: the values Excel last calculated, not the formulas. Hidden sheets are left alone.
    sheets = [ws for ws in openpyxl.load_workbook(path, data_only=True).worksheets if ws.sheet_state == "visible"]
    sheets = [ws for ws in sheets if any(c.value is not None for row in ws.iter_rows() for c in row)]
    return [_sheet(ws, path.name if len(sheets) == 1 else f"{path.stem} ({ws.title}){path.suffix}") for ws in sheets]


def load_file(path: Path) -> list[Document] | None:
    """The documents in one file (a workbook has one per sheet), or None for an unsupported type."""
    ext = path.suffix.lower()
    if ext not in SUPPORTED:
        return None
    if ext == ".xlsx":
        return _load_xlsx(path)
    if ext == ".pdf":
        return [Document(path.name, "pdf", _load_pdf(path))]
    if ext == ".docx":
        return [Document(path.name, "docx", _load_docx(path))]
    if ext in (".csv", ".tsv"):
        return [_table(path.name, ext[1:], *_load_csv(path))]
    kind = "md" if ext in (".md", ".markdown") else "txt"
    return [Document(path.name, kind, [(1, _clean(path.read_text(encoding="utf-8", errors="replace")))])]


def load_folder(folder: Path, ignore: Iterable[str] = ()) -> tuple[list[Document], list[str]]:
    """Returns (documents, skipped). Skipped files are reported, not silently dropped."""
    folder = Path(folder)
    ignore = set(ignore)
    docs, skipped = [], []
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or p.name.startswith(".") or p.name in ignore:
            continue
        if p.parent == folder and p.stem.lower() == "brief" and p.suffix.lower() in BRIEF_SUFFIXES:
            skipped.append(f"{p.name}: taken to be the brief, not a source (rename it if it is a document)")
            continue
        try:
            loaded = load_file(p)
        except Exception as e:  # a corrupt file shouldn't kill an unattended run
            skipped.append(f"{p.name}: {e}")
            continue
        if loaded is None:
            skipped.append(f"{p.name}: unsupported type")
            continue
        with_text = [d for d in loaded if d.text.strip()]
        if not with_text:
            skipped.append(f"{p.name}: no extractable text (scanned?)")
        docs += with_text
    return docs, skipped


def _squash(text: str) -> str:
    return " ".join(text.replace("\ufeff", "").split())


def separate_brief(docs: list[Document], brief: str) -> tuple[list[Document], list[str]]:
    """Returns (documents, names of files that are only a copy of the brief). Left in, such a file
    would "support" whatever the brief asks for, whether or not the real documents cover it."""
    want = _squash(_clean(brief))
    copies = [d.doc_id for d in docs if _squash(d.text) == want]
    return [d for d in docs if d.doc_id not in copies], copies
