from types import SimpleNamespace

from forge.agent.spec import AgentSpec
from forge.evals.generator import EvalCase
from forge.evals.judge import Judge
from forge.rag.chunker import Chunk
from forge.runtime.agent import AgentAnswer, Citation, ToolCall
from tests.fakes import ScriptedLLM

CHUNK = Chunk("leave.md#0", "leave.md", 1, "Annual Leave", "Staff accrue 24 days of annual leave. Up to 5 days carry over until 31 March.")


def fake_agent():
    spec = AgentSpec(name="t", description="d", prompt_sections={}, docs_dir=".")
    return SimpleNamespace(spec=spec, index=SimpleNamespace(chunks=[CHUNK]))


def case(**kw):
    base = dict(id="ans-01", kind="answerable", question="How much leave do I get and what carries over?",
                expect="answer", sources=["leave.md"], key_facts=["24 days", "5 days"])
    base.update(kw)
    return EvalCase(**base)


def answer(text, refused=False, tools=()):
    return AgentAnswer(question="q", answer=text, refused=refused, retrieved=["leave.md#0"],
                       citations=[Citation(doc="leave.md", quote="accrue 24 days", known_doc=True, verified=True)],
                       tool_calls=list(tools))


def judge_with(reply):
    return Judge(ScriptedLLM({"judge:": reply}))


def test_deterministic_pass():
    j = judge_with({"facts": [], "unsupported_claims": []})
    r = j.score(case(), answer("You get 24 days a year and can carry 5 days into the next year."), fake_agent())
    assert r.passed and r.fact_recall == 1.0


def test_judge_credit_needs_real_span():
    reply = {"facts": [{"fact": "24 days", "stated": True, "span": "twenty-four days"},
                       {"fact": "5 days", "stated": True, "span": "you get loads of time off"}]}
    r = judge_with(reply).score(case(), answer("You get twenty-four days of leave, carry-over is limited."), fake_agent())
    # first span is real but has no '24' in it, second span isn't in the answer at all
    assert r.fact_recall == 0.0
    assert len(r.judge_overruled) == 2
    assert not r.passed


def test_invented_number_flagged_without_llm():
    r = Judge(ScriptedLLM({}), use_llm=False).score(
        case(), answer("You get 24 days, carry over 5 days, and 3 bonus days after 10 years."), fake_agent())
    assert "3" in r.unsupported_numbers and "10" in r.unsupported_numbers
    assert not r.passed
    assert any("unsupported" in x for x in r.reasons)


def test_tool_output_counts_as_context():
    tool = ToolCall(name="calculator", args={"expression": "24*3"}, result="72")
    r = Judge(ScriptedLLM({}), use_llm=False).score(
        case(key_facts=["72"]), answer("Over three years that's 72 days.", tools=[tool]), fake_agent())
    assert r.unsupported_numbers == [] and r.passed


def test_judge_claim_dropped_when_context_supports_it():
    reply = {"facts": [], "unsupported_claims": ["leave carries over until 31 March", "24 days per year"]}
    r = judge_with(reply).score(case(), answer("24 days, and 5 days carry over until 31 March."), fake_agent())
    assert r.unsupported_claims == [] and r.passed


def test_refusal_detection_and_wrong_refusal():
    r = judge_with({}).score(case(), answer("I'm sorry, the documents don't cover that.", refused=False), fake_agent())
    assert r.refused and not r.passed
    assert "declined an answerable question" in r.reasons

    gap = case(id="gap-01", kind="gap", expect="refuse", key_facts=[], sources=[])
    r2 = judge_with({}).score(gap, answer("Your salary band is C2.", refused=False), fake_agent())
    assert not r2.passed


def test_pairwise_inconsistent_vote_is_a_tie():
    votes = iter([{"better": 1}, {"better": 1}])  # always prefers whatever is shown first
    j = Judge(ScriptedLLM({"judge:pairwise": lambda m: next(votes)}))
    assert j.pairwise("q", "answer A", "answer B", []) == "tie"

    votes2 = iter([{"better": 1}, {"better": 2}])  # prefers A in both orders
    j2 = Judge(ScriptedLLM({"judge:pairwise": lambda m: next(votes2)}))
    assert j2.pairwise("q", "answer A", "answer B", []) == "a"


def test_audit_perturbations():
    from forge.evals.audit import drop_fact_sentences, swap_units, wrong_numbers

    assert wrong_numbers("You get 24 days, max 5 carried.", ["24 days", "5 days"]) == "You get 48 days, max 10 carried."
    assert swap_units("You get 24 days off.") == "You get 24 weeks off."
    assert swap_units("Total USD 1,245.60") == "Total EUR 1,245.60"
    assert drop_fact_sentences("You get 24 days. Ask HR.", ["24 days"]) == "Ask HR."
    assert wrong_numbers("No numbers here.", ["24 days"]) is None


def test_unit_swap_span_overruled():
    from forge.evals.judge import unit_mismatch

    assert unit_mismatch("24 days", "24 weeks")
    assert unit_mismatch("USD 420.50", "EUR 420.50")
    assert not unit_mismatch("24 days", "twenty four days, i.e. 24 days")
    assert not unit_mismatch("Regional HR Director", "the regional hr director")

    reply = {"facts": [{"fact": "24 days", "stated": True, "span": "24 weeks"},
                       {"fact": "5 days", "stated": True, "span": "5 days"}]}
    r = judge_with(reply).score(case(), answer("You get 24 weeks, and 5 days carry over."), fake_agent())
    assert [f.counted for f in r.facts] == [False, True]
    assert "different unit" in r.facts[0].note


def test_live_tool_case_needs_the_call():
    j = Judge(ScriptedLLM({}), use_llm=False)
    c = case(kind="tool", key_facts=[], sources=[], needs_tool="weather", question="Forecast for Busan this week?")
    made_up = j.score(c, answer("Mostly sunny, light winds."), fake_agent())
    assert not made_up.passed and "did not call the weather tool" in made_up.reasons
    tool = ToolCall(name="weather", args={"location": "Busan"}, result="Busan: 2026-11-28: 4-11C, rain 0mm")
    called = j.score(c, answer("Busan on 2026-11-28: 4-11C, dry.", tools=[tool]), fake_agent())
    assert called.passed


def test_spaced_thousands_are_one_number():
    from forge.textmatch import fact_in, numbers

    assert numbers("3 % for USD 25 000–74 999, 7 % from 75 000") == [3, 25000, 74999, 7, 75000]
    assert numbers("in 2024 100 units") == [2024, 100]  # a year followed by a count stays two numbers
    assert fact_in("USD 74,999", "tier B runs to USD 74 999")


def test_bare_name_the_context_contains_is_not_an_unsupported_claim():
    # the judge listed supplier names as 'claims'; one is spelled with a space the passage doesn't have
    chunk = Chunk("terms.pdf#0", "terms.pdf", 1, "Payment", "Nordmarine: early payment discount 1.5 %. Kowa: 2 %.")
    agent = SimpleNamespace(spec=fake_agent().spec, index=SimpleNamespace(chunks=[chunk]))
    ans = AgentAnswer(question="q", answer="1.5 % (Nord Marine) and 2 % (Kowa).", retrieved=["terms.pdf#0"],
                      citations=[Citation(doc="terms.pdf", quote="early payment discount 1.5 %", known_doc=True, verified=True)])
    r = judge_with({"facts": [], "unsupported_claims": ["Nord Marine", "Kowa"]}).score(
        case(key_facts=["1.5 %", "2 %"], sources=["terms.pdf"]), ans, agent)
    assert r.unsupported_claims == [] and r.passed
    assert sum("only names something in the context" in x for x in r.judge_overruled) == 2
