import json

from forge.agent.spec import AgentSpec
from forge.docs.loader import Document
from forge.runtime.agent import Agent
from forge.runtime import agent as runtime_mod
from tests.fakes import ScriptedLLM
from tests.test_index import BagOfWordsEmbedder

LEAVE = "1. Annual Leave\n\nShore staff accrue 24 days of annual leave per year. Requests go through the HR portal."
ROWS = [{"part_no": "P-100", "name": "Fuel injector", "price_usd": "420.50"}]


def _patch_index(monkeypatch):
    real = runtime_mod.Index

    class _Idx(real):
        def __init__(self, chunks, embedder=None):
            super().__init__(chunks, BagOfWordsEmbedder())

    runtime_mod._INDEX_CACHE.clear()
    monkeypatch.setattr(runtime_mod, "Index", _Idx)


def build(replies, monkeypatch, tools=("calculator", "csv_lookup")):
    _patch_index(monkeypatch)
    docs = [
        Document("leave.md", "md", [(1, LEAVE)]),
        Document("parts.csv", "csv", [(1, "part_no: P-100; name: Fuel injector; price_usd: 420.50")],
                 table=ROWS, columns=list(ROWS[0])),
    ]
    spec = AgentSpec(name="t", description="d", prompt_sections={"role": "You help."}, tools=list(tools), docs_dir=".")
    seq = iter(replies)
    llm = ScriptedLLM({"agent:answer": lambda m: next(seq)})
    return Agent(spec, llm, docs=docs), llm


def final(answer, cites, refused=False):
    return json.dumps({"answer": answer, "citations": cites, "refused": refused, "confidence": "high"})


def test_grounded_answer_verified(monkeypatch):
    agent, _ = build([final("You get 24 days.", [{"doc": "leave.md", "quote": "accrue 24 days of annual leave"}])], monkeypatch)
    a = agent.answer("How much annual leave?")
    assert a.citations[0].verified and a.contract_errors == []


def test_tool_loop_and_table_citation(monkeypatch):
    agent, llm = build([
        '{"tool": "csv_lookup", "args": {"query": "P-100"}}',
        '{"tool": "calculator", "args": {"expression": "3 * 420.50"}}',
        final("3 injectors cost 1261.5 USD.", [{"doc": "parts.csv", "quote": "part_no: P-100; price_usd: 420.50"}]),
    ], monkeypatch)
    a = agent.answer("What do 3 P-100 cost?")
    assert [t.name for t in a.tool_calls] == ["csv_lookup", "calculator"]
    assert a.tool_calls[1].result == "1261.5"
    assert a.citations[0].verified
    assert "Tool result (calculator)" in llm.calls[-1][1]


def test_unattached_tool_refused(monkeypatch):
    agent, _ = build([
        '{"tool": "weather", "args": {"location": "Oslo"}}',
        final("I can't help with that from the documents I have.", [], refused=True),
    ], monkeypatch, tools=())
    a = agent.answer("Weather in Oslo?")
    assert "not available" in a.tool_calls[0].result
    assert "called unattached tool weather" in a.contract_errors
    assert a.refused


def test_contract_violations_flagged(monkeypatch):
    agent, _ = build(["Sure! 24 days I think.", "still not json"], monkeypatch)
    a = agent.answer("How much leave?")
    assert "output is not a JSON object" in a.contract_errors
    assert "no citation to a provided passage" in a.contract_errors


def test_invented_citation(monkeypatch):
    agent, _ = build([final("30 days.", [{"doc": "benefits.pdf", "quote": "staff get 30 days"}])], monkeypatch)
    a = agent.answer("How much leave?")
    assert not a.citations[0].known_doc
    assert "cites a document that was not provided" in a.contract_errors


def test_live_tool_can_be_cited(monkeypatch):
    agent, _ = build([
        '{"tool": "calculator", "args": {"expression": "6 * 7"}}',
        final("It is 42.", [{"doc": "calculator: 6 * 7", "quote": "42"}]),
    ], monkeypatch)
    a = agent.answer("What is 6 times 7?")
    assert a.citations[0].known_doc
    assert a.contract_errors == []


def test_native_tool_call_shape_is_understood(monkeypatch):
    agent, _ = build([
        '{"name": "csv_lookup", "arguments": {"query": "P-100"}}',
        '{"function": {"name": "calculator", "arguments": "{\\"expression\\": \\"2 * 420.50\\"}"}}',
        final("2 injectors cost 841 USD.", [{"doc": "parts.csv", "quote": "part_no: P-100; price_usd: 420.50"}]),
    ], monkeypatch)
    a = agent.answer("What do 2 P-100 cost?")
    assert [t.name for t in a.tool_calls] == ["csv_lookup", "calculator"]
    assert a.tool_calls[1].result == "841"
    assert a.contract_errors == []



def test_files_with_the_same_name_do_not_share_an_index(monkeypatch):
    _patch_index(monkeypatch)
    spec = AgentSpec(name="t", description="d", prompt_sections={}, docs_dir=".")

    def agent(text):
        return Agent(spec, ScriptedLLM({}), docs=[Document("policy.md", "md", [(1, text)])])

    leave, gates, again = agent("Annual leave is 24 days."), agent("Gate passes close at 1700."), agent("Annual leave is 24 days.")
    assert [c.text for c in gates.index.chunks] == ["Gate passes close at 1700."]
    assert again.index is leave.index  # identical passages are still embedded only once
