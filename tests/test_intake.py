from forge.intake.interviewer import interview
from forge.intake.profile import DocProfile
from tests.fakes import ScriptedLLM

PROFILES = [DocProfile(doc_id="leave.pdf", kind="pdf", words=900, sections=["1. Annual Leave"])]

DRAFT = {
    "agent_name": "HR helper",
    "purpose": "Answer leave questions.",
    "audience": "shore staff",
    "tone": "plain",
    "answer_style": "short",
    "must_answer": [{"name": "Annual leave", "description": "days"}, {"name": "annual leave", "description": "dup"}],
    "must_refuse": [{"name": "Legal advice", "description": ""}],
    "data_needs": [],
    "assumptions": [],
}


def questions(n):
    return {"questions": [{"question": f"Question {i}?", "why": "w", "default": f"default {i}"} for i in range(n)]}


def test_question_cap_and_defaults():
    llm = ScriptedLLM({"interview:questions": questions(8), "interview:requirements": DRAFT})
    asked = []

    def ask(q, d):
        asked.append(q)
        return "custom answer" if q == "Question 0?" else ""

    req = interview(llm, "brief text", PROFILES, ask=ask)
    assert len(asked) == 5
    assert req.interview[0].answer == "custom answer" and not req.interview[0].defaulted
    assert req.interview[1].answer == "default 1" and req.interview[1].defaulted
    assert any("went unanswered" in a for a in req.assumptions)
    # the answers reach the requirements prompt
    assert "custom answer" in llm.calls[-1][1]


def test_duplicate_topics_removed():
    llm = ScriptedLLM({"interview:questions": questions(0), "interview:requirements": DRAFT})
    req = interview(llm, "brief", PROFILES)
    assert [t.name for t in req.must_answer] == ["Annual leave"]
    assert req.documents == ["leave.pdf"]


def test_markdown_mentions_defaulted_answers():
    llm = ScriptedLLM({"interview:questions": questions(1), "interview:requirements": DRAFT})
    md = interview(llm, "brief", PROFILES).to_markdown()
    assert "default assumed" in md
    assert "## Must refuse" in md
