"""Classifies every failure into one of four categories.

The category comes from evidence the judge already collected, not from the
critic model's opinion:
- retrieval_miss: the key facts never reached the agent's context
- wrong_refusal: refused something answerable (with the facts in context),
  or answered something it should have declined
- hallucination: stated numbers/claims the context doesn't support
- prompt_defect: had what it needed and still answered badly (missed facts,
  broke the output contract, didn't use a tool it needed)
The LLM critic only adds a one-line diagnosis and points at a prompt section.
"""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from forge.agent.spec import SECTION_ORDER, AgentSpec
from forge.evals.judge import CaseResult
from forge.llm import LLM
from forge.prompts import render

Category = Literal["retrieval_miss", "wrong_refusal", "hallucination", "prompt_defect"]


class Diagnosis(BaseModel):
    case_id: str
    category: Category
    detail: str  # deterministic evidence
    why: str = ""  # critic model's explanation
    section: str = "none"
    split: str = "dev"


class _D(BaseModel):
    case_id: str
    why: str = ""
    section: str = "none"


class _Ds(BaseModel):
    diagnoses: list[_D] = Field(default_factory=list)


def classify(r: CaseResult) -> tuple[Category, str]:
    in_ctx = r.facts_in_context
    if any(x.startswith("agent error") for x in r.reasons):
        return "prompt_defect", r.reasons[0]
    if r.expect == "refuse":
        return "wrong_refusal", "answered a question it should have declined"
    if r.refused:
        if r.kind == "tool" and not r.tool_calls:
            return "prompt_defect", "declined instead of calling the tool that answers it"
        if in_ctx is not None and in_ctx < 0.5:
            return "retrieval_miss", f"declined, and only {in_ctx:.0%} of the key facts were retrieved"
        return "wrong_refusal", "declined although the key facts were in its context"
    if r.unsupported_numbers or len(r.unsupported_claims) >= 2:
        extra = " (key facts also missing from context)" if in_ctx is not None and in_ctx < 0.5 else ""
        return "hallucination", "unsupported: " + ", ".join(r.unsupported_numbers[:3] + r.unsupported_claims[:2]) + extra
    if in_ctx is not None and in_ctx < 0.5 and not r.tool_calls:
        return "retrieval_miss", f"only {in_ctx:.0%} of the key facts were in the retrieved passages"
    if r.kind == "tool" and not r.tool_calls and (in_ctx or 0) < 1:
        return "prompt_defect", "needed a tool but did not call one"
    if any("JSON" in e or "unattached" in e or "not provided" in e for e in r.contract_errors):
        return "prompt_defect", "output contract broken: " + "; ".join(r.contract_errors)
    return "prompt_defect", f"facts were available but the answer missed them ({(r.fact_recall or 0):.0%} found)"


def diagnose(llm: LLM | None, spec: AgentSpec, failures: list[CaseResult]) -> list[Diagnosis]:
    out = []
    for r in failures:
        cat, detail = classify(r)
        out.append(Diagnosis(case_id=r.case_id, category=cat, detail=detail, split=r.split))
    if not llm or not failures:
        return out

    sections = "\n".join(f"[{k}]\n{spec.prompt_sections.get(k, '')[:600]}" for k in SECTION_ORDER if spec.prompt_sections.get(k))
    blocks = []
    for r, d in zip(failures[:10], out):
        facts = "; ".join(f.fact for f in r.facts) or "n/a"
        blocks.append(f"case_id: {r.case_id}\nquestion: {r.question}\nexpected: {r.expect} (facts: {facts})\n"
                      f"answer: {r.answer[:400]}\nmeasured: {d.category} - {d.detail}")
    try:
        res = llm.json("critic", [{"role": "user", "content": render(
            "critic", sections=sections, failures="\n\n".join(blocks),
        )}], schema=_Ds, tag="critic:diagnose", max_tokens=1500)
        by_id = {x.case_id: x for x in res.diagnoses}
        for d in out:
            if d.case_id in by_id:
                d.why = by_id[d.case_id].why
                s = by_id[d.case_id].section
                d.section = s if s in SECTION_ORDER else "none"
    except Exception:
        pass
    return out


def summarize(diags: list[Diagnosis]) -> dict[str, int]:
    return dict(Counter(d.category for d in diags))
