"""The whole factory, start to finish, writing every artifact into the run directory.

Used by `forge build` and by the web server; progress goes out through `emit`.
"""

import json
import time
from pathlib import Path
from typing import Callable

from forge.agent.generator import generate_agent
from forge.agent.spec import AgentSpec, portable_path
from forge.docs import load_folder, separate_brief
from forge.evals.audit import run_audit
from forge.evals.generator import build_evals
from forge.evals.judge import Judge
from forge.evals.scorecard import scorecard
from forge.intake.groundability import apply_groundability
from forge.intake.interviewer import AskFn, auto_answer, interview
from forge.intake.profile import profile_documents
from forge.intake.requirements import Requirements
from forge.llm import LLM, BudgetExceeded
from forge.optimize.loop import Budget, optimize
from forge.optimize.tournament import run_tournament
from forge.rag.chunker import ChunkingConfig, chunk_all
from forge.rag.index import Index
from forge.report import write_partial_report, write_report
from forge.runtime.agent import Agent

Emit = Callable[[str, dict], None]
ApproveFn = Callable[[Requirements], Requirements]


def _write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(data, "model_dump_json"):
        path.write_text(data.model_dump_json(indent=2), encoding="utf-8")
    elif isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


class Incomplete(RuntimeError):
    """The run stopped after an agent had been generated. The agent and a partial report are on disk."""

    def __init__(self, reason: str, out: Path):
        super().__init__(f"{reason}. The agent and a partial report are in {out}")
        self.reason, self.out = reason, out


def build(
    brief: str,
    docs_dir: Path,
    out: Path,
    ask: AskFn = auto_answer,
    approve: ApproveFn | None = None,
    budget: Budget | None = None,
    seed: int = 7,
    tournament: int = 0,
    emit: Emit = lambda kind, data: None,
) -> dict:
    """Run the whole factory. Once an agent exists, a run that can't finish (daily limit, budget,
    a crash) still leaves that agent on disk with a report of how far it got."""
    progress = {"stage": "intake", "spec": None, "evals": False, "looped": False, "scored": False, "graded": []}

    def track(kind, data):
        if kind == "stage" and data["status"] == "start":
            progress["stage"] = data["name"]
        elif kind == "case" and data["label"] == "iter0":
            progress["graded"].append(data)
        emit(kind, data)

    try:
        return _run(brief, docs_dir, out, ask, approve, budget, seed, tournament, track, progress)
    except Exception as e:
        if progress["spec"] is None:
            raise
        reason = str(e) if isinstance(e, BudgetExceeded) else f"{type(e).__name__}: {e}"
        _keep_partial(out, progress, reason)
        raise Incomplete(reason, out) from e


def _keep_partial(out: Path, progress: dict, reason: str):
    # left over from an earlier run in the same folder, these would describe a different agent
    stale = [] if progress["scored"] else [out / "scorecard.json", out / "judge_audit.json"]
    if not progress["looped"]:
        stale += [out / "iterations.jsonl", out / "final_diagnoses.json", *(out / "results").glob("*.json")]
    if not progress["evals"]:
        stale.append(out / "evals.json")
    for path in stale:
        path.unlink(missing_ok=True)
    progress["spec"].save(out / "agent.json")
    write_partial_report(out, progress["stage"], reason, progress["graded"])


def _run(brief, docs_dir, out, ask, approve, budget, seed, tournament, emit, progress) -> dict:
    t_start = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    budget = budget or Budget()
    # hard stop a little above the soft budget so a run can't overshoot by much mid-iteration
    llm = LLM(trace_path=out / "trace.jsonl",
              max_tokens_budget=int(budget.max_tokens * 1.15) if budget.max_tokens else None)

    def stage(name, status="start", **data):
        emit("stage", {"name": name, "status": status, "tokens": llm.usage.tokens, **data})

    stage("intake")
    documents, skipped = load_folder(docs_dir)
    documents, brief_copies = separate_brief(documents, brief)
    skipped += [f"{name}: same text as the brief, not used as a source" for name in brief_copies]
    if not documents:
        raise RuntimeError(f"no usable documents in {docs_dir}")
    profiles = profile_documents(documents, llm)
    req = interview(llm, brief, profiles, ask=ask)
    stage("intake", "done", questions=len(req.interview), skipped=skipped)

    stage("groundability")
    checks = apply_groundability(llm, Index(chunk_all(documents, ChunkingConfig())), req)
    _write(out / "groundability.json", [c.model_dump() for c in checks])
    stage("groundability", "done", checks=[c.model_dump(include={"topic", "final", "reasons"}) for c in checks])

    if approve is not None:
        stage("checkpoint")
        req = approve(req)
        stage("checkpoint", "done", approved_by=req.approved_by)
    else:
        req.approved_by = "nobody (unattended run, requirements were not reviewed)"
    _write(out / "requirements.json", req)
    _write(out / "requirements.md", req.to_markdown())
    _write(out / "run.json", {"docs_dir": portable_path(docs_dir), "seed": seed, "skipped_files": skipped,
                              "ignored_files": brief_copies})

    stage("generate")
    spec = generate_agent(llm, req, documents, docs_dir)
    spec.ignored_files = brief_copies
    spec.save(out / "agents" / "agent.v1.json")
    progress["spec"] = spec
    # tool selection can turn a tool-served topic back into a gap
    _write(out / "requirements.json", req)
    _write(out / "requirements.md", req.to_markdown())
    stage("generate", "done", tools=[t.model_dump() for t in spec.tool_decisions], rationale=spec.config_rationale)

    stage("evals")
    es = build_evals(llm, req, documents, spec.tools, seed=seed)
    _write(out / "evals.json", es)
    progress["evals"] = True
    stage("evals", "done", **es.summary())

    judge = Judge(llm)
    make_agent = lambda s: Agent(s, llm, docs=documents)  # noqa: E731
    if tournament > 1:
        stage("tournament")
        spec, tour = run_tournament(llm, judge, make_agent, spec, req, documents, es.split("dev"), n_candidates=tournament)
        _write(out / "tournament.json", tour)
        spec.save(out / "agents" / "agent.v1.json")
        progress["spec"] = spec
        stage("tournament", "done", winner=tour.winner, entries=[e.model_dump() for e in tour.entries])

    loop = optimize(llm, judge, make_agent, spec, req,
                    es.split("dev"), es.split("holdout"), budget=budget, emit=emit)

    best = loop.best_spec
    best.save(out / "agent.json")
    progress["spec"] = best
    for n, s in loop.specs.items():
        if n:
            s.save(out / "agents" / f"agent.iter{n}.json")
    for n, rs in loop.dev_results.items():
        _write(out / "results" / f"dev_iter{n}.json", [r.model_dump() for r in rs])
    _write(out / "results" / "holdout_baseline.json", [r.model_dump() for r in loop.holdout_baseline])
    _write(out / "results" / "holdout_final.json", [r.model_dump() for r in loop.holdout_final])
    _write(out / "final_diagnoses.json", [d.model_dump() for d in loop.final_diagnoses])
    with (out / "iterations.jsonl").open("w", encoding="utf-8") as f:
        for it in loop.iterations:
            f.write(it.model_dump_json() + "\n")
    progress["looped"] = True

    stage("audit")
    final_dev = next((loop.dev_results[it.n] for it in reversed(loop.iterations) if it.kept), loop.dev_results[0])
    try:
        audit = run_audit(Agent(best, llm, docs=documents), judge, es.cases, final_dev + loop.holdout_final)
        _write(out / "judge_audit.json", audit)
    except Exception as e:  # the audit qualifies the scores; losing it must not lose the run
        audit = None
        stage("audit", "error", error=str(e))
    stage("audit", "done")

    base_sc = scorecard(loop.dev_results[0] + loop.holdout_baseline, "baseline (v1)")
    final_sc = scorecard(final_dev + loop.holdout_final, f"final (v{best.version})", usage=llm.usage.snapshot())
    summary = {
        "baseline": base_sc.model_dump(),
        "final": final_sc.model_dump(),
        "stop_reason": loop.stop_reason,
        "iterations": len(loop.iterations) - 1,
        "minutes": round((time.monotonic() - t_start) / 60, 1),
    }
    _write(out / "scorecard.json", summary)
    progress["scored"] = True
    write_report(out)
    stage("done", "done", baseline=base_sc.line(), final=final_sc.line(), stop_reason=loop.stop_reason)
    return {"loop": loop, "requirements": req, "evals": es, "audit": audit, "scorecards": (base_sc, final_sc),
            "summary": summary, "llm": llm, "checks": checks, "docs": documents}
