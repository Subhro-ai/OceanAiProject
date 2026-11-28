"""Prompt tournament: several candidate prompts, one eval sample, one winner.

Candidates differ in emphasis (balanced / strict / helpful), everything else
(tools, retrieval, output contract) is shared, so the comparison is about the
prompt alone. Ranking: cases passed, then fewer hallucinations, then fewer
wrong refusals. The winner becomes the baseline the optimizer starts from.
"""

from typing import Callable

from pydantic import BaseModel, Field

from forge.agent.generator import STRATEGIES, write_sections
from forge.agent.spec import AgentSpec
from forge.docs.loader import Document
from forge.evals.generator import EvalCase
from forge.evals.judge import CaseResult, Judge, run_cases
from forge.intake.requirements import Requirements
from forge.llm import LLM
from forge.runtime.agent import Agent


class Entry(BaseModel):
    strategy: str
    passed: int
    n: int
    hallucinations: int
    wrong_refusals: int
    failed_cases: list[str] = Field(default_factory=list)


class TournamentResult(BaseModel):
    entries: list[Entry]
    winner: str
    sample: list[str]


def stratified_sample(cases: list[EvalCase], n: int) -> list[EvalCase]:
    by_kind: dict[str, list[EvalCase]] = {}
    for c in cases:
        by_kind.setdefault(c.kind, []).append(c)
    out: list[EvalCase] = []
    while len(out) < n and any(by_kind.values()):
        for k in sorted(by_kind):
            if by_kind[k] and len(out) < n:
                out.append(by_kind[k].pop(0))
    return out


def _entry(name: str, rs: list[CaseResult]) -> Entry:
    return Entry(
        strategy=name, passed=sum(r.passed for r in rs), n=len(rs),
        hallucinations=sum(bool(r.unsupported_numbers or len(r.unsupported_claims) >= 2) for r in rs if not r.refused),
        wrong_refusals=sum(r.refused != (r.expect == "refuse") for r in rs if r.expect != "clarify_or_answer"),
        failed_cases=[r.case_id for r in rs if not r.passed],
    )


def run_tournament(llm: LLM, judge: Judge, make_agent: Callable[[AgentSpec], Agent], base: AgentSpec,
                   req: Requirements, docs: list[Document], dev: list[EvalCase], n_candidates: int = 3,
                   sample_size: int = 8) -> tuple[AgentSpec, TournamentResult]:
    names = list(STRATEGIES)[:max(1, n_candidates)]
    specs = {names[0]: base}
    for name in names[1:]:
        sections = write_sections(llm, req, docs, temperature=0.3, tag=f"generate:prompt:{name}", strategy=name)
        s = base.model_copy(deep=True)
        s.prompt_sections.update(sections)  # tools and output sections stay identical
        s.provenance = {**s.provenance, "prompt_strategy": name}
        specs[name] = s
    base.provenance = {**base.provenance, "prompt_strategy": names[0]}

    sample = stratified_sample(list(dev), sample_size)
    entries = [_entry(name, run_cases(make_agent(s), judge, sample)) for name, s in specs.items()]
    best = max(entries, key=lambda e: (e.passed, -e.hallucinations, -e.wrong_refusals, e.strategy == names[0]))
    return specs[best.strategy], TournamentResult(entries=entries, winner=best.strategy, sample=[c.id for c in sample])
