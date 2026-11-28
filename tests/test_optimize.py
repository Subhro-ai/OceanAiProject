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
