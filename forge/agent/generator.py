import datetime as dt
import json
from pathlib import Path
from statistics import median

from pydantic import BaseModel, Field

from forge.agent.spec import AgentSpec, OutputContract, ToolChoice, portable_path
from forge.docs.loader import Document
from forge.intake.groundability import settle_tool_topics
from forge.intake.requirements import Requirements
from forge.llm import LLM
from forge.prompts import render
from forge.rag.chunker import ChunkingConfig, chunk_document
from forge.rag.index import RetrievalConfig
from forge.tools.registry import REGISTRY, ToolContext, gate


class _Sections(BaseModel):
    role: str
    scope: str
    grounding: str
    refusal: str
    style: str


class _ToolProposal(BaseModel):
    tools: dict[str, str] = Field(default_factory=dict)


def tools_section(names: list[str]) -> str:
    if not names:
        return ""
    lines = [
        "Tools: you may call a tool when the passages are not enough, e.g. for exact values or arithmetic. "
        'To call one, reply with only {"tool": "<name>", "args": {...}} and wait for the result. '
        "Call at most one tool at a time. Never guess a value a tool can give you, and when the passages lack a "
        "value that one of these tools can look up or compute, call it instead of declining.",
    ]
    for n in names:
        t = REGISTRY[n]
        params = ", ".join(f"{k}: {v}" for k, v in t.params.items()) or "no arguments"
        lines.append(f"- {n}: {t.description} Args: {params}")
    return "\n".join(lines)


def output_section(c: OutputContract) -> str:
    shape = json.dumps(c.schema_, indent=None)
    return (
        "Output: reply with a single JSON object and nothing else, in this shape:\n"
        f"{shape}\n"
        f"- Keep 'answer' under {c.max_words} words.\n"
        "- Every citation must name a document from the provided passages and quote it exactly.\n"
        + ("- Cite at least one passage for every factual answer.\n" if c.require_citations else "")
        + f'- When declining, set "refused": true, "citations": [] and start the answer with: "{c.refusal_message}"'
    )


def choose_retrieval(docs: list[Document]) -> tuple[ChunkingConfig, RetrievalConfig, list[str]]:
    why = []
    section_sizes = []
    for d in docs:
        if d.table is not None:
            continue
        by_section: dict[str, int] = {}
        for c in chunk_document(d, ChunkingConfig(size=1200, overlap=0)):
            by_section[c.section] = by_section.get(c.section, 0) + len(c.text.split())
        section_sizes += list(by_section.values())

    med = median(section_sizes) if section_sizes else 200
    size = 140 if med < 120 else 200 if med < 260 else 260
    why.append(f"chunk size {size} words: median section length is {int(med)} words, so a chunk holds about one section")
    chunking = ChunkingConfig(size=size, overlap=max(20, size // 6))

    has_table = any(d.table is not None for d in docs)
    dense_w = 0.4 if has_table else 0.6
    why.append(
        "hybrid retrieval weighted toward keywords (0.4 dense): tabular data has codes and numbers embeddings blur"
        if has_table else "hybrid retrieval weighted toward meaning (0.6 dense): prose policies get paraphrased questions"
    )
    k = 6 if len(docs) >= 3 else 5
    why.append(f"k={k}: {len(docs)} documents, leave room for answers that need two of them")
    return chunking, RetrievalConfig(k=k, dense_weight=dense_w), why


def select_tools(llm: LLM, req: Requirements, docs: list[Document]) -> list[ToolChoice]:
    catalogue = "\n".join(f"- {t.name}: {t.description} Needed when: {t.needed_when}" for t in REGISTRY.values())
    try:
        prop = llm.json("generator", [{"role": "user", "content": render(
            "tool_proposal", purpose=req.purpose, answer_topics=", ".join(t.name for t in req.answerable()),
            data_needs="; ".join(req.data_needs) or "none", tools=catalogue,
            documents=", ".join(f"{d.doc_id} ({d.kind})" for d in docs),
        )}], schema=_ToolProposal, tag="generate:tools")
        proposed = {k: v for k, v in prop.tools.items() if k in REGISTRY}
    except Exception:
        proposed = {}
    decisions = gate(proposed, ToolContext(docs=docs), req.text_for_tools())
    return [ToolChoice(name=d.name, attached=d.attached, reason=d.reason) for d in decisions]


def _mentions(text: str, name: str) -> bool:
    t = text.lower()
    words = [w for w in name.lower().replace("&", " ").split() if len(w) > 3]
    return name.lower() in t or (words and sum(w in t for w in words) >= max(1, len(words) - 1))


STRATEGIES = {
    "balanced": "balanced between answering helpfully and declining safely.",
    "strict": "precision first. Answer only when the passages state the answer plainly; when in doubt, say the documents "
              "do not cover it. Keep answers very short.",
    "helpful": "coverage first. When passages answer part of a question, give that part and say clearly what the "
               "documents do not cover; decline only the listed topics. Walk through multi-step answers.",
}


def write_sections(llm: LLM, req: Requirements, docs: list[Document], temperature: float = 0.0,
                   tag: str = "generate:prompt", strategy: str = "balanced") -> dict[str, str]:
    partial = [t.name for t in req.must_answer if t.support == "partial"]
    tool_topics = [t.name for t in req.must_answer if t.support == "tool"]
    s = llm.json("generator", [{"role": "user", "content": render(
        "agent_prompt", name=req.agent_name, purpose=req.purpose, audience=req.audience, tone=req.tone,
        answer_style=req.answer_style,
        answer_topics="; ".join(t.name for t in req.answerable()) or "none",
        refuse_topics="; ".join(t.name for t in req.must_refuse if t.name not in {g.name for g in req.gaps}) or "none",
        gaps="; ".join(t.name for t in req.gaps) or "none",
        partial="; ".join(partial) or "none",
        tool_topics="; ".join(tool_topics) or "none",
        documents=", ".join(d.doc_id for d in docs),
        strategy=STRATEGIES.get(strategy, strategy),
    )}], schema=_Sections, temperature=temperature, tag=tag, max_tokens=2500)
    sections = s.model_dump()

    # don't trust the writer to have kept every must-decline topic; append what it dropped
    missing = [t.name for t in req.must_refuse if not _mentions(sections["refusal"], t.name)]
    if missing:
        sections["refusal"] += "\nAlso decline questions about: " + "; ".join(missing) + "."
    return sections


def generate_agent(llm: LLM, req: Requirements, docs: list[Document], docs_dir: Path) -> AgentSpec:
    chunking, retrieval, why = choose_retrieval(docs)
    tool_choices = select_tools(llm, req, docs)
    tools = [t.name for t in tool_choices if t.attached]
    settle_tool_topics(req, tools)

    contract = OutputContract()
    sections = write_sections(llm, req, docs)
    sections["tools"] = tools_section(tools)
    sections["output"] = output_section(contract)

    return AgentSpec(
        name=req.agent_name,
        description=req.purpose,
        prompt_sections=sections,
        chunking=chunking,
        retrieval=retrieval,
        tools=tools,
        tool_decisions=tool_choices,
        output_contract=contract,
        answer_topics=[t.name for t in req.answerable()],
        refuse_topics=[t.name for t in req.must_refuse],
        docs_dir=portable_path(docs_dir),
        config_rationale=why,
        provenance={
            "generator_model": llm.settings.model("generator"),
            "created": dt.datetime.now().isoformat(timespec="seconds"),
        },
    )
