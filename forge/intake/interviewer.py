import re
from typing import Callable

from pydantic import BaseModel, Field, field_validator

from forge.intake.profile import DocProfile, describe_profiles
from forge.intake.requirements import QA, Requirements, Topic
from forge.llm import LLM
from forge.prompts import render

MAX_QUESTIONS = 5

# (question, default) -> answer. Return None or "" to accept the default.
AskFn = Callable[[str, str], str | None]


class Question(BaseModel):
    question: str
    why: str = ""
    default: str = ""


class QuestionSet(BaseModel):
    questions: list[Question] = Field(default_factory=list)


class _Draft(BaseModel):
    agent_name: str = "Assistant"
    purpose: str
    audience: str = "general staff"
    tone: str = "plain and concise"
    answer_style: str = "short answers that cite the source document"
    must_answer: list[Topic]
    must_refuse: list[Topic] = Field(default_factory=list)
    data_needs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)

    @field_validator("data_needs", "assumptions", mode="before")
    @classmethod
    def _flatten(cls, v):
        # small models answer a list of strings with a list of {"name", "description"} objects
        if not isinstance(v, list):
            return v
        return [": ".join(str(x) for x in i.values() if x) if isinstance(i, dict) else i for i in v]


def draft_questions(llm: LLM, brief: str, profiles: list[DocProfile]) -> list[Question]:
    qs = llm.json("interviewer", [{"role": "user", "content": render(
        "interview_questions", brief=brief, profile=describe_profiles(profiles), max_questions=MAX_QUESTIONS,
    )}], schema=QuestionSet, tag="interview:questions")
    seen, out = set(), []
    for q in qs.questions:
        key = q.question.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(q)
    # the limit is a hard rule of the brief, not a suggestion to the model
    return out[:MAX_QUESTIONS]


def auto_answer(question: str, default: str) -> None:
    return None


def interview(
    llm: LLM,
    brief: str,
    profiles: list[DocProfile],
    ask: AskFn = auto_answer,
) -> Requirements:
    questions = draft_questions(llm, brief, profiles)
    qa = []
    for q in questions:
        ans = ask(q.question, q.default)
        defaulted = not (ans and ans.strip())
        qa.append(QA(question=q.question, why=q.why, answer=q.default if defaulted else ans.strip(), defaulted=defaulted))

    qa_text = "\n".join(f"Q: {x.question}\nA: {x.answer}" for x in qa) or "(no questions asked)"
    profile_text = describe_profiles(profiles)
    draft = llm.json("interviewer", [{"role": "user", "content": render(
        "requirements", brief=brief, profile=profile_text, qa=qa_text, need_kinds="; ".join(NEED_KINDS),
    )}], schema=_Draft, tag="interview:requirements", max_tokens=2500)
    draft.data_needs = grounded_needs(draft.data_needs, f"{brief}\n{profile_text}\n{qa_text}")

    req = Requirements(
        **draft.model_dump(),
        brief=brief.strip(),
        interview=qa,
        documents=[p.doc_id for p in profiles],
    )
    req.must_answer = _dedupe(req.must_answer)[:12]
    req.must_refuse = _dedupe(req.must_refuse)[:8]
    defaulted = [x.question for x in qa if x.defaulted]
    if defaulted:
        req.assumptions.append(f"{len(defaulted)} clarifying question(s) went unanswered; defaults were assumed.")
    return req


NEED_KINDS = [
    "looking up exact values in a table",
    "arithmetic over values",
    "today's date",
    "live weather or forecasts",
]


def grounded_needs(needs: list[str], source: str) -> list[str]:
    """Small models copy the prompt's wording into the list whether or not the brief asks for it.
    A need is kept only if most of its content words come from the brief, documents or answers."""
    src = set(re.findall(r"[a-z]{4,}", source.lower()))
    kept = []
    for n in needs:
        words = set(re.findall(r"[a-z]{4,}", n.lower())) - _FILLER
        if not words or len(words & src) / len(words) >= 0.5:
            kept.append(n)
    return kept


_FILLER = {"users", "user", "need", "needs", "know", "look", "find", "check", "with", "from", "that", "their",
           "they", "have", "what", "when", "which", "into", "able", "exact", "value", "values"}


def _dedupe(topics: list[Topic]) -> list[Topic]:
    seen, out = set(), []
    for t in topics:
        k = t.name.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(t)
    return out
