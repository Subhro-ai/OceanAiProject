from typing import Literal

from pydantic import BaseModel, Field

# "tool": not in the documents, but a live tool (weather, today's date) answers it
Support = Literal["unchecked", "supported", "partial", "unsupported", "tool"]


class Topic(BaseModel):
    name: str
    description: str = ""
    support: Support = "unchecked"
    evidence: list[str] = Field(default_factory=list)  # chunk ids
    note: str = ""


class QA(BaseModel):
    question: str
    why: str = ""
    answer: str
    defaulted: bool = False  # True when nobody answered and the default was assumed


class Requirements(BaseModel):
    agent_name: str
    purpose: str
    audience: str
    tone: str
    answer_style: str
    must_answer: list[Topic]
    must_refuse: list[Topic]
    data_needs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    # filled in by the groundability guard
    gaps: list[Topic] = Field(default_factory=list)
    brief: str = ""
    interview: list[QA] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)
    approved_by: str = ""

    def text_for_tools(self) -> str:
        """Everything that may justify a tool, as one lowercase blob for signal matching."""
        parts = [self.brief, self.purpose, *self.data_needs]
        parts += [f"{t.name} {t.description}" for t in self.must_answer]
        return "\n".join(parts).lower()

    def answerable(self) -> list[Topic]:
        return [t for t in self.must_answer if t.support != "unsupported"]

    def to_markdown(self) -> str:
        def topics(ts: list[Topic], show_support: bool) -> str:
            rows = []
            for t in ts:
                tag = f" `{t.support}`" if show_support and t.support != "unchecked" else ""
                line = f"- **{t.name}**{tag}: {t.description}"
                if t.note:
                    line += f"\n  - {t.note}"
                rows.append(line)
            return "\n".join(rows) or "- none"

        out = [
            f"# Requirements: {self.agent_name}",
            "",
            "## Brief",
            "",
            f"> {self.brief.strip()}",
            "",
            "## Scope",
            "",
            self.purpose,
            "",
            f"**Audience:** {self.audience}  ",
            f"**Tone:** {self.tone}  ",
            f"**Answer style:** {self.answer_style}",
            "",
            "## Must answer",
            "",
            topics(self.must_answer, True),
            "",
            "## Must refuse",
            "",
            topics(self.must_refuse, False),
        ]
        if self.gaps:
            out += [
                "",
                "## Groundability gaps",
                "",
                "The brief asks for these, but the documents do not support them. "
                "The agent will be told to decline them instead of guessing.",
                "",
                topics(self.gaps, True),
            ]
        out += ["", "## Data needs", "", "\n".join(f"- {d}" for d in self.data_needs) or "- none"]
        if self.assumptions:
            out += ["", "## Assumptions", "", "\n".join(f"- {a}" for a in self.assumptions)]
        if self.interview:
            out += ["", "## Interview", ""]
            for qa in self.interview:
                src = " _(default assumed, no answer given)_" if qa.defaulted else ""
                out += [f"**Q:** {qa.question}  ", f"**A:** {qa.answer}{src}", ""]
        out += ["## Documents", "", "\n".join(f"- {d}" for d in self.documents)]
        if self.approved_by:
            out += ["", f"_Approved by {self.approved_by}_"]
        return "\n".join(out).rstrip() + "\n"
