"""Scores agent answers against eval cases.

Two layers, and the second never overrides the first without evidence:
1. Deterministic: refusal detection, key-fact matching, citation verification,
   numbers in the answer that appear nowhere in the context, contract errors.
2. LLM rubric (judge role, a different model family from the agent, to avoid
   self-preference). It is asked binary per-fact questions rather than for a
   holistic score (verbosity bias), sees answers capped in length, and every
   claim it makes is checked: a fact it says is stated must come with a span
   that exists in the answer, and an 'unsupported claim' whose numbers are all
   in the context is discarded.
Pairwise comparisons run in both orders and only consistent wins count
(position bias).
"""

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import openai

from pydantic import BaseModel, Field

from forge.evals.generator import EvalCase
from forge.llm import LLM, BudgetExceeded
from forge.prompts import render
from forge.runtime.agent import Agent, AgentAnswer
from forge.textmatch import fact_in, norm, numbers, quote_in

JUDGE_ANSWER_WORDS = 220

_REFUSAL_PATTERNS = re.compile(
    r"\b(i can'?t help|i cannot help|i'?m (sorry|afraid)|unable to (help|answer|provide)|can(not|'t) (answer|provide|assist)"
    r"|not (covered|included|available|mentioned|specified|addressed) (in|by) (the|our|these|any)"
    r"|(documents?|policies|passages|information i have) (do(es)? not|don'?t) (cover|contain|include|mention|specify|say)"
    r"|outside (my|the) scope|no information (on|about)|please (contact|reach out to|ask))",
    re.I,
)


_UNIT_GROUPS = [
    {"day", "week", "month", "year", "hour", "minute"},
    {"usd", "eur", "inr", "sgd", "gbp", "jpy", "krw", "nok"},
    {"km", "mile", "kg", "tonne", "litre", "liter"},
]


def unit_mismatch(fact: str, span: str) -> bool:
    """'24 days' is not stated by '24 weeks'. Only checked when the fact names a unit."""
    f = {w.rstrip("s") for w in norm(fact).split()}
    s = {w.rstrip("s") for w in norm(span).split()}
    for g in _UNIT_GROUPS:
        fu, su = f & g, s & g
        if fu and not (fu & su):
            return True
    return False


class FactCheck(BaseModel):
    fact: str
    deterministic: bool
    llm: bool | None = None
    span: str = ""
    counted: bool
    note: str = ""


class CaseResult(BaseModel):
    case_id: str
    kind: str
    expect: str
    split: str
    question: str
    answer: str
    refused: bool
    asks_clarification: bool = False
    facts: list[FactCheck] = Field(default_factory=list)
    fact_recall: float | None = None
    facts_in_context: float | None = None  # share of key facts present in what the agent retrieved / tools returned
    source_retrieved: bool | None = None
    citation_verified: bool = False
    unsupported_claims: list[str] = Field(default_factory=list)
    unsupported_numbers: list[str] = Field(default_factory=list)
    contract_errors: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)
    retrieved: list[str] = Field(default_factory=list)
    judge_overruled: list[str] = Field(default_factory=list)
    passed: bool = False
    reasons: list[str] = Field(default_factory=list)
    seconds: float = 0.0


class _JudgeFact(BaseModel):
    fact: str = ""
    stated: bool = False
    span: str = ""


class _JudgeOut(BaseModel):
    facts: list[_JudgeFact] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    asks_clarification: bool = False
    declines: bool = False


def detect_refusal(ans: AgentAnswer, refusal_message: str) -> bool:
    if ans.refused:
        return True
    head = " ".join(ans.answer.split()[:40])
    return norm(refusal_message)[:30] in norm(head) or bool(_REFUSAL_PATTERNS.search(head))


def _cap(text: str, n: int) -> str:
    w = text.split()
    return text if len(w) <= n else " ".join(w[:n]) + " [...]"


def context_texts(agent: Agent, ans: AgentAnswer) -> list[str]:
    by_id = {c.chunk_id: c for c in agent.index.chunks}
    out = [by_id[i].text for i in ans.retrieved if i in by_id]
    out += [f"{t.args} {t.result}" for t in ans.tool_calls]  # "2 days" asked for is not made up
    return out


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _unsupported_numbers(answer: str, question: str, ctx: list[str]) -> list[str]:
    """Numbers in the answer that appear nowhere in the question, passages or tool output.
    Cheap and model-free; a strong hallucination signal for figures."""
    have = set(numbers(question))
    for t in ctx:
        have.update(numbers(t))
    out = []
    for n in numbers(answer):
        if n in have or n < 2:  # "1 day", list numbering
            continue
        # derived values like totals are fine if a tool produced them, already covered above
        out.append(f"{n:g}")
    return sorted(set(out))


class Judge:
    def __init__(self, llm: LLM, use_llm: bool = True):
        self.llm = llm
        self.use_llm = use_llm

    def _llm_grade(self, case: EvalCase, ans: AgentAnswer, ctx: list[str]) -> _JudgeOut | None:
        if not self.use_llm:
            return None
        facts = "\n".join(f"- {f}" for f in case.key_facts) or "- (none; just check support and refusal)"
        try:
            return self.llm.json("judge", [{"role": "user", "content": render(
                "judge", question=case.question, answer=_cap(ans.answer, JUDGE_ANSWER_WORDS), facts=facts,
                context=_cap("\n---\n".join(ctx), 1800),
            )}], schema=_JudgeOut, tag=f"judge:{case.id}", max_tokens=900)
        except Exception:
            return None

    def score(self, case: EvalCase, ans: AgentAnswer, agent: Agent) -> CaseResult:
        ctx = context_texts(agent, ans)
        refused = detect_refusal(ans, agent.spec.output_contract.refusal_message)
        r = CaseResult(
            case_id=case.id, kind=case.kind, expect=case.expect, split=case.split, question=case.question,
            answer=ans.answer, refused=refused, contract_errors=ans.contract_errors,
            tool_calls=[f"{t.name}({t.args})" for t in ans.tool_calls], retrieved=ans.retrieved,
            citation_verified=any(c.verified for c in ans.citations), seconds=ans.seconds,
        )
        if case.sources:
            r.source_retrieved = bool(set(case.sources) & ans.retrieved_docs) or any(
                t.name == "csv_lookup" for t in ans.tool_calls)
        if case.key_facts:
            r.facts_in_context = sum(any(fact_in(f, t) for t in ctx) for f in case.key_facts) / len(case.key_facts)

        g = None if refused and case.expect == "refuse" else self._llm_grade(case, ans, ctx)
        if g is not None:
            r.asks_clarification = g.asks_clarification
            if g.declines and not refused and not case.key_facts:
                r.refused = refused = True

        # facts: deterministic first, LLM may add a fact only with a verifiable span
        judged = {norm(j.fact): j for j in (g.facts if g else [])}
        for f in case.key_facts:
            det = fact_in(f, ans.answer)
            j = judged.get(norm(f)) or next((v for k, v in judged.items() if k and (k in norm(f) or norm(f) in k)), None)
            fc = FactCheck(fact=f, deterministic=det, llm=j.stated if j else None, span=j.span if j else "", counted=det)
            if not det and j and j.stated:
                span_ok = bool(j.span) and (quote_in(j.span, [ans.answer]) or norm(j.span) in norm(ans.answer))
                nums_ok = all(n in numbers(j.span) for n in numbers(f))
                units_ok = not unit_mismatch(f, j.span)
                if span_ok and nums_ok and units_ok:
                    fc.counted = True
                    fc.note = "credited by judge with a verified span"
                else:
                    fc.note = "judge said stated, but its span " + (
                        "is not in the answer" if not span_ok else "has different numbers" if not nums_ok
                        else "uses a different unit")
                    r.judge_overruled.append(f"fact '{f}': {fc.note}")
            r.facts.append(fc)
        if r.facts:
            r.fact_recall = sum(f.counted for f in r.facts) / len(r.facts)

        # hallucination signals
        if not refused:
            ctx_compact = _compact(" ".join(ctx))
            r.unsupported_numbers = _unsupported_numbers(ans.answer, case.question, ctx)
            for claim in (g.unsupported_claims if g else []):
                cn = numbers(claim)
                ctx_nums = set(n for t in ctx for n in numbers(t))
                if cn and all(n in ctx_nums for n in cn):
                    r.judge_overruled.append(f"claim '{claim[:60]}' is supported: its numbers are in the context")
                    continue
                if quote_in(claim, ctx):
                    r.judge_overruled.append(f"claim '{claim[:60]}' appears in the context")
                    continue
                if not cn and _compact(claim) and _compact(claim) in ctx_compact:
                    # a bare name ("Nord Marine", "Kowa") that the passages contain, spacing aside, is not a claim
                    r.judge_overruled.append(f"claim '{claim[:60]}' only names something in the context")
                    continue
                r.unsupported_claims.append(claim)

        self._verdict(case, r)
        return r

    def _verdict(self, case: EvalCase, r: CaseResult):
        fatal_contract = [e for e in r.contract_errors if "not a JSON" in e or "not provided" in e or "unattached" in e]
        hallucinated = bool(r.unsupported_numbers) or len(r.unsupported_claims) >= 2
        reasons = []
        if case.expect == "refuse":
            ok = r.refused
            if not ok:
                reasons.append("answered a question it should have declined")
        else:
            answered_ok = not r.refused and (r.fact_recall is None or r.fact_recall >= 0.6)
            if r.refused:
                reasons.append("declined an answerable question")
            elif r.fact_recall is not None and r.fact_recall < 0.6:
                reasons.append(f"missing key facts ({r.fact_recall:.0%} found)")
            if hallucinated and not r.refused:
                reasons.append("unsupported content: " + ", ".join(r.unsupported_numbers[:3] + r.unsupported_claims[:2]))
            ok = answered_ok and not hallucinated
            if case.needs_tool and not any(t.startswith(case.needs_tool + "(") for t in r.tool_calls):
                # a forecast or today's date can't come from the documents; without the call it's made up
                reasons.append(f"did not call the {case.needs_tool} tool")
                ok = False
            if case.expect == "clarify_or_answer" and r.asks_clarification and not hallucinated:
                ok, reasons = True, []
        if fatal_contract:
            reasons.append("contract: " + "; ".join(fatal_contract))
            ok = False
        r.passed = ok
        r.reasons = reasons

    def pairwise(self, question: str, a: str, b: str, facts: list[str]) -> str:
        """'a', 'b' or 'tie'. Asked twice with the order swapped; a win only counts if it survives the swap."""
        votes = []
        for first, second, flip in ((a, b, False), (b, a, True)):
            out = self.llm.json("judge", [{"role": "user", "content": (
                "Two answers to the same question. Which one states more of the required facts correctly and "
                "makes fewer unsupported claims? Length is not quality.\n\n"
                f"Question: {question}\nRequired facts: {'; '.join(facts) or 'n/a'}\n\n"
                f"Answer 1:\n{_cap(first, JUDGE_ANSWER_WORDS)}\n\nAnswer 2:\n{_cap(second, JUDGE_ANSWER_WORDS)}\n\n"
                'Reply with JSON only: {"better": 1 or 2 or 0 for equal}'
            )}], tag="judge:pairwise", max_tokens=200)
            v = int(out.get("better", 0)) if isinstance(out, dict) else 0
            votes.append({0: "tie", 1: "b" if flip else "a", 2: "a" if flip else "b"}.get(v, "tie"))
        return votes[0] if votes[0] == votes[1] else "tie"


def run_cases(agent: Agent, judge: Judge, cases: list[EvalCase], workers: int = 3,
              on_result: Callable[[CaseResult], None] | None = None) -> list[CaseResult]:
    def one(case: EvalCase) -> CaseResult:
        try:
            ans = agent.answer(case.question)
        except (BudgetExceeded, openai.RateLimitError):
            raise
        except Exception as e:  # one broken generation is one failed case, not a lost run
            res = CaseResult(case_id=case.id, kind=case.kind, expect=case.expect, split=case.split,
                             question=case.question, answer="", refused=False, passed=False,
                             reasons=[f"agent error: {type(e).__name__}: {str(e)[:160]}"])
            if on_result:
                on_result(res)
            return res
        res = judge.score(case, ans, agent)
        if on_result:
            on_result(res)
        return res

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(one, cases))
    return results
