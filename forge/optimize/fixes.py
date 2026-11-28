"""Targeted fixes. Each one changes a single knob or a single prompt section,
never the whole agent, and records what it changed and which failures it is for."""

from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from forge.agent.generator import _mentions
from forge.agent.spec import AgentSpec
from forge.evals.judge import CaseResult
from forge.intake.requirements import Requirements
from forge.llm import LLM
from forge.optimize.critic import Diagnosis
from forge.prompts import render

EDITABLE = ["role", "scope", "grounding", "refusal", "style", "tools"]


class Change(BaseModel):
    category: str
    target: str
    before: Any
    after: Any
    rationale: str
    addresses: list[str] = Field(default_factory=list)


class _Patch(BaseModel):
    text: str
    change: str = ""


def _retrieval_ladder(spec: AgentSpec) -> list[tuple[str, Any, Any, str]]:
    r, c = spec.retrieval, spec.chunking
    steps = []
    if r.k < 10:
        steps.append(("retrieval.k", r.k, min(r.k + 3, 10), "retrieve more passages so the needed one makes the cut"))
    if not r.expand_neighbors:
        steps.append(("retrieval.expand_neighbors", False, True, "include neighbouring chunks; facts can sit just past a chunk boundary"))
    if not r.query_rewrite:
        steps.append(("retrieval.query_rewrite", False, True, "rewrite informal questions into search queries before retrieving"))
    new_w = 0.35 if r.dense_weight > 0.45 else 0.65
    steps.append(("retrieval.dense_weight", r.dense_weight, new_w,
                  "shift the hybrid balance; the missed questions rank the right passage low under the current weighting"))
    if c.size < 400:
        steps.append(("chunking.size", c.size, c.size + 100, "bigger chunks keep a rule together with its numbers and exceptions"))
    return steps


def _set(spec: AgentSpec, target: str, value):
    group, field = target.split(".")
    setattr(getattr(spec, group), field, value)


def retrieval_fix(spec: AgentSpec, tried: set[str], cases: list[str]) -> Change | None:
    for target, before, after, why in _retrieval_ladder(spec):
        if target in tried:
            continue
        _set(spec, target, after)
        return Change(category="retrieval_miss", target=target, before=before, after=after, rationale=why, addresses=cases)
    return None


def _failure_text(results: list[CaseResult], diags: dict[str, Diagnosis]) -> str:
    out = []
    for r in results[:6]:
        d = diags[r.case_id]
        facts = "; ".join(f.fact for f in r.facts) or "none"
        exp = {"refuse": "should DECLINE", "answer": "should ANSWER", "clarify_or_answer": "should answer or ask a clarifying question"}[r.expect]
        out.append(f"- Q: {r.question}\n  {exp}; key facts: {facts}\n  agent said: {r.answer[:300]}\n"
                   f"  problem: {d.detail}" + (f"\n  reviewer: {d.why}" if d.why else ""))
    return "\n".join(out)


def section_fix(llm: LLM, spec: AgentSpec, req: Requirements, section: str, category: str,
                results: list[CaseResult], diags: dict[str, Diagnosis]) -> Change | None:
    current = spec.prompt_sections.get(section, "")
    others = "\n".join(f"[{k}] {v[:300]}" for k, v in spec.prompt_sections.items() if k != section and v and k != "output")
    constraints = ["- Do not invent policy facts, numbers or topics that are not in the current prompt.",
                   "- Keep it under 220 words."]
    if section == "refusal":
        constraints.append("- Keep naming every topic that must be declined: " + "; ".join(t.name for t in req.must_refuse))
    if category == "wrong_refusal" and any(r.expect != "refuse" for r in results):
        constraints.append("- The agent is declining questions its passages DO answer. Make it answer whenever the passages contain the information, even partially, and decline only the listed topics.")
    if category == "hallucination":
        constraints.append("- The agent states numbers or rules that are not in its passages. Require every number, name and rule to be copied from the passages or tool results.")

    try:
        p = llm.json("critic", [{"role": "user", "content": render(
            "fix_section", section=section, current=current or "(empty)", others=others,
            failures=_failure_text(results, diags), constraints="\n".join(constraints),
        )}], schema=_Patch, tag=f"fix:{section}", max_tokens=1500)
    except Exception:
        return None

    new = p.text.strip()
    if not new or new == current.strip():
        return None
    if len(new) > 2.5 * len(current) + 600:
        return None  # a rewrite that big isn't a targeted fix
    if section == "refusal":
        missing = [t.name for t in req.must_refuse if not _mentions(new, t.name)]
        if missing:
            new += "\nAlso decline questions about: " + "; ".join(missing) + "."
    spec.prompt_sections[section] = new
    return Change(category=category, target=f"prompt.{section}", before=current, after=new,
                  rationale=p.change or f"rewrote the {section} section", addresses=[r.case_id for r in results])


def _section_for(category: str, diags: list[Diagnosis]) -> str:
    if category == "wrong_refusal":
        return "refusal"
    if category == "hallucination":
        return "grounding"
    if any("tool" in d.detail for d in diags):
        return "tools"
    votes = Counter(d.section for d in diags if d.section in EDITABLE)
    return votes.most_common(1)[0][0] if votes else "style"


def plan_and_apply(llm: LLM, spec: AgentSpec, req: Requirements, failures: list[CaseResult],
                   diags: list[Diagnosis], tried: set[str], max_changes: int = 2) -> tuple[AgentSpec, list[Change]]:
    """Returns a new spec (the input is untouched) and the changes made to it.
    Works from the most common failure category down; at most `max_changes` per iteration
    so the before/after score can be attributed."""
    new = spec.model_copy(deep=True)
    by_id = {d.case_id: d for d in diags}
    res_by_id = {r.case_id: r for r in failures}
    counts = Counter(d.category for d in diags)
    changes: list[Change] = []

    for category, _ in counts.most_common():
        if len(changes) >= max_changes:
            break
        cat_diags = [d for d in diags if d.category == category]
        ids = [d.case_id for d in cat_diags]
        if category == "retrieval_miss":
            ch = retrieval_fix(new, tried, ids)
        else:
            section = _section_for(category, cat_diags)
            if f"prompt.{section}:{category}" in tried and section != "refusal":
                section = "grounding" if section != "grounding" else "style"
            ch = section_fix(llm, new, req, section, category, [res_by_id[i] for i in ids], by_id)
        if ch:
            changes.append(ch)

    if changes:
        new.version = spec.version + 1
    return new, changes
