import re
from dataclasses import asdict, dataclass

from pydantic import BaseModel, Field

from forge.docs.loader import Document, csv_row_text


class ChunkingConfig(BaseModel):
    size: int = Field(180, ge=40, le=1200, description="target words per chunk")
    overlap: int = Field(30, ge=0, le=300, description="words carried over from the previous chunk")
    keep_headings: bool = True


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    page: int
    section: str
    text: str

    def as_context(self) -> str:
        head = f"[{self.doc_id}" + (f" p.{self.page}" if self.page > 1 else "") + "]"
        if self.section:
            head += f" {self.section}"
        return f"{head}\n{self.text}"

    def to_dict(self) -> dict:
        return asdict(self)


_MD_HEADING = re.compile(r"^#{1,6}\s+\S")
_TOP_HEADING = re.compile(r"^(\d+\.?|Section \d+[:.]?|[A-Z]\.)\s+[A-Z][^.!?|]{2,70}$")
# "4.1 Standard Ports" is a heading, "2.1 Probation - All new staff serve 3 months." is a clause
_SUB_HEADING = re.compile(r"^\d+\.\d+(\.\d+)*\.?\s+[A-Z][^.!?|\-]{2,50}$")
_CAPS_HEADING = re.compile(r"^[A-Z][A-Z0-9 &/,()\-]{3,60}$")
_NEW_ITEM = re.compile(r"^([-*•]\s|\d+(\.\d+)+\.?\s|\(?[a-z]\)\s)")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")


def _heading_level(p: str) -> int:
    """0 = not a heading, 1 = top level, 2 = subsection."""
    p = p.strip()
    if len(p) >= 90 or "\n" in p or "|" in p:
        return 0
    if _MD_HEADING.match(p):
        return 1 if p.startswith("# ") or p.startswith("## ") else 2
    if _TOP_HEADING.match(p) or _CAPS_HEADING.match(p):
        return 1
    if _SUB_HEADING.match(p):
        return 2
    return 0


def _is_heading(p: str) -> bool:
    return _heading_level(p) > 0


def _paragraphs(text: str) -> list[str]:
    """Split into paragraphs. PDF extraction usually loses blank lines, so wrapped
    lines are re-joined: a paragraph ends at a heading, a list/clause marker, a
    table row, or a short line that finishes a sentence."""
    out = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        width = max(len(ln) for ln in lines)
        cur: list[str] = []
        for ln in lines:
            if _is_heading(ln) or "|" in ln:
                if cur:
                    out.append(" ".join(cur))
                    cur = []
                out.append(ln)
                continue
            if cur and _NEW_ITEM.match(ln):
                out.append(" ".join(cur))
                cur = []
            cur.append(ln)
            if len(lines) > 1 and re.search(r"[.!?:)]$", ln) and len(ln) < 0.8 * width:
                out.append(" ".join(cur))
                cur = []
        if cur:
            out.append(" ".join(cur))
    return out


def _words(s: str) -> int:
    return len(s.split())


def _split_long(par: str, size: int) -> list[str]:
    sents = _SENT.split(par)
    out, cur = [], []
    for s in sents:
        if cur and _words(" ".join(cur + [s])) > size:
            out.append(" ".join(cur))
            cur = []
        if _words(s) > size:  # one giant "sentence", e.g. a table dump
            w = s.split()
            out.extend(" ".join(w[i : i + size]) for i in range(0, len(w), size))
            continue
        cur.append(s)
    if cur:
        out.append(" ".join(cur))
    return out


def _tail(text: str, n: int) -> str:
    if n <= 0:
        return ""
    sents = _SENT.split(text)
    out = []
    for s in reversed(sents):
        if _words(" ".join([s] + out)) > n:
            break
        out.insert(0, s)
    return " ".join(out)


def chunk_document(doc: Document, cfg: ChunkingConfig) -> list[Chunk]:
    if doc.table is not None:
        return _chunk_table(doc, cfg)

    chunks: list[Chunk] = []
    section = top = ""
    buf: list[str] = []
    buf_page = 1
    fresh = False  # buf holds something beyond the overlap carried from the last chunk

    def flush(next_page):
        nonlocal buf, buf_page, fresh
        if not fresh:
            buf = []
            return
        text = "\n\n".join(buf).strip()
        if text:
            chunks.append(Chunk(f"{doc.doc_id}#{len(chunks)}", doc.doc_id, buf_page, section, text))
        carry = _tail(text, cfg.overlap)
        buf = [carry] if carry else []
        buf_page = next_page
        fresh = False

    for page, text in doc.pages:
        if not buf:
            buf_page = page
        for par in _paragraphs(text):
            level = _heading_level(par) if cfg.keep_headings else 0
            if level:
                flush(page)
                buf = []  # don't carry overlap across a section boundary
                name = par.lstrip("#").strip()
                if level == 1:
                    section = top = name
                else:
                    section = f"{top} > {name}" if top else name
                buf_page = page
                continue
            pieces = _split_long(par, cfg.size) if _words(par) > cfg.size else [par]
            for piece in pieces:
                if fresh and _words("\n\n".join(buf + [piece])) > cfg.size:
                    flush(page)
                buf.append(piece)
                fresh = True
    flush(buf_page)
    return chunks


def _chunk_table(doc: Document, cfg: ChunkingConfig) -> list[Chunk]:
    rows = doc.table or []
    chunks, cur, cur_words = [], [], 0
    cols = ", ".join(doc.columns)
    for r in rows:
        line = csv_row_text(r)
        if cur and cur_words + _words(line) > cfg.size:
            chunks.append(cur)
            cur, cur_words = [], 0
        cur.append(line)
        cur_words += _words(line)
    if cur:
        chunks.append(cur)
    parts = [("notes", doc.notes)] if doc.notes else []
    parts += [(f"rows ({cols})", "\n".join(lines)) for lines in chunks]
    return [Chunk(f"{doc.doc_id}#{i}", doc.doc_id, 1, section, text) for i, (section, text) in enumerate(parts)]


def chunk_all(docs: list[Document], cfg: ChunkingConfig) -> list[Chunk]:
    out = []
    for d in docs:
        out.extend(chunk_document(d, cfg))
    return out
