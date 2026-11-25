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


_HEADING = re.compile(
    r"^(#{1,6}\s+.+|(\d+(\.\d+)*\.?|[A-Z]\.|Section \d+[:.]?)\s+[A-Z][^.!?]{2,80}|[A-Z][A-Z0-9 &/,()\-]{3,60})$"
)
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")


def _is_heading(p: str) -> bool:
    p = p.strip()
    return len(p) < 90 and "\n" not in p and bool(_HEADING.match(p))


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
    if doc.kind == "csv" and doc.table is not None:
        return _chunk_table(doc, cfg)

    chunks: list[Chunk] = []
    section = ""
    buf: list[str] = []
    buf_page = 1

    def flush(next_page):
        nonlocal buf, buf_page
        if not buf:
            return
        text = "\n\n".join(buf).strip()
        if text:
            chunks.append(Chunk(f"{doc.doc_id}#{len(chunks)}", doc.doc_id, buf_page, section, text))
        carry = _tail(text, cfg.overlap)
        buf = [carry] if carry else []
        buf_page = next_page

    for page, text in doc.pages:
        if not buf:
            buf_page = page
        for par in re.split(r"\n\s*\n", text):
            par = par.strip()
            if not par:
                continue
            if _is_heading(par) and cfg.keep_headings:
                flush(page)
                buf = []  # don't carry overlap across a section boundary
                section = par.lstrip("#").strip()
                buf_page = page
                continue
            pieces = _split_long(par, cfg.size) if _words(par) > cfg.size else [par]
            for piece in pieces:
                if buf and _words("\n\n".join(buf + [piece])) > cfg.size:
                    flush(page)
                buf.append(piece)
    if buf and _words("\n\n".join(buf)) > _words(_tail("\n\n".join(buf), cfg.overlap)):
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
    return [
        Chunk(f"{doc.doc_id}#{i}", doc.doc_id, 1, f"rows ({cols})", "\n".join(lines))
        for i, lines in enumerate(chunks)
    ]


def chunk_all(docs: list[Document], cfg: ChunkingConfig) -> list[Chunk]:
    out = []
    for d in docs:
        out.extend(chunk_document(d, cfg))
    return out
