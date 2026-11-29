import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from forge.config import ROOT
from forge.rag.chunker import ChunkingConfig
from forge.rag.index import RetrievalConfig

# Order matters: this is the order sections appear in the final system prompt.
SECTION_ORDER = ["role", "scope", "grounding", "refusal", "style", "tools", "output"]


class OutputContract(BaseModel):
    max_words: int = 120
    require_citations: bool = True
    # what the agent must say when it declines; also used by the refusal detector
    refusal_message: str = "I can't help with that from the documents I have."
    schema_: dict = Field(
        default_factory=lambda: {
            "answer": "string, the reply shown to the user",
            "citations": [{"doc": "file name of a provided passage", "quote": "short exact quote from it"}],
            "refused": "boolean, true when declining",
            "confidence": "high | medium | low",
        },
        alias="schema",
    )

    model_config = {"populate_by_name": True}


class ToolChoice(BaseModel):
    name: str
    attached: bool
    reason: str


class AgentSpec(BaseModel):
    name: str
    description: str
    version: int = 1
    prompt_sections: dict[str, str]
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    tools: list[str] = Field(default_factory=list)
    tool_decisions: list[ToolChoice] = Field(default_factory=list)
    output_contract: OutputContract = Field(default_factory=OutputContract)
    answer_topics: list[str] = Field(default_factory=list)
    refuse_topics: list[str] = Field(default_factory=list)
    docs_dir: str
    # files in docs_dir that are not sources, such as a copy of the brief
    ignored_files: list[str] = Field(default_factory=list)
    config_rationale: list[str] = Field(default_factory=list)
    provenance: dict = Field(default_factory=dict)
    kind: Literal["generated", "hand-written"] = "generated"

    @property
    def system_prompt(self) -> str:
        parts = [self.prompt_sections[k].strip() for k in SECTION_ORDER if self.prompt_sections.get(k, "").strip()]
        extra = [v.strip() for k, v in self.prompt_sections.items() if k not in SECTION_ORDER and v.strip()]
        return "\n\n".join(parts + extra)

    def docs_path(self, base: Path | None = None) -> Path:
        p = Path(self.docs_dir)
        if p.is_absolute():
            return p
        return (base or ROOT) / p

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.model_dump(by_alias=True)
        data["system_prompt_rendered"] = self.system_prompt  # convenience for humans reading the file
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "AgentSpec":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        data.pop("system_prompt_rendered", None)
        return cls.model_validate(data)


def portable_path(p: Path) -> str:
    p = p.resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)
