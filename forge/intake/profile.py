from pydantic import BaseModel, Field

from forge.docs.loader import Document
from forge.llm import LLM
from forge.prompts import render
from forge.rag.chunker import ChunkingConfig, chunk_document


class Digest(BaseModel):
    summary: str
    topics: list[str] = Field(default_factory=list)


class DocProfile(BaseModel):
    doc_id: str
    kind: str
    words: int
    sections: list[str]
    columns: list[str] = Field(default_factory=list)
    rows: int = 0
    summary: str = ""
    topics: list[str] = Field(default_factory=list)

    def describe(self) -> str:
        s = f"- {self.doc_id} ({self.kind}, {self.words} words)"
        if self.columns:
            s += f", table with {self.rows} rows, columns: {', '.join(self.columns)}"
        if self.summary:
            s += f"\n  {self.summary}"
        if self.topics:
            s += f"\n  covers: {', '.join(self.topics)}"
        elif self.sections:
            s += f"\n  sections: {'; '.join(self.sections[:15])}"
        return s


def _sections(doc: Document) -> list[str]:
    seen = []
    for c in chunk_document(doc, ChunkingConfig()):
        if c.section and c.section not in seen:
            seen.append(c.section)
    return seen


def profile_documents(docs: list[Document], llm: LLM | None = None) -> list[DocProfile]:
    out = []
    for d in docs:
        p = DocProfile(
            doc_id=d.doc_id, kind=d.kind, words=d.n_words,
            sections=[] if d.table is not None else _sections(d),
            columns=d.columns, rows=len(d.table or []),
        )
        if llm is not None:
            sample = d.text if d.table is None else "\n".join(d.text.splitlines()[:25])
            words = sample.split()
            try:
                dg = llm.json("interviewer", [{"role": "user", "content": render(
                    "doc_digest", doc_id=d.doc_id, sections="; ".join(p.sections[:20]) or "n/a",
                    text=" ".join(words[:1400]),
                )}], schema=Digest, tag=f"digest:{d.doc_id}")
                p.summary, p.topics = dg.summary, dg.topics[:10]
            except Exception:
                pass  # the deterministic profile is still usable without a digest
        out.append(p)
    return out


def describe_profiles(profiles: list[DocProfile]) -> str:
    return "\n".join(p.describe() for p in profiles)
