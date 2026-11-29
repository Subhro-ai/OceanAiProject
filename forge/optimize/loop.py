"""Critic-optimizer loop.

Only dev-split failures are shown to the critic. The holdout split is scored
for the baseline and the final agent only, so the report can show whether the
fixes generalise or just fit the dev questions.
"""

import time
from typing import Callable

from pydantic import BaseModel, Field

from forge.agent.spec import AgentSpec
from forge.evals.generator import EvalCase
from forge.evals.judge import CaseResult, Judge, run_cases
from forge.evals.scorecard import Bucket, bucket
from forge.intake.requirements import Requirements
from forge.llm import LLM, BudgetExceeded
from forge.optimize.critic import Diagnosis, diagnose, summarize
from forge.optimize.fixes import Change, plan_and_apply
from forge.runtime.agent import Agent

MAX_ITERATIONS = 3


class Budget(BaseModel):
    max_tokens: int | None = None
    max_minutes: float | None = None
    # stop once this many iterations in a row gain less than `min_gain` dev cases
    patience: int = 1
    min_gain: int = 1


class Iteration(BaseModel):
    n: int
    spec_version: int
    dev: Bucket
    categories: dict[str, int] = Field(default_factory=dict)
    # failures of the best agent so far, as diagnosed before making this iteration's changes
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    fixed: list[str] = Field(default_factory=list)
    broke: list[str] = Field(default_factory=list)
    kept: bool = True
    note: str = ""
    tokens: int = 0
    seconds: float = 0.0


class LoopResult(BaseModel):
    iterations: list[Iteration]
    best_spec: AgentSpec
    baseline_spec: AgentSpec
    dev_results: dict[int, list[CaseResult]]
    specs: dict[int, AgentSpec] = Field(default_factory=dict)  # every candidate, kept or reverted
    stop_reason: str
    final_diagnoses: list[Diagnosis] = Field(default_factory=list)
    holdout_baseline: list[CaseResult] = Field(default_factory=list)
    holdout_final: list[CaseResult] = Field(default_factory=list)


def _passed(rs: list[CaseResult]) -> set[str]:
    return {r.case_id for r in rs if r.passed}


def _hallucinations(rs: list[CaseResult]) -> int:
    return sum(bool(r.unsupported_numbers) for r in rs)


def optimize(
    llm: LLM,
    judge: Judge,
    make_agent: Callable[[AgentSpec], Agent],
    spec: AgentSpec,
    req: Requirements,
    dev: list[EvalCase],
    holdout: list[EvalCase],
    budget: Budget | None = None,
    emit: Callable[[str, dict], None] = lambda kind, data: None,
    max_iterations: int = MAX_ITERATIONS,
) -> LoopResult:
    budget = budget or Budget()
    t_start = time.monotonic()

    def run(s: AgentSpec, cases: list[EvalCase], label: str) -> list[CaseResult]:
        agent = make_agent(s)
        return run_cases(agent, judge, cases,
                         on_result=lambda r: emit("case", {"label": label, "tokens": llm.usage.tokens, **r.model_dump(include={
                             "case_id", "passed", "question", "reasons", "kind", "split"})}))

    def over_budget() -> str | None:
        if budget.max_tokens and llm.usage.tokens >= budget.max_tokens:
            return f"token budget reached ({llm.usage.tokens} >= {budget.max_tokens})"
        if budget.max_minutes and (time.monotonic() - t_start) / 60 >= budget.max_minutes:
            return f"time budget reached ({budget.max_minutes} min)"
        return None

    emit("stage", {"name": "baseline", "status": "start"})
    t0, tok0 = time.monotonic(), llm.usage.tokens
    base_results = run(spec, dev, "iter0")
    iterations = [Iteration(n=0, spec_version=spec.version, dev=bucket(base_results), note="baseline",
                            tokens=llm.usage.tokens - tok0, seconds=round(time.monotonic() - t0, 1))]
    dev_results = {0: base_results}
    specs = {0: spec}
    best_spec, best_results = spec, base_results
    tried: set[str] = set()
    flat = 0
    stop_reason = f"reached the maximum of {max_iterations} iterations"
    emit("iteration", iterations[0].model_dump(exclude={"diagnoses"}))

    for n in range(1, max_iterations + 1):
        failures = [r for r in best_results if not r.passed]
        if not failures:
            stop_reason = "every dev case passes"
            break
        if (why := over_budget()):
            stop_reason = why
            break

        t0, tok0 = time.monotonic(), llm.usage.tokens
        try:
            diags = diagnose(llm, best_spec, failures)
            candidate, changes = plan_and_apply(llm, best_spec, req, failures, diags, tried)
            if not changes:
                stop_reason = "no further targeted fix available for the remaining failures"
                break
            for c in changes:
                tried.add(c.target)
                tried.add(f"{c.target}:{c.category}")
            emit("changes", {"iteration": n, "changes": [c.model_dump(include={"category", "target", "rationale", "addresses"}) for c in changes]})
            results = run(candidate, dev, f"iter{n}")
        except BudgetExceeded as e:
            stop_reason = str(e)
            break

        before, after = _passed(best_results), _passed(results)
        gain = len(after) - len(before)
        better = gain > 0 or (gain == 0 and _hallucinations(results) < _hallucinations(best_results))
        it = Iteration(
            n=n, spec_version=candidate.version, dev=bucket(results), changes=changes,
            diagnoses=diags, categories=summarize(diags),
            fixed=sorted(after - before), broke=sorted(before - after), kept=better,
            note="kept" if better else "reverted: no improvement on dev" if gain == 0 else f"reverted: dev score dropped by {-gain}",
            tokens=llm.usage.tokens - tok0, seconds=round(time.monotonic() - t0, 1),
        )
        iterations.append(it)
        dev_results[n] = results
        specs[n] = candidate
        emit("iteration", it.model_dump(exclude={"diagnoses"}))
        if better:
            best_spec, best_results = candidate, results
        flat = flat + 1 if gain < budget.min_gain else 0
        if flat > budget.patience:
            stop_reason = f"stopped early: {flat} iterations in a row gained less than {budget.min_gain} case(s)"
            break

    # final diagnosis of what still fails, so the report can explain it
    remaining = [r for r in best_results if not r.passed]
    final_diags: list[Diagnosis] = []
    if remaining:
        try:
            final_diags = diagnose(llm, best_spec, remaining)
        except BudgetExceeded:
            final_diags = diagnose(None, best_spec, remaining)

    emit("stage", {"name": "holdout", "status": "start"})
    hold_base, hold_final = [], []
    if holdout:
        try:
            hold_base = run(spec, holdout, "holdout-baseline")
            hold_final = hold_base if best_spec is spec else run(best_spec, holdout, "holdout-final")
        except BudgetExceeded as e:
            stop_reason += f"; holdout incomplete ({e})"

    return LoopResult(iterations=iterations, best_spec=best_spec, baseline_spec=spec, dev_results=dev_results,
                      specs=specs, stop_reason=stop_reason, final_diagnoses=final_diags, holdout_baseline=hold_base, holdout_final=hold_final)
