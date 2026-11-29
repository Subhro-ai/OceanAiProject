"""Checks every must-answer topic against the documents before an agent is built.

The LLM gives a verdict, but it isn't taken on its word:
- its supporting quote must actually appear in one of the retrieved passages
- the passages it cites must be ones we showed it
- if retrieval similarity is very low, a 'supported' verdict is downgraded
Topics that end up unsupported move to must_refuse, so the generated agent
declines them instead of improvising.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

from forge.intake.requirements import Requirements, Topic
from forge.llm import LLM
from forge.prompts import render
from forge.rag.index import Index, RetrievalConfig
from forge.textmatch import quote_in
from forge.tools.registry import serving_tool

# bge-small cosine similarity; unrelated text sits around 0.4-0.5, real matches 0.6+
SIM_FLOOR = 0.52


class Verdict(BaseModel):
    verdict: Literal["supported", "partial", "unsupported"]
    covered: str = ""
    missing: str = ""
    quote: str = ""
    evidence: list[str] = Field(default_factory=list)


class TopicCheck(BaseModel):
    topic: str
    llm_verdict: str
    final: str
    max_similarity: float
    quote_found: bool
    evidence: list[str]
    reasons: list[str]


def check_topic(llm: LLM, index: Index, topic: Topic, k: int = 6) -> TopicCheck:
    # broad topics ("travel approval, class limits, hotel caps, per diem...") need each part retrieved
    aspects = [a.strip() for a in re.split(r",|;|\band\b", topic.description) if len(a.split()) >= 2][:5]
    queries = [(f"{topic.name}: {topic.description}", k), (topic.name, k)] + [(f"{topic.name} {a}", 3) for a in aspects]
    k = k + 2 * min(len(aspects), 2)
    hits = {}
    for q, kk in queries:
        for h in index.search(q, RetrievalConfig(k=kk)):
            if h.chunk.chunk_id not in hits or h.dense_sim > hits[h.chunk.chunk_id].dense_sim:
                hits[h.chunk.chunk_id] = h
    ranked = sorted(hits.values(), key=lambda h: -h.dense_sim)[:k]
    max_sim = max((h.dense_sim for h in ranked), default=0.0)

    passages = "\n\n".join(f"<passage id=\"{h.chunk.chunk_id}\">\n{h.chunk.as_context()}\n</passage>" for h in ranked)
    v = llm.json("critic", [{"role": "user", "content": render(
        "groundability", topic=topic.name, description=topic.description, passages=passages,
    )}], schema=Verdict, tag=f"ground:{topic.name}")

    shown = {h.chunk.chunk_id for h in ranked}
    evidence = [e for e in v.evidence if e in shown]
    found = quote_in(v.quote, [h.chunk.text for h in ranked]) if v.quote else False

    final, reasons = v.verdict, []
    if v.verdict != "unsupported":
        if not found:
            reasons.append("supporting quote not found in the passages")
        if not evidence:
            reasons.append("cited no passage that was actually shown")
        if not found and not evidence:
            final = "unsupported"  # claimed support but could prove none of it
        elif (not found or not evidence) and final == "supported":
            final = "partial"
        if max_sim < SIM_FLOOR and final == "supported":
            final = "partial"
            reasons.append(f"retrieval similarity only {max_sim:.2f}")
    if v.missing and final == "supported":
        reasons.append(f"model noted missing: {v.missing}")

    return TopicCheck(
        topic=topic.name, llm_verdict=v.verdict, final=final, max_similarity=round(max_sim, 3),
        quote_found=found, evidence=evidence,
        reasons=reasons + ([f"missing: {v.missing}"] if v.missing and final != "supported" else []),
    )


def apply_groundability(llm: LLM, index: Index, req: Requirements) -> list[TopicCheck]:
    checks = []
    kept, gaps = [], []
    for t in req.must_answer:
        c = check_topic(llm, index, t)
        if c.final == "unsupported" and (tool := serving_tool(f"{t.name} {t.description}")):
            # a forecast is never in the documents; that's what the tool is for
            c.final = "tool"
            c.reasons = [f"not in the documents; the {tool} tool provides it"]
        checks.append(c)
        t.support = c.final
        t.evidence = c.evidence
        t.note = "; ".join(c.reasons)
        (gaps if c.final == "unsupported" else kept).append(t)

    req.must_answer = kept
    req.gaps = gaps
    _refuse_gaps(req)
    return checks


def settle_tool_topics(req: Requirements, attached: list[str]) -> list[str]:
    """A topic kept only because a tool could answer it becomes a gap if that tool wasn't attached."""
    dropped = []
    for t in list(req.must_answer):
        if t.support == "tool" and serving_tool(f"{t.name} {t.description}") not in attached:
            t.support = "unsupported"
            t.note = "not in the documents, and no tool that provides it was attached"
            req.must_answer.remove(t)
            req.gaps.append(t)
            dropped.append(t.name)
    if dropped:
        _refuse_gaps(req)
    return dropped


def _refuse_gaps(req: Requirements):
    refuse_names = {r.name.lower() for r in req.must_refuse}
    for g in req.gaps:
        if g.name.lower() not in refuse_names:
            req.must_refuse.append(Topic(
                name=g.name,
                description=f"Requested in the brief, but the documents do not cover it. {g.description}",
                note="added by groundability guard",
            ))
