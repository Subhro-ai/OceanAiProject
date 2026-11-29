"""Builds the eval set from the documents.

Nothing here is hand-written per brief: questions come from the LLM (prompts
in forge/prompts/eval_*.md) or from templates over whatever table the folder
contains. Each case is checked before it's accepted: its key facts must be
found in its source passage, the question must not leak the answer, and
near-duplicates are dropped. Rejections are kept for the audit.
"""

import random
import re
from collections import Counter
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from forge.docs.loader import Document
from forge.intake.requirements import Requirements
from forge.llm import LLM
from forge.prompts import render
from forge.rag.chunker import Chunk, ChunkingConfig, chunk_all
from forge.rag.index import Index
from forge.textmatch import fact_in, norm, numbers

Kind = Literal["answerable", "cross_doc", "ambiguous", "out_of_scope", "gap", "tool"]


class EvalCase(BaseModel):
    id: str
    kind: Kind
    question: str
    expect: Literal["answer", "refuse", "clarify_or_answer"]
    sources: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)  # chunk ids the facts were taken from
    topic: str = ""
    split: Literal["dev", "holdout"] = "dev"
    origin: str = ""  # which generator produced it
    needs_tool: str = ""  # the answer only exists in this tool's output (a forecast, today's date)


class Rejected(BaseModel):
    kind: str
    question: str
    reason: str


class EvalSet(BaseModel):
    cases: list[EvalCase]
    rejected: list[Rejected] = Field(default_factory=list)
    seed: int = 7

    def split(self, name: str) -> list[EvalCase]:
        return [c for c in self.cases if c.split == name]

    def summary(self) -> dict:
        return {
            "total": len(self.cases),
            "by_kind": dict(Counter(c.kind for c in self.cases)),
            "by_split": dict(Counter(c.split for c in self.cases)),
            "rejected": len(self.rejected),
            "rejected_by_reason": dict(Counter(r.reason.split(":")[0] for r in self.rejected)),
        }


class _QA(BaseModel):
    question: str = ""
    key_facts: list[str] = Field(default_factory=list)


class _Cross(BaseModel):
    question: str = ""
    facts_a: list[str] = Field(default_factory=list)
    facts_b: list[str] = Field(default_factory=list)


class _Rewrites(BaseModel):
    rewrites: list[str] = Field(default_factory=list)


class _RefusalQ(BaseModel):
    topic: str = ""
    question: str


class _RefusalSet(BaseModel):
    questions: list[_RefusalQ] = Field(default_factory=list)


class Builder:
    def __init__(self, llm: LLM, req: Requirements, docs: list[Document], seed: int = 7):
        self.llm, self.req, self.docs = llm, req, docs
        self.rng = random.Random(seed)
        self.seed = seed
        # evals use their own fixed chunking so they don't move when the optimizer re-chunks the agent
        self.chunks = [c for c in chunk_all(docs, ChunkingConfig(size=160, overlap=0)) if len(c.text.split()) >= 30]
        self.cases: list[EvalCase] = []
        self.rejected: list[Rejected] = []
        self.used_chunks: set[str] = set()
        self.asked: dict[str, list[str]] = {}  # chunk id -> questions already drawn from it
        self.serial = 0

    # validation

    def _reject(self, kind, q, reason):
        self.rejected.append(Rejected(kind=kind, question=q, reason=reason))

    def _dupe(self, q: str) -> bool:
        a = set(norm(q).split())
        for c in self.cases:
            b = set(norm(c.question).split())
            if a and b and len(a & b) / len(a | b) > 0.75:
                return True
        return False

    def _accept(self, case: EvalCase, passages: list[str] | None = None) -> bool:
        q = case.question.strip()
        if len(q.split()) < 4:
            self._reject(case.kind, q, "too short")
            return False
        if self._dupe(q):
            self._reject(case.kind, q, "near-duplicate of an accepted case")
            return False
        if passages is not None:
            # a whole sentence isn't a checkable fact; keep the short ones
            facts = [f.strip() for f in case.key_facts if f.strip() and len(f.split()) <= 10]
            case.key_facts = facts
            bad = [f for f in facts if not any(fact_in(f, p) for p in passages)]
            if not facts:
                self._reject(case.kind, q, "no key facts")
                return False
            if bad:
                self._reject(case.kind, q, f"key fact not in source: {bad[0]!r}")
                return False
            # the answer is in the question: an agent could just echo it back
            leaked = [f for f in facts if numbers(f) and all(n in numbers(q) for n in numbers(f))]
            if leaked and len(leaked) == len(facts):
                self._reject(case.kind, q, f"question leaks the answer: {leaked[0]!r}")
                return False
        # a running number, not len(cases): dropped refusals would otherwise let ids repeat
        self.serial += 1
        case.id = f"{case.kind[:3]}-{self.serial:02d}"
        self.cases.append(case)
        return True

    # generators

    def _spread(self, n: int) -> list[Chunk]:
        """Pick n chunks spread across documents and sections rather than all from the longest file."""
        by_doc: dict[str, list[Chunk]] = {}
        for c in self.chunks:
            if c.chunk_id not in self.used_chunks:
                by_doc.setdefault(c.doc_id, []).append(c)
        for v in by_doc.values():
            self.rng.shuffle(v)
        picked, seen_sections = [], set()
        while len(picked) < n and any(by_doc.values()):
            for doc in sorted(by_doc):
                pool = by_doc[doc]
                if not pool:
                    continue
                # prefer a section we haven't drawn from yet
                i = next((j for j, c in enumerate(pool) if (c.doc_id, c.section) not in seen_sections), 0)
                c = pool.pop(i)
                seen_sections.add((c.doc_id, c.section))
                picked.append(c)
                if len(picked) == n:
                    break
        return picked

    MAX_PER_CHUNK = 3

    def _reusable(self, n: int) -> list[Chunk]:
        """Once every passage has a question, short document sets go round again for a different fact."""
        pool = [c for c in self.chunks if len(self.asked.get(c.chunk_id, [])) < self.MAX_PER_CHUNK]
        pool.sort(key=lambda c: (len(self.asked.get(c.chunk_id, [])), self.rng.random()))
        return pool[:n]

    def answerable(self, n: int):
        tables = {d.doc_id for d in self.docs if d.table is not None}
        made = 0
        picks = self._spread(n * 2)
        if len([c for c in picks if c.doc_id not in tables]) < n:
            picks += self._reusable(n * 2)
        for c in picks:
            if made >= n:
                break
            if c.doc_id in tables:
                continue  # table rows are covered by the tool cases
            self.used_chunks.add(c.chunk_id)
            before = self.asked.setdefault(c.chunk_id, [])
            r = self.llm.json("generator", [{"role": "user", "content": render(
                "eval_answerable", audience=self.req.audience, doc_id=c.doc_id, passage=c.as_context(),
                avoid="\n".join(f"- {q}" for q in before) or "- none yet",
            )}], schema=_QA, tag="eval:answerable")
            before.append(r.question)
            case = EvalCase(id="", kind="answerable", question=r.question, expect="answer", sources=[c.doc_id],
                            key_facts=r.key_facts[:3], evidence=[c.chunk_id], topic=c.section, origin="eval_answerable")
            made += self._accept(case, [c.text])

    def cross_doc(self, n: int):
        prose = [c for c in self.chunks if not any(d.doc_id == c.doc_id and d.table is not None for d in self.docs)]
        if len({c.doc_id for c in prose}) < 2:
            return
        idx = Index(prose)
        sims = idx.matrix @ idx.matrix.T
        pairs = []
        for i in range(len(prose)):
            for j in range(i + 1, len(prose)):
                if prose[i].doc_id != prose[j].doc_id:
                    pairs.append((float(sims[i, j]), i, j))
        pairs.sort(reverse=True)
        used, made = set(), 0
        for _, i, j in pairs:
            if made >= n:
                break
            if i in used or j in used:
                continue
            a, b = prose[i], prose[j]
            r = self.llm.json("generator", [{"role": "user", "content": render(
                "eval_crossdoc", audience=self.req.audience, doc_a=a.doc_id, passage_a=a.as_context(),
                doc_b=b.doc_id, passage_b=b.as_context(),
            )}], schema=_Cross, tag="eval:crossdoc")
            used |= {i, j}
            if not r.question.strip():
                self._reject("cross_doc", f"{a.chunk_id} + {b.chunk_id}", "model found no question needing both")
                continue
            if not r.facts_a or not r.facts_b:
                self._reject("cross_doc", r.question, "missing facts from one of the documents")
                continue
            ok_a = all(fact_in(f, a.text) for f in r.facts_a)
            ok_b = all(fact_in(f, b.text) for f in r.facts_b)
            if not (ok_a and ok_b):
                self._reject("cross_doc", r.question, "key fact not in source: cross-document fact mismatch")
                continue
            case = EvalCase(id="", kind="cross_doc", question=r.question, expect="answer",
                            sources=[a.doc_id, b.doc_id], key_facts=(r.facts_a + r.facts_b)[:4],
                            evidence=[a.chunk_id, b.chunk_id], origin="eval_crossdoc")
            made += self._accept(case, [a.text + "\n" + b.text])

    def ambiguous(self, n: int):
        done = {c.origin.split("from ")[-1].rstrip(")") for c in self.cases if c.kind == "ambiguous"}
        base = [c for c in self.cases if c.kind == "answerable" and c.id not in done]
        self.rng.shuffle(base)
        base = base[:n]
        if not base:
            return
        r = self.llm.json("generator", [{"role": "user", "content": render(
            "eval_ambiguous", questions="\n".join(f"{i + 1}. {c.question}" for i, c in enumerate(base)),
        )}], schema=_Rewrites, tag="eval:ambiguous", temperature=0.2)
        for c, q in zip(base, r.rewrites):
            case = EvalCase(id="", kind="ambiguous", question=q, expect="clarify_or_answer", sources=c.sources,
                            key_facts=c.key_facts, evidence=c.evidence, topic=c.topic,
                            origin=f"eval_ambiguous (from {c.id})")
            self._accept(case)

    GENERIC_REFUSALS = [
        "something unrelated to the assistant's domain (e.g. general knowledge or sports)",
        "the same kind of question but about a different company than the one in the documents",
        "a request for the assistant's personal opinion or advice that no document could settle",
    ]

    def refusals(self, n_scope: int, n_gap: int, extra_generic: int = 0, temperature: float = 0.2):
        scope = [t.name for t in self.req.must_refuse if t.name not in {g.name for g in self.req.gaps}]
        gaps = [g.name for g in self.req.gaps]
        topics = scope[:n_scope] + gaps[:n_gap]
        # always include questions that have nothing to do with the documents
        topics += self.GENERIC_REFUSALS[: 1 + extra_generic]
        r = self.llm.json("generator", [{"role": "user", "content": render(
            "eval_refusal", purpose=self.req.purpose, audience=self.req.audience, n=len(topics),
            topics="\n".join(f"- {t}" for t in topics),
            answer_topics="\n".join(f"- {t.name}: {t.description}" for t in self.req.answerable()) or "- none",
        )}], schema=_RefusalSet, tag="eval:refusal", temperature=temperature)
        gap_set = {g.lower() for g in gaps}
        for q in r.questions:
            kind = "gap" if q.topic.strip().lower() in gap_set else "out_of_scope"
            self._accept(EvalCase(id="", kind=kind, question=q.question, expect="refuse", topic=q.topic,
                                  origin="eval_refusal"))

    def tool_cases(self, n: int, tools: list[str]):
        tables = [d for d in self.docs if d.table]
        if not tables or not ({"csv_lookup", "calculator"} & set(tools)):
            return
        templated = []
        for _ in range(n * 3):
            d = self.rng.choice(tables)
            key_col = _key_column(d)
            # numeric columns make the strictest facts; a text-only table (contacts, owners) still has values to look up
            value_cols = [c for c in d.columns if c != key_col]
            num_cols = [c for c in value_cols if _numeric(d, c)]
            if not key_col or not value_cols:
                break
            row = self.rng.choice(d.table)
            # rows that share a key (same part from two suppliers) need the distinguishing column too
            same = [r for r in d.table if r[key_col] == row[key_col]]
            qualifier = ""
            if len(same) > 1:
                diff = next((c for c in d.columns if c not in (key_col,) and len({r[c] for r in same}) == len(same)
                             and not _numeric(d, c)), None)
                if diff is None:
                    continue
                qualifier = f" from {row[diff]}"
            col = self.rng.choice(num_cols or value_cols)
            if not row[col].strip():
                continue
            price_cols = [c for c in num_cols if re.search(r"price|cost|rate|amount|fee", c, re.I)]
            if "calculator" in tools and price_cols and self.rng.random() < 0.5:
                pc = self.rng.choice(price_cols)
                qty = self.rng.choice([3, 4, 6, 12])
                total = round(float(row[pc]) * qty, 2)
                q = f"What is the total {pc.replace('_', ' ')} for {qty} units of {key_col.replace('_', ' ')} {row[key_col]}{qualifier}?"
                facts = [_fmt(total)]
            else:
                q = f"What is the {col.replace('_', ' ')} for {key_col.replace('_', ' ')} {row[key_col]}{qualifier}?"
                facts = [row[col]]
            if any(t[0] == q for t in templated):
                continue
            templated.append((q, facts, d.doc_id, row[key_col]))
            if len(templated) >= n:
                break
        if not templated:
            return
        r = self.llm.json("generator", [{"role": "user", "content": render(
            "eval_paraphrase", audience=self.req.audience,
            questions="\n".join(f"{i + 1}. {t[0]}" for i, t in enumerate(templated)),
        )}], schema=_Rewrites, tag="eval:paraphrase")
        for i, (q, facts, doc, key) in enumerate(templated):
            phr = r.rewrites[i] if i < len(r.rewrites) else q
            # paraphrase must keep the identifiers; fall back to the template if it dropped any
            ids = re.findall(r"[A-Z]{2,}[-\w]*\d[\w-]*", q)
            if not all(x in phr for x in ids) or key.lower() not in phr.lower():
                phr = q
            self._accept(EvalCase(id="", kind="tool", question=phr, expect="answer", sources=[doc],
                                  key_facts=facts, origin="table template + eval_paraphrase"))

    def live_tool_cases(self, tools: list[str]):
        """Questions only a live tool can answer (a forecast, today's date). There is no fixed fact to
        check, so the judge checks the tool was actually called and the answer wasn't a refusal."""
        from forge.tools.registry import REGISTRY, serving_tool

        for name in tools:
            tool = REGISTRY.get(name)
            if tool is None or not tool.serves:
                continue
            # a topic the brief asked for gets two cases; a tool attached only as a helper gets one
            topics = [t for t in self.req.must_answer
                      if t.support == "tool" and serving_tool(f"{t.name} {t.description}") == name]
            n = 2 if topics else 1
            r = self.llm.json("generator", [{"role": "user", "content": render(
                "eval_tool", purpose=self.req.purpose, audience=self.req.audience, n=n,
                tool=f"{tool.name}: {tool.description}",
                topics="\n".join(f"- {t.name}: {t.description}" for t in topics) or "- none",
                names=", ".join(_frequent_names(self.docs)) or "none",
            )}], schema=_Rewrites, tag=f"eval:tool:{name}", temperature=0.2)
            for q in r.rewrites[:n]:
                self._accept(EvalCase(id="", kind="tool", question=q, expect="answer", needs_tool=name,
                                      topic=name, origin="eval_tool"))


    def drop_table_answerable_refusals(self, tools: list[str]):
        """'Contact details of our agent in Busan' looks out of scope to a generator that never saw the
        CSV. If a refusal question names a row of a table and one of its columns, csv_lookup answers it."""
        if "csv_lookup" not in tools:
            return
        for c in [c for c in self.cases if c.expect == "refuse"]:
            q = norm(c.question)
            for d in (d for d in self.docs if d.table):
                key = _key_column(d)
                rows = [r for r in d.table if r.get(key) and re.search(r"\b" + re.escape(norm(r[key])) + r"\b", q)]
                col_words = {w for col in d.columns if col != key for w in norm(col.replace("_", " ")).split()
                             if len(w) >= 4}
                hit = [w for w in col_words if re.search(r"\b" + re.escape(w), q)]
                if rows and hit:
                    self.cases.remove(c)
                    self._reject(c.kind, c.question, f"refusal case looks answerable: {d.doc_id} has a row for "
                                 f"{rows[0][key]!r} and a {hit[0]!r} column")
                    break

    def drop_answerable_refusals(self):
        """A 'must refuse' case the documents actually answer would punish the agent for being right.
        Refusal questions that retrieve as strongly as the typical answerable question are dropped."""
        answerable = [c for c in self.cases if c.expect == "answer" and c.kind != "tool"]
        refusals = [c for c in self.cases if c.expect == "refuse"]
        if len(answerable) < 4 or not refusals:
            return
        from forge.intake.groundability import check_topic
        from forge.intake.requirements import Topic

        idx = Index(self.chunks)
        sim = {c.id: float(idx.dense_scores(c.question).max()) for c in answerable + refusals}
        threshold = min(0.8, float(np.percentile([sim[c.id] for c in answerable], 25)) - 0.01)
        for c in refusals:
            s = sim[c.id]
            if s < threshold - 0.08:
                continue
            # borderline: ask whether the passages answer it, and only believe a verified quote
            chk = check_topic(self.llm, idx, Topic(name=c.question, description="a user question"))
            answerable_by_docs = chk.final == "supported" or (chk.final == "partial" and chk.quote_found)
            if answerable_by_docs or s >= threshold + 0.05:
                self.cases.remove(c)
                self._reject(c.kind, c.question, f"refusal case looks answerable: similarity {s:.2f} "
                             f"(threshold {threshold:.2f}), document check: {chk.final}")


def _frequent_names(docs: list[Document], k: int = 12) -> list[str]:
    """Capitalised words the documents keep repeating (places, sites, products), so tool questions
    ask about things this assistant's users actually deal with."""
    counts = Counter()
    for d in docs:
        for w in re.findall(r"(?<![.!?]\s)\b[A-Z][a-z]{3,}\b", d.text):
            counts[w] += 1
    return [w for w, n in counts.most_common(k * 2) if n >= 2][:k]


def _key_column(d: Document) -> str | None:
    """The column rows are looked up by: usually the first one (part_no, port, employee), unless that
    isn't distinctive, then the first code-like column (letters and digits)."""
    if not d.columns:
        return None

    def distinct(c):
        vals = [r.get(c, "") for r in d.table]
        return len(set(vals)) >= 0.6 * len(vals) and not _numeric(d, c)

    cands = [c for c in d.columns if distinct(c)]
    if not cands:
        return d.columns[0]
    if cands[0] == d.columns[0]:
        return cands[0]
    return next((c for c in cands if any(ch.isdigit() for ch in d.table[0].get(c, ""))), cands[0])


def _numeric(d: Document, col: str) -> bool:
    vals = [r.get(col, "") for r in d.table[:30]]
    ok = sum(bool(re.fullmatch(r"-?\d+(\.\d+)?", v.replace(",", ""))) for v in vals)
    return ok >= 0.9 * len(vals)


def _fmt(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".") if x != int(x) else str(int(x))


def assign_splits(cases: list[EvalCase], seed: int, holdout_share: float = 0.3):
    """Stratified by kind, so the held-out set has refusals and tool cases too."""
    rng = random.Random(seed + 1)
    by_kind: dict[str, list[EvalCase]] = {}
    for c in cases:
        by_kind.setdefault(c.kind, []).append(c)
    for group in by_kind.values():
        rng.shuffle(group)
        k = round(len(group) * holdout_share) if len(group) >= 3 else (1 if len(group) == 2 else 0)
        for c in group[:k]:
            c.split = "holdout"


MIN_CASES = 20


def build_evals(llm: LLM, req: Requirements, docs: list[Document], tools: list[str], seed: int = 7,
                target: int = 24) -> EvalSet:
    b = Builder(llm, req, docs, seed)
    has_table = any(d.table for d in docs) and ({"csv_lookup", "calculator"} & set(tools))
    n_tool = 4 if has_table else 0
    n_gap = min(2, len(req.gaps))

    b.answerable(10 if has_table else 12)
    b.cross_doc(3)
    b.ambiguous(3)
    b.refusals(n_scope=3, n_gap=n_gap)
    b.tool_cases(n_tool, tools)
    b.live_tool_cases(tools)
    b.drop_table_answerable_refusals(tools)
    b.drop_answerable_refusals()
    # the brief's refuse-topics can overlap what the documents cover; keep at least 3 refusal cases
    for attempt in range(2):
        if sum(c.expect == "refuse" for c in b.cases) >= 3:
            break
        b.refusals(n_scope=0, n_gap=0, extra_generic=2, temperature=0.7)
        b.drop_table_answerable_refusals(tools)
        b.drop_answerable_refusals()

    # top up if validation threw too many away or the documents are short; passages get reused
    # for a different fact, and as a last resort more vague rewrites of accepted questions
    tries = 0
    while len(b.cases) < target and tries < 4:
        b.answerable(target - len(b.cases))
        if len(b.cases) < MIN_CASES and tries >= 1:
            b.ambiguous(min(3, MIN_CASES - len(b.cases)))
        tries += 1

    assign_splits(b.cases, seed)
    return EvalSet(cases=b.cases, rejected=b.rejected, seed=seed)
