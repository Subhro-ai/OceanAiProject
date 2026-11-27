from forge.agent.generator import generate_agent
from forge.agent.spec import AgentSpec
from forge.docs.loader import Document
from forge.intake.requirements import Requirements, Topic
from tests.fakes import ScriptedLLM

LEAVE = "\n".join(
    ["1. Annual Leave", "Staff get 24 days of annual leave a year. " * 8, "2. Sick Leave", "Staff get 12 sick days. " * 8]
)


def req():
    return Requirements(
        agent_name="HR helper", purpose="Answer HR questions.", audience="staff", tone="plain", answer_style="short",
        must_answer=[Topic(name="Annual leave", support="supported"), Topic(name="Sick leave", support="partial")],
        must_refuse=[Topic(name="Legal advice"), Topic(name="Salary bands")],
        gaps=[Topic(name="Salary bands", support="unsupported")],
        brief="answer leave questions",
    )


SECTIONS = {
    "role": "You are HR helper.",
    "scope": "Answer leave questions.",
    "grounding": "Use only the passages.",
    "refusal": "Decline legal advice.",  # forgot the uncovered salary topic
    "style": "Be brief.",
}


def test_generated_spec(tmp_path):
    llm = ScriptedLLM({"generate:tools": {"tools": {"weather": "nice to have"}}, "generate:prompt": SECTIONS})
    llm.settings = type("S", (), {"model": lambda self, r: "fake-model"})()
    docs = [Document("leave.pdf", "pdf", [(1, LEAVE)])]
    spec = generate_agent(llm, req(), docs, tmp_path)

    assert spec.tools == []
    assert "Salary bands" in spec.prompt_sections["refusal"]  # appended by the generator's own check
    assert spec.prompt_sections["tools"] == ""
    assert '"refused": true' in spec.system_prompt
    assert spec.answer_topics == ["Annual leave", "Sick leave"]
    assert spec.retrieval.dense_weight == 0.6

    spec.save(tmp_path / "agent.json")
    again = AgentSpec.load(tmp_path / "agent.json")
    assert again.system_prompt == spec.system_prompt
    assert again.output_contract.schema_["refused"].startswith("boolean")
