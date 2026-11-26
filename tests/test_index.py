import hashlib

import numpy as np

from forge.rag.chunker import Chunk
from forge.rag.index import Index, RetrievalConfig, tokenize


class BagOfWordsEmbedder:
    """Deterministic stand-in for the real model so tests don't download weights."""

    dim = 256

    def _vec(self, text):
        v = np.zeros(self.dim, dtype=np.float32)
        for t in tokenize(text):
            v[int(hashlib.md5(t.encode()).hexdigest(), 16) % self.dim] += 1
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts):
        return np.vstack([self._vec(t) for t in texts])

    def embed_query(self, text):
        return self._vec(text)


CHUNKS = [
    Chunk("leave.md#0", "leave.md", 1, "Annual Leave", "Shore staff accrue 24 days of annual leave per year."),
    Chunk("leave.md#1", "leave.md", 1, "Sick Leave", "Employees get 12 days of paid sick leave with a certificate."),
    Chunk("leave.md#2", "leave.md", 1, "Carry over", "Up to 5 unused days may be carried into the next year."),
    Chunk("parts.csv#0", "parts.csv", 1, "rows", "part_no: P-100; name: Fuel injector; price_usd: 420.50"),
    Chunk("travel.md#0", "travel.md", 1, "Per diem", "Travel per diem is 60 USD per day for domestic trips."),
]


def index():
    return Index(CHUNKS, embedder=BagOfWordsEmbedder())


def test_tokenize_keeps_part_numbers():
    assert "p-100" in tokenize("What is the price of P-100?")
    assert "what" not in tokenize("What is it")


def test_exact_identifier_found_by_bm25():
    hits = index().search("price of P-100", RetrievalConfig(k=1, mode="bm25"))
    assert hits[0].chunk.chunk_id == "parts.csv#0"


def test_hybrid_ranks_relevant_first():
    hits = index().search("how many sick leave days", RetrievalConfig(k=2))
    assert hits[0].chunk.chunk_id == "leave.md#1"


def test_k_respected():
    assert len(index().search("leave", RetrievalConfig(k=3))) == 3


def test_neighbors_stay_in_document():
    hits = index().search("sick leave certificate", RetrievalConfig(k=1, expand_neighbors=True))
    ids = [h.chunk.chunk_id for h in hits]
    assert ids[0] == "leave.md#1"
    assert set(ids) == {"leave.md#0", "leave.md#1"}  # #2 dropped by the k*2 cap, never parts.csv


def test_dense_sim_reported():
    hits = index().search("per diem domestic travel", RetrievalConfig(k=1))
    assert hits[0].chunk.doc_id == "travel.md"
    assert 0 < hits[0].dense_sim <= 1.0001
