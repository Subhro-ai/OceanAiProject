"""Generic runner: loads any agent definition and answers questions with it.

Tool calling is prompt-based ({"tool": ..., "args": ...}) rather than native
function calling so the same agent runs on Groq, Ollama or anything else
that speaks the chat API.
"""

import json
import time
from pathlib import Path

from pydantic import BaseModel, Field

from forge.agent.spec import AgentSpec
from forge.docs import load_folder
from forge.docs.loader import Document
from forge.llm import LLM
from forge.parsing import extract_json
from forge.rag.chunker import chunk_all
from forge.rag.index import Hit, Index
from forge.textmatch import quote_in
from forge.tools.registry import ToolContext, run_tool

MAX_TOOL_STEPS = 3
_INDEX_CACHE: dict[tuple, Index] = {}
_DOC_CACHE: dict[str, list[Document]] = {}


class Citation(BaseModel):
    doc: str
    quote: str = ""
    known_doc: bool = False  # doc was among the retrieved passages (or a table the agent queried)
    verified: bool = False  # quote actually appears in that doc's retrieved text


class ToolCall(BaseModel):
    name: str
    args: dict
    result: str


class AgentAnswer(BaseModel):
    question: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    refused: bool = False
    confidence: str = "medium"
    retrieved: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    contract_errors: list[str] = Field(default_factory=list)
    seconds: float = 0.0
    raw: str = ""

    @property
    def retrieved_docs(self) -> set[str]:
        return {r.split("#")[0] for r in self.retrieved}


def load_docs(path: Path, ignore: list[str] | None = None) -> list[Document]:
    key = (str(path.resolve()), tuple(ignore or ()))
    if key not in _DOC_CACHE:
        _DOC_CACHE[key], _ = load_folder(path, ignore or ())
    return _DOC_CACHE[key]


class Agent:
    def __init__(self, spec: AgentSpec, llm: LLM, docs: list[Document] | None = None):
        self.spec = spec
        self.llm = llm
        self.docs = docs if docs is not None else load_docs(spec.docs_path(), spec.ignored_files)
        # embedding is the slow part, so indexes are shared, but only between identical passages:
        # two folders often have files with the same names
        chunks = chunk_all(self.docs, spec.chunking)
        key = tuple((c.doc_id, c.page, c.section, c.text) for c in chunks)
        if key not in _INDEX_CACHE:
            _INDEX_CACHE[key] = Index(chunks)
        self.index = _INDEX_CACHE[key]
        self.tool_ctx = ToolContext(docs=self.docs)

    @classmethod
    def from_file(cls, path: Path, llm: LLM) -> "Agent":
        return cls(AgentSpec.load(path), llm)

    def retrieve(self, question: str) -> list[Hit]:
        query = question
        if self.spec.retrieval.query_rewrite:
            query = self.llm.chat("agent", [{"role": "user", "content": (
                "Rewrite this question as a short search query for a policy/catalogue search engine. "
                "Keep names, numbers and codes exactly. Reply with the query only.\n\n" + question
            )}], max_tokens=200, tag="agent:rewrite").strip() or question
            query = f"{question} {query}"
        return self.index.search(query, self.spec.retrieval)

    def _user_message(self, question: str, hits: list[Hit]) -> str:
        passages = "\n\n".join(
            f'<passage doc="{h.chunk.doc_id}" id="{h.chunk.chunk_id}">\n{h.chunk.as_context()}\n</passage>' for h in hits
        )
        return f"Passages:\n{passages}\n\nQuestion: {question}"

    def answer(self, question: str, history: list[tuple[str, str]] | None = None) -> AgentAnswer:
        t0 = time.monotonic()
        hits = self.retrieve(question)
        msgs = [{"role": "system", "content": self.spec.system_prompt}]
        for q, a in (history or [])[-4:]:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": self._user_message(question, hits)})

        calls: list[ToolCall] = []
        errors: list[str] = []
        data, raw = None, ""
        for step in range(MAX_TOOL_STEPS + 2):
            raw = self.llm.chat("agent", msgs, max_tokens=900, tag="agent:answer")
            try:
                data = extract_json(raw)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                if step == 0:
                    msgs += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": "Reply with the JSON object only, as specified."}]
                    continue
                errors.append("output is not a JSON object")
                break
            req = _tool_request(data)
            if req and "answer" not in data:
                if len(calls) >= MAX_TOOL_STEPS:
                    errors.append("too many tool calls")
                    msgs += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": "No more tools. Give your final JSON answer now."}]
                    continue
                name, args = req
                if name not in self.spec.tools:
                    result = f"error: tool {name!r} is not available to you"
                    errors.append(f"called unattached tool {name}")
                else:
                    result = run_tool(name, self.tool_ctx, args if isinstance(args, dict) else {})
                calls.append(ToolCall(name=name, args=args if isinstance(args, dict) else {}, result=result[:3000]))
                msgs += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": f"Tool result ({name}):\n{result[:3000]}\n\nContinue."}]
                continue
            break

        ans = self._finalize(question, data if isinstance(data, dict) else {}, raw, hits, calls, errors)
        ans.seconds = round(time.monotonic() - t0, 2)
        return ans

    def _finalize(self, question, data, raw, hits, calls, errors) -> AgentAnswer:
        c = self.spec.output_contract
        text = data.get("answer")
        if not isinstance(text, str) or not text.strip():
            text = raw.strip() if not data else json.dumps(data)
            errors.append("missing 'answer' field")

        refused = data.get("refused", False)
        if isinstance(refused, str):
            refused = refused.strip().lower() in ("true", "yes", "1")
        refused = bool(refused)

        by_doc: dict[str, list[str]] = {}
        for h in hits:
            by_doc.setdefault(h.chunk.doc_id, []).append(h.chunk.text)
        # rows returned by csv_lookup count as evidence for the table they came from;
        # any other attached tool (a forecast, today's date) can be cited by its own name
        for call in calls:
            if call.name == "csv_lookup":
                for d in self.tool_ctx.tables:
                    by_doc.setdefault(d, []).append(call.result)
            elif call.name in self.spec.tools:
                by_doc.setdefault(call.name, []).append(call.result)

        cites = []
        for item in data.get("citations") or []:
            if isinstance(item, str):
                item = {"doc": item}
            if not isinstance(item, dict):
                continue
            doc = str(item.get("doc", "")).strip()
            quote = str(item.get("quote", "")).strip()
            match = next((d for d in by_doc if d == doc or d in doc or doc in d), None) if doc else None
            cites.append(Citation(
                doc=match or doc, quote=quote, known_doc=match is not None,
                verified=bool(match and quote and quote_in(quote, by_doc[match])),
            ))

        if len(text.split()) > c.max_words * 1.5:
            errors.append(f"answer is {len(text.split())} words, limit {c.max_words}")
        if not refused and c.require_citations and not any(x.known_doc for x in cites):
            errors.append("no citation to a provided passage")
        if any(not x.known_doc for x in cites):
            errors.append("cites a document that was not provided")

        conf = str(data.get("confidence", "medium")).lower()
        return AgentAnswer(
            question=question, answer=text.strip(), citations=cites, refused=refused,
            confidence=conf if conf in ("high", "medium", "low") else "medium",
            retrieved=[h.chunk.chunk_id for h in hits], tool_calls=calls, contract_errors=errors, raw=raw,
        )


def _tool_request(data: dict) -> tuple[str, dict] | None:
    """The tool call in a reply, if it is one. Besides the prompted {"tool", "args"} shape, models trained on
    native function calling (gpt-oss among them) sometimes write {"name", "arguments"}, possibly nested
    under "function" and with the arguments as a JSON string."""
    d = data.get("function") if isinstance(data.get("function"), dict) else data
    if "tool" in d:
        name, args = d.get("tool"), d.get("args", d.get("arguments"))
    elif "name" in d and ("arguments" in d or "args" in d):
        name, args = d.get("name"), d.get("arguments", d.get("args"))
    else:
        return None
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    return str(name), args if isinstance(args, dict) else {}
