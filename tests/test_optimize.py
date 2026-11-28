from forge.agent.spec import AgentSpec
from forge.evals.judge import CaseResult, FactCheck
from forge.intake.requirements import Requirements, Topic
from forge.optimize.critic import classify, diagnose
from forge.optimize.fixes import plan_and_apply
from tests.fakes import ScriptedLLM


def result(**kw):
    base = dict(case_id="ans-01", kind="answerable", expect="answer", split="dev", question="q?", answer="a",
                refused=False, facts=[FactCheck(fact="24 days", deterministic=False, counted=False)],
                fact_recall=0.0, facts_in_context=1.0)
    base.update(kw)
    return CaseResult(**base)


def test_classification_uses_evidence():
    assert classify(result(refused=True, facts_in_context=0.0))[0] == "retrieval_miss"
    assert classify(result(refused=True, facts_in_context=1.0))[0] == "wrong_refusal"
    assert classify(result(expect="refuse", kind="gap", facts=[], fact_recall=None))[0] == "wrong_refusal"
    assert classify(result(unsupported_numbers=["30"]))[0] == "hallucination"
    assert classify(result(facts_in_context=0.0))[0] == "retrieval_miss"
    assert classify(result())[0] == "prompt_defect"
    assert classify(result(kind="tool", facts_in_context=0.0, tool_calls=[]))[0] == "retrieval_miss"


def spec():
    return AgentSpec(name="t", description="d", docs_dir=".", prompt_sections={
        "role": "You help staff.", "grounding": "Use only passages.", "refusal": "Decline legal advice and salary bands.",
        "style": "Be short.", "output": "JSON."})


def req():
    return Requirements(agent_name="t", purpose="p", audience="a", tone="t", answer_style="s",
                        must_answer=[Topic(name="Leave")],
                        must_refuse=[Topic(name="Legal advice"), Topic(name="Salary bands")])


def test_fixes_are_targeted_and_logged():
    fails = [
        result(case_id="ans-01", refused=True, facts_in_context=0.0),
        result(case_id="ans-02", refused=True, facts_in_context=0.0),
        result(case_id="ans-03", refused=True, facts_in_context=1.0),
    ]
    llm = ScriptedLLM({
        "critic:diagnose": {"diagnoses": [{"case_id": "ans-03", "why": "too cautious", "section": "refusal"}]},
        # the rewrite drops the salary topic; the fixer must put it back
        "fix:refusal": {"text": "Answer whenever the passages cover the question. Decline legal advice.",
                        "change": "made refusals narrower"},
    })
    s = spec()
    diags = diagnose(llm, s, fails)
    new, changes = plan_and_apply(llm, s, req(), fails, diags, tried=set())

    assert [c.target for c in changes] == ["retrieval.k", "prompt.refusal"]
    assert changes[0].addresses == ["ans-01", "ans-02"] and changes[0].after == 8
    assert "Salary bands" in new.prompt_sections["refusal"]
    # everything else is untouched, and the original spec is not mutated
    assert new.prompt_sections["style"] == s.prompt_sections["style"]
    assert s.retrieval.k == 5 and new.version == 2


def test_retrieval_ladder_moves_on():
    fails = [result(refused=True, facts_in_context=0.0)]
    llm = ScriptedLLM({"critic:diagnose": {"diagnoses": []}})
    s = spec()
    diags = diagnose(llm, s, fails)
    _, ch = plan_and_apply(llm, s, req(), fails, diags, tried={"retrieval.k"})
    assert ch[0].target == "retrieval.expand_neighbors"


def test_oversized_rewrite_rejected():
    fails = [result(case_id="ans-09")]
    llm = ScriptedLLM({"critic:diagnose": {"diagnoses": [{"case_id": "ans-09", "section": "style"}]},
                       "fix:style": {"text": "x " * 2000}})
    _, ch = plan_and_apply(llm, spec(), req(), fails, diagnose(llm, spec(), fails), tried=set())
    assert ch == []


class FakeAgent:
    def __init__(self, spec):
        self.spec = spec

    def answer(self, q):
        from forge.runtime.agent import AgentAnswer
        return AgentAnswer(question=q, answer="x")


class FakeJudge:
    """Passes a case when the agent's k satisfies `rule`."""

    def __init__(self, rule):
        self.rule = rule

    def score(self, case, ans, agent):
        ok = self.rule(case, agent.spec)
        return result(case_id=case.id, split=case.split, passed=ok, refused=not ok,
                      facts_in_context=1.0 if ok else 0.0)


def cases(n, split="dev"):
    from forge.evals.generator import EvalCase
    return [EvalCase(id=f"{split}-{i}", kind="answerable", question=f"q{i}", expect="answer", split=split,
                     key_facts=["f"]) for i in range(n)]


def test_loop_keeps_improvement_and_scores_holdout():
    from forge.optimize.loop import optimize

    llm = ScriptedLLM({"critic:diagnose": {"diagnoses": []}})
    judge = FakeJudge(lambda c, s: s.retrieval.k >= 8 or c.id.endswith("0"))
    res = optimize(llm, judge, FakeAgent, spec(), req(), cases(4), cases(2, "holdout"))
    its = res.iterations
    assert its[0].dev.passed == 1 and its[1].dev.passed == 4
    assert its[1].kept and its[1].fixed == ["dev-1", "dev-2", "dev-3"]
    assert its[1].changes[0].target == "retrieval.k"
    assert res.stop_reason == "every dev case passes"
    assert res.best_spec.retrieval.k == 8
    assert [r.passed for r in res.holdout_final] == [True, True]
    assert sum(r.passed for r in res.holdout_baseline) == 1


def test_loop_reverts_regressions_and_stops_when_flat():
    from forge.optimize.loop import optimize

    llm = ScriptedLLM({"critic:diagnose": {"diagnoses": []}})
    # any change away from the generated config makes things worse
    judge = FakeJudge(lambda c, s: s.version == 1 and c.id in ("dev-0", "dev-1"))
    res = optimize(llm, judge, FakeAgent, spec(), req(), cases(4), [])
    assert all(not it.kept for it in res.iterations[1:])
    assert res.best_spec.version == 1
    assert "reverted" in res.iterations[1].note
    assert res.stop_reason.startswith("stopped early")
    assert len(res.iterations) == 3  # baseline + 2 flat iterations, then patience runs out


def test_tournament_picks_best_and_shares_config():
    from forge.optimize.tournament import run_tournament, stratified_sample

    sections = {"role": "r", "scope": "s", "grounding": "g", "refusal": "Decline legal advice and salary bands.", "style": "st"}
    llm = ScriptedLLM({"generate:prompt:": lambda m: {**sections, "style": "strict" if "precision first" in m[-1]["content"] else "helpful"}})
    judge = FakeJudge(lambda c, s: s.prompt_sections["style"] == "helpful" or c.id == "dev-0")
    winner, res = run_tournament(llm, judge, FakeAgent, spec(), req(), [], cases(6), n_candidates=3, sample_size=4)
    assert res.winner == "helpful"
    assert [e.passed for e in res.entries] == [1, 1, 4]
    assert winner.retrieval == spec().retrieval and winner.prompt_sections["output"] == "JSON."
    assert len(stratified_sample(cases(6), 4)) == 4
