"""Factory vs human: run a hand-written agent through the same eval set and judge as the factory's agent."""

import json
from collections import Counter
from pathlib import Path

from forge.agent.spec import AgentSpec
from forge.evals.generator import EvalSet
from forge.evals.judge import CaseResult, Judge, run_cases
from forge.evals.scorecard import scorecard
from forge.llm import LLM
from forge.optimize.critic import classify
from forge.runtime.agent import Agent


def _factory_results(run: Path) -> list[CaseResult]:
    its = [json.loads(x) for x in (run / "iterations.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    best = max([it["n"] for it in its if it["kept"]] or [0])
    rows = json.loads((run / "results" / f"dev_iter{best}.json").read_text(encoding="utf-8"))
    rows += json.loads((run / "results" / "holdout_final.json").read_text(encoding="utf-8"))
    return [CaseResult.model_validate(r) for r in rows]


def compare(run: Path, other: Path, emit=lambda r: None) -> Path:
    es = EvalSet.model_validate_json((run / "evals.json").read_text(encoding="utf-8"))
    spec = AgentSpec.load(other)
    llm = LLM(trace_path=run / "trace.jsonl")
    human = run_cases(Agent(spec, llm), Judge(llm), es.cases, on_result=emit)
    (run / "results" / "human_baseline.json").write_text(json.dumps([r.model_dump() for r in human], indent=2), encoding="utf-8")
    factory = _factory_results(run)

    f_sc, h_sc = scorecard(factory, "factory"), scorecard(human, "hand-written")
    f_by, h_by = {r.case_id: r for r in factory}, {r.case_id: r for r in human}
    cases = {c.id: c for c in es.cases}

    o = ["# Factory vs hand-written agent", "",
         f"Same {len(es.cases)} generated cases, same runtime, same judge. The hand-written agent is `{other.as_posix()}`: "
         f"{spec.description}", "",
         "| | factory | hand-written |", "|---|---|---|"]
    for label, a, b in [("all cases", f_sc.overall, h_sc.overall), ("dev", f_sc.dev, h_sc.dev), ("holdout", f_sc.holdout, h_sc.holdout)]:
        o.append(f"| {label} | {a.passed}/{a.n} ({a.rate:.0%}) | {b.passed}/{b.n} ({b.rate:.0%}) |")
    for k, label in [("fact_recall", "key facts stated"), ("correct_refusals", "declined when it should"),
                     ("false_refusals", "declined answerable questions"), ("hallucination_rate", "unsupported content"),
                     ("citation_verified", "verified quotes")]:
        fv, hv = f_sc.metrics.get(k), h_sc.metrics.get(k)
        o.append(f"| {label} | {'n/a' if fv is None else f'{fv:.0%}'} | {'n/a' if hv is None else f'{hv:.0%}'} |")

    o += ["", "## By kind of question", "", "| kind | factory | hand-written |", "|---|---|---|"]
    for k in sorted(f_sc.by_kind):
        a, b = f_sc.by_kind[k], h_sc.by_kind.get(k)
        o.append(f"| {k} | {a.passed}/{a.n} | {b.passed if b else 0}/{b.n if b else 0} |")

    groups = {"factory wins": [], "human wins": [], "both fail": []}
    for cid in cases:
        f, h = f_by.get(cid), h_by.get(cid)
        if not f or not h:
            continue
        if f.passed and not h.passed:
            groups["factory wins"].append((cid, h))
        elif h.passed and not f.passed:
            groups["human wins"].append((cid, f))
        elif not f.passed and not h.passed:
            groups["both fail"].append((cid, f))
    for title, items in groups.items():
        o += ["", f"## {title.capitalize()} ({len(items)})", ""]
        if title != "both fail":
            loser = "hand-written" if title == "factory wins" else "factory"
            cats = Counter(classify(r)[0] for _, r in items)
            if cats:
                o.append(f"Why the {loser} agent lost these: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in cats.items()) + ".")
                o.append("")
        for cid, r in items:
            o.append(f"- `{cid}` {cases[cid].question}  \n  {classify(r)[1]}")
    out = run / "factory_vs_human.md"
    out.write_text("\n".join(o) + "\n", encoding="utf-8")
    return out
