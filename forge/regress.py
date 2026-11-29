"""Regression mode: the documents changed, so regenerate the agent and replay the old eval set.

Each old case ends up in one of:
- still passes / still fails
- broke: passed before, fails now, and its expected facts are still in the documents (a real regression)
- stale: its expected facts are no longer in the documents, so the old expectation is outdated, not the agent
- fixed: failed before, passes now
"""

import difflib
import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, Field

from forge.agent.generator import generate_agent
from forge.agent.spec import AgentSpec
from forge.docs import load_folder, separate_brief
from forge.docs.loader import Document
from forge.evals.generator import EvalSet
from forge.evals.judge import CaseResult, Judge, run_cases
from forge.intake.requirements import Requirements
from forge.llm import LLM
from forge.runtime.agent import Agent
from forge.textmatch import fact_in


class DocChange(BaseModel):
    doc_id: str
    status: str  # added / removed / changed / unchanged
    similarity: float | None = None


class CaseDelta(BaseModel):
    case_id: str
    question: str
    before: bool | None
    after: bool
    status: str
    reasons: list[str] = Field(default_factory=list)


class Regression(BaseModel):
    docs: list[DocChange]
    cases: list[CaseDelta]
    counts: dict[str, int]


def _hash(d: Document) -> str:
    return hashlib.sha1(d.text.encode()).hexdigest()


def compare_docs(old: list[Document], new: list[Document]) -> list[DocChange]:
    o, n = {d.doc_id: d for d in old}, {d.doc_id: d for d in new}
    out = []
    for k in sorted(set(o) | set(n)):
        if k not in n:
            out.append(DocChange(doc_id=k, status="removed"))
        elif k not in o:
            out.append(DocChange(doc_id=k, status="added"))
        elif _hash(o[k]) == _hash(n[k]):
            out.append(DocChange(doc_id=k, status="unchanged", similarity=1.0))
        else:
            sim = difflib.SequenceMatcher(None, o[k].text, n[k].text, autojunk=False).quick_ratio()
            out.append(DocChange(doc_id=k, status="changed", similarity=round(sim, 3)))
    return out


def _old_outcomes(old_run: Path) -> dict[str, bool]:
    its = [json.loads(x) for x in (old_run / "iterations.jsonl").read_text(encoding="utf-8").splitlines()]
    best = max([it["n"] for it in its if it["kept"]] or [0])
    out = {}
    for f in (old_run / "results" / f"dev_iter{best}.json", old_run / "results" / "holdout_final.json"):
        if f.exists():
            for r in json.loads(f.read_text(encoding="utf-8")):
                out[r["case_id"]] = r["passed"]
    return out


def run_regression(old_run: Path, new_docs_dir: Path, out: Path, emit=lambda k, d: None) -> Regression:
    out.mkdir(parents=True, exist_ok=True)
    req = Requirements.model_validate_json((old_run / "requirements.json").read_text(encoding="utf-8"))
    es = EvalSet.model_validate_json((old_run / "evals.json").read_text(encoding="utf-8"))
    old_spec = AgentSpec.load(old_run / "agent.json")
    old_docs, _ = load_folder(old_spec.docs_path(), old_spec.ignored_files)
    new_docs, _ = load_folder(new_docs_dir, old_spec.ignored_files)
    new_docs, brief_copies = separate_brief(new_docs, req.brief)
    before = _old_outcomes(old_run)

    llm = LLM(trace_path=out / "trace.jsonl")
    emit("stage", {"name": "regenerate", "status": "start"})
    spec = generate_agent(llm, req, new_docs, new_docs_dir)
    spec.ignored_files = sorted(set(old_spec.ignored_files + brief_copies))
    spec.save(out / "agent.json")

    emit("stage", {"name": "replay", "status": "start"})
    results: list[CaseResult] = run_cases(Agent(spec, llm, docs=new_docs), Judge(llm), es.cases,
                                          on_result=lambda r: emit("case", {"label": "replay", **r.model_dump(
                                              include={"case_id", "passed", "question", "reasons", "kind", "split"})}))
    old_text = [d.text for d in old_docs]
    new_text = [d.text for d in new_docs]
    deltas = []
    for case, r in zip(es.cases, results):
        was = before.get(case.id)
        stale = bool(case.key_facts) and any(any(fact_in(f, t) for t in old_text) for f in case.key_facts) and \
            not all(any(fact_in(f, t) for t in new_text) for f in case.key_facts)
        if stale:
            status = "stale"
        elif was is None:
            status = "pass" if r.passed else "fail"
        elif was and r.passed:
            status = "still passes"
        elif was and not r.passed:
            status = "broke"
        elif not was and r.passed:
            status = "fixed"
        else:
            status = "still fails"
        deltas.append(CaseDelta(case_id=case.id, question=case.question, before=was, after=r.passed,
                                status=status, reasons=r.reasons))

    counts: dict[str, int] = {}
    for d in deltas:
        counts[d.status] = counts.get(d.status, 0) + 1
    reg = Regression(docs=compare_docs(old_docs, new_docs), cases=deltas, counts=counts)
    (out / "regression.json").write_text(reg.model_dump_json(indent=2), encoding="utf-8")
    (out / "results.json").write_text(json.dumps([r.model_dump() for r in results], indent=2), encoding="utf-8")
    (out / "regression.md").write_text(render(reg, old_run, new_docs_dir), encoding="utf-8")
    return reg


def render(reg: Regression, old_run: Path, new_docs: Path) -> str:
    o = ["# Regression report", "", f"Old run: `{old_run.as_posix()}`  ", f"New documents: `{new_docs.as_posix()}`", "",
         "## Documents", "", "| document | change | similarity |", "|---|---|---|"]
    for d in reg.docs:
        o.append(f"| {d.doc_id} | {d.status} | {'' if d.similarity is None else f'{d.similarity:.0%}'} |")
    o += ["", "## Old eval set against the regenerated agent", "",
          ", ".join(f"{v} {k}" for k, v in sorted(reg.counts.items())), ""]
    order = {"broke": 0, "stale": 1, "fixed": 2, "still fails": 3, "still passes": 4}
    o += ["| case | before | after | status | why |", "|---|---|---|---|---|"]
    for c in sorted(reg.cases, key=lambda c: order.get(c.status, 9)):
        b = "-" if c.before is None else ("pass" if c.before else "fail")
        o.append(f"| {c.case_id} | {b} | {'pass' if c.after else 'fail'} | **{c.status}** | {'; '.join(c.reasons)[:120]} |")
    o += ["", "`stale` means the expected facts are no longer in the documents: the eval case needs regenerating, "
          "the agent is not at fault. `broke` means the facts are still there and the agent now gets them wrong."]
    return "\n".join(o) + "\n"
