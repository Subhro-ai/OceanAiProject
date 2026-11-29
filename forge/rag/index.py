import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
from pydantic import BaseModel, Field
from rank_bm25 import BM25Okapi

from forge.config import ROOT
from forge.rag.chunker import Chunk

EMBED_MODEL = "BAAI/bge-small-en-v1.5"


class RetrievalConfig(BaseModel):
    k: int = Field(5, ge=1, le=20)
    mode: Literal["hybrid", "dense", "bm25"] = "hybrid"
    # weight of the dense ranking in reciprocal-rank fusion; bm25 gets 1 - this
    dense_weight: float = Field(0.5, ge=0, le=1)
    # also return the chunk before/after each hit; helps when an answer straddles a chunk boundary
    expand_neighbors: bool = False
    # rewrite the user question into a search query with the LLM before retrieving
    query_rewrite: bool = False


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class FastEmbedder:
    _model = None

    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = cache_dir or ROOT / ".cache" / "emb"

    @classmethod
    def _get(cls):
        if cls._model is None:
            from fastembed import TextEmbedding

            cls._model = TextEmbedding(EMBED_MODEL, cache_dir=os.getenv("FASTEMBED_CACHE_PATH"))
        return cls._model

    def embed(self, texts: list[str]) -> np.ndarray:
        # embeddings are cached per text so re-chunking in later iterations only embeds new chunks
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        out: list[np.ndarray | None] = [None] * len(texts)
        todo = []
        for i, t in enumerate(texts):
            f = self.cache_dir / (hashlib.sha1(t.encode()).hexdigest() + ".npy")
            if f.exists():
                out[i] = np.load(f)
            else:
                todo.append(i)
        if todo:
            vecs = list(self._get().embed([texts[i] for i in todo], batch_size=32))
            for i, v in zip(todo, vecs):
                v = np.asarray(v, dtype=np.float32)
                np.save(self.cache_dir / (hashlib.sha1(texts[i].encode()).hexdigest() + ".npy"), v)
                out[i] = v
        return _normalize(np.vstack(out)) if out else np.zeros((0, 384), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        v = np.asarray(next(iter(self._get().query_embed(text))), dtype=np.float32)
        return _normalize(v[None, :])[0]


def _normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.clip(n, 1e-9, None)


_TOKEN = re.compile(r"[a-z0-9]+(?:[-_./][a-z0-9]+)*")
_STOP = set(
    "a an the of to in on for and or is are was were be been it this that with as at by from what which who how "
    "do does did can could should would will i we you they he she my our your their me us".split()
)


def tokenize(text: str) -> list[str]:
    # keeps part numbers like "p-100" or "iso-8217" as one token
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


@dataclass
class Hit:
    chunk: Chunk
    score: float
    dense_sim: float
    dense_rank: int | None
    bm25_rank: int | None


class Index:
    def __init__(self, chunks: list[Chunk], embedder: Embedder | None = None):
        if not chunks:
            raise ValueError("cannot build an index with no chunks")
        self.chunks = chunks
        self.embedder = embedder or FastEmbedder()
        self.by_id = {c.chunk_id: i for i, c in enumerate(chunks)}
        # embed the section heading with the text; headings carry a lot of the meaning in policy docs
        self.matrix = self.embedder.embed([f"{c.section}\n{c.text}" if c.section else c.text for c in chunks])
        self.bm25 = BM25Okapi([tokenize(f"{c.doc_id} {c.section} {c.text}") or ["_"] for c in chunks])

    def dense_scores(self, query: str) -> np.ndarray:
        return self.matrix @ self.embedder.embed_query(query)

    def search(self, query: str, cfg: RetrievalConfig | None = None) -> list[Hit]:
        cfg = cfg or RetrievalConfig()
        n = len(self.chunks)
        dense = self.dense_scores(query)
        dense_order = np.argsort(-dense)
        dense_rank = {int(i): r for r, i in enumerate(dense_order)}

        bm = self.bm25.get_scores(tokenize(query) or ["_"])
        bm_order = [i for i in np.argsort(-bm) if bm[i] > 0]
        bm_rank = {int(i): r for r, i in enumerate(bm_order)}

        rrf = np.zeros(n)
        w_d = {"hybrid": cfg.dense_weight, "dense": 1.0, "bm25": 0.0}[cfg.mode]
        w_b = 1.0 - w_d
        for i, r in dense_rank.items():
            rrf[i] += w_d / (60 + r)
        for i, r in bm_rank.items():
            rrf[i] += w_b / (60 + r)

        top = [int(i) for i in np.argsort(-rrf)[: cfg.k]]
        if cfg.expand_neighbors:
            top = self._with_neighbors(top, cfg.k)

        return [
            Hit(self.chunks[i], float(rrf[i]), float(dense[i]), dense_rank.get(i), bm_rank.get(i)) for i in top
        ]

    def _with_neighbors(self, top: list[int], k: int) -> list[int]:
        out: list[int] = []
        for i in top:
            for j in (i, i - 1, i + 1):
                if 0 <= j < len(self.chunks) and j not in out and self.chunks[j].doc_id == self.chunks[i].doc_id:
                    out.append(j)
        # cap so neighbour expansion doesn't blow the context window
        return out[: k * 2]

    def doc_ids(self) -> list[str]:
        return sorted({c.doc_id for c in self.chunks})
