import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

SUPPORTED = {".pdf", ".md", ".markdown", ".txt", ".docx", ".csv"}
BRIEF_SUFFIXES = {".md", ".markdown", ".txt", ".docx"}


@dataclass
class Document:
    doc_id: str  # file name, used as the citation key everywhere
    kind: str
    # list of (page_number, text). Non-paged formats are a single page 1.
    pages: list[tuple[int, str]]
    table: list[dict] | None = None
    columns: list[str] = field(default_factory=list)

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
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(raw), dialect=dialect)
    rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in reader]
    return rows, [c.strip() for c in (reader.fieldnames or [])]


def csv_row_text(row: dict) -> str:
    return "; ".join(f"{k}: {v}" for k, v in row.items() if v)


def load_document(path: Path) -> Document | None:
    ext = path.suffix.lower()
    if ext not in SUPPORTED:
        return None
    if ext == ".pdf":
        return Document(path.name, "pdf", _load_pdf(path))
    if ext == ".docx":
        return Document(path.name, "docx", _load_docx(path))
    if ext == ".csv":
        rows, cols = _load_csv(path)
        text = "\n".join(csv_row_text(r) for r in rows)
        return Document(path.name, "csv", [(1, text)], table=rows, columns=cols)
    kind = "md" if ext in (".md", ".markdown") else "txt"
    return Document(path.name, kind, [(1, _clean(path.read_text(encoding="utf-8", errors="replace")))])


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
            d = load_document(p)
        except Exception as e:  # a corrupt file shouldn't kill an unattended run
            skipped.append(f"{p.name}: {e}")
            continue
        if d is None:
            skipped.append(f"{p.name}: unsupported type")
        elif not d.text.strip():
            skipped.append(f"{p.name}: no extractable text (scanned?)")
        else:
            docs.append(d)
    return docs, skipped


def _squash(text: str) -> str:
    return " ".join(text.replace("\ufeff", "").split())


def separate_brief(docs: list[Document], brief: str) -> tuple[list[Document], list[str]]:
    """Returns (documents, names of files that are only a copy of the brief). Left in, such a file
    would "support" whatever the brief asks for, whether or not the real documents cover it."""
    want = _squash(_clean(brief))
    copies = [d.doc_id for d in docs if _squash(d.text) == want]
    return [d for d in docs if d.doc_id not in copies], copies
