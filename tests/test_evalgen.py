from forge.docs.loader import Document
from forge.evals.generator import Builder, EvalCase, assign_splits
from forge.intake.requirements import Requirements, Topic
from forge.textmatch import fact_in
from tests.fakes import ScriptedLLM

ROWS = [
    {"part_no": "BW-1", "name": "Injector", "supplier": "Nord", "price_usd": "420.50", "lead_days": "14"},
    {"part_no": "BW-1", "name": "Injector", "supplier": "Kowa", "price_usd": "400.00", "lead_days": "30"},
    {"part_no": "BW-2", "name": "Impeller", "supplier": "Kowa", "price_usd": "1310", "lead_days": "21"},
]


def req():
    return Requirements(agent_name="a", purpose="p", audience="engineers", tone="t", answer_style="s",
                        must_answer=[Topic(name="Parts")], must_refuse=[Topic(name="Legal advice")])


def test_fact_matching():
    assert fact_in("USD 1,245.60", "The price is 1245.6 dollars (USD).")
    assert fact_in("24 days", "you accrue 24 days of leave")
    assert not fact_in("24 days", "you accrue 42 days of leave")
    assert fact_in("Regional HR Director", "write to the regional HR director")


def test_case_validation_rejects_unfounded_and_leaky():
    b = Builder(ScriptedLLM({}), req(), [])
    src = ["Staff accrue 24 days of annual leave per year."]
    ok = EvalCase(id="", kind="answerable", question="How much annual leave do I get?", expect="answer", key_facts=["24 days"])
    invented = EvalCase(id="", kind="answerable", question="How long is paternity leave here?", expect="answer", key_facts=["10 days"])
    leaky = EvalCase(id="", kind="answerable", question="Do I really get 24 days of leave?", expect="answer", key_facts=["24 days"])
    dupe = EvalCase(id="", kind="answerable", question="How much annual leave do I get?", expect="answer", key_facts=["24 days"])
    assert b._accept(ok, src)
    assert not b._accept(invented, src)
    assert not b._accept(leaky, src)
    assert not b._accept(dupe, src)
    reasons = [r.reason for r in b.rejected]
    assert reasons[0].startswith("key fact not in source")
    assert reasons[1].startswith("question leaks the answer")
    assert reasons[2].startswith("near-duplicate")


def test_tool_cases_are_computed_not_guessed():
    doc = Document("parts.csv", "csv", [(1, "")], table=ROWS, columns=list(ROWS[0]))
    llm = ScriptedLLM({"eval:paraphrase": lambda m: {"rewrites": []}})  # paraphraser gives nothing back
    b = Builder(llm, req(), [doc], seed=3)
    b.tool_cases(4, ["csv_lookup", "calculator"])
    assert b.cases
    for c in b.cases:
        assert c.kind == "tool" and c.key_facts
        # shared part numbers are disambiguated by supplier
        if "BW-1" in c.question:
            assert "from Nord" in c.question or "from Kowa" in c.question
        if "total" in c.question:
            qty = int(c.question.split(" for ")[1].split()[0])
            row = next(r for r in ROWS if r["part_no"] in c.question and (r["part_no"] != "BW-1" or r["supplier"] in c.question))
            assert float(c.key_facts[0]) == round(float(row["price_usd"]) * qty, 2)


def test_holdout_split_is_stratified():
    cases = [EvalCase(id=str(i), kind=k, question="q", expect="answer") for i, k in
             enumerate(["answerable"] * 10 + ["out_of_scope"] * 3 + ["tool"] * 1)]
    assign_splits(cases, seed=1)
    hold = [c for c in cases if c.split == "holdout"]
    assert {c.kind for c in hold} == {"answerable", "out_of_scope"}
    assert sum(c.kind == "answerable" for c in hold) == 3


AGENTS = [
    {"port": "Rotterdam", "agent_company": "Van Dijk", "phone": "+31 10 555 0190", "office_hours": "24/7"},
    {"port": "Busan", "agent_company": "Hanbit", "phone": "+82 51 555 0177", "office_hours": "24/7"},
]


def test_text_only_table_still_gets_lookup_cases():
    doc = Document("agents.csv", "csv", [(1, "")], table=AGENTS, columns=list(AGENTS[0]))
    b = Builder(ScriptedLLM({"eval:paraphrase": {"rewrites": []}}), req(), [doc], seed=1)
    b.tool_cases(3, ["csv_lookup"])
    assert b.cases
    for c in b.cases:
        row = next(r for r in AGENTS if r["port"] in c.question)
        assert c.key_facts[0] in row.values()


def test_refusal_that_the_table_answers_is_dropped():
    doc = Document("agents.csv", "csv", [(1, "")], table=AGENTS, columns=list(AGENTS[0]))
    b = Builder(ScriptedLLM({}), req(), [doc])
    for q in ["Can you give me the phone number of the agent company in Busan?",
              "What is the best season to visit Rotterdam as a tourist?"]:
        b._accept(EvalCase(id="", kind="out_of_scope", question=q, expect="refuse"))
    b.drop_table_answerable_refusals(["csv_lookup"])
    assert [c.question for c in b.cases] == ["What is the best season to visit Rotterdam as a tourist?"]
    assert "agents.csv has a row for 'Busan'" in b.rejected[0].reason


def test_case_ids_stay_unique_after_drops():
    b = Builder(ScriptedLLM({}), req(), [])
    for q in ["first question about something", "second question about another thing"]:
        b._accept(EvalCase(id="", kind="answerable", question=q, expect="answer"))
    b.cases.pop()
    b._accept(EvalCase(id="", kind="answerable", question="third question on a new matter", expect="answer"))
    assert len({c.id for c in b.cases}) == 2
