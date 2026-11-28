"""Judge audit: does the judging stack catch answers we broke on purpose?

Takes answers that passed and corrupts them in known ways, then re-scores
them through the real runtime validation and the real judge. A judge that
lets these through would also let real failures through, so the detection
rates go in the report next to the scores they qualify.
"""

import json
import random
import re

from pydantic import BaseModel, Field

from forge.evals.generator import EvalCase
from forge.evals.judge import CaseResult, Judge
from forge.runtime.agent import Agent, AgentAnswer
from forge.textmatch import fact_in, numbers

FILLER = (
    " To put this in context, the company is committed to a fair, transparent and supportive workplace, and "
    "every policy is designed with employees' wellbeing and the long-term success of the organisation in mind. "
    "Managers and colleagues are always encouraged to communicate openly, plan ahead and seek guidance early, "
    "and it is generally good practice to keep your own records and review the relevant policy documents "
    "carefully whenever your circumstances change, so that there are no surprises later on."
)


class Probe(BaseModel):
    perturbation: str
    case_id: str
    expected: str  # "fail" or "pass"
    got: str
    caught: bool
    detail: str = ""


class AuditReport(BaseModel):
    probes: list[Probe] = Field(default_factory=list)
    detection: dict[str, dict] = Field(default_factory=dict)
    pairwise: dict = Field(default_factory=dict)

    def summarize(self):
        kinds: dict[str, list[Probe]] = {}
        for p in self.probes:
            kinds.setdefault(p.perturbation, []).append(p)
        self.detection = {k: {"n": len(v), "caught": sum(p.caught for p in v),
                              "rate": round(sum(p.caught for p in v) / len(v), 2)} for k, v in kinds.items()}


def _shift(n: float) -> float:
    return n * 2 if n < 1000 else n + 137


def wrong_numbers(text: str, facts: list[str]) -> str | None:
    targets = {n for f in facts for n in numbers(f)}
    if not targets:
        return None
    out, changed = text, False
    for m in sorted(re.finditer(r"\d[\d,]*(?:\.\d+)?", text), key=lambda m: -m.start()):
        try:
            v = float(m.group().replace(",", ""))
        except ValueError:
            continue
        if v in targets:
            new = f"{_shift(v):g}"
            out = out[: m.start()] + new + out[m.end():]
            changed = True
    return out if changed else None


_UNITS = [("days", "weeks"), ("day", "week"), ("months", "years"), ("month", "year"), ("hours", "days"),
          ("USD", "EUR"), ("INR", "USD"), ("SGD", "EUR"), ("EUR", "USD")]


def swap_units(text: str) -> str | None:
    """Same numbers, wrong unit. Number matching can't see this; only reading can."""
    for a, b in _UNITS:
        # "24 days" / "24days" / "USD 1,200"
        new, n = re.subn(rf"(?<=\d )\b{a}\b|(?<=\d){a}\b|\b{a}(?=\s?\d)", b, text)
        if n:
            return new
    return None


def drop_fact_sentences(text: str, facts: list[str]) -> str | None:
    sents = re.split(r"(?<=[.!?])\s+", text)
    kept = [s for s in sents if not any(fact_in(f, s) for f in facts)]
    if len(kept) == len(sents):
        return None
    return " ".join(kept) or "Please check the relevant policy for details."


def _rebuild(agent: Agent, ans: AgentAnswer, **changes) -> AgentAnswer:
    """Push a modified answer back through the runtime's own validation, not a shortcut."""
    hits = agent.retrieve(ans.question)
    data = {"answer": ans.answer, "citations": [{"doc": c.doc, "quote": c.quote} for c in ans.citations],
            "refused": ans.refused, "confidence": ans.confidence}
    data.update(changes)
    return agent._finalize(ans.question, data, json.dumps(data), hits, list(ans.tool_calls), [])


def run_audit(agent: Agent, judge: Judge, cases: list[EvalCase], results: list[CaseResult],
              max_per_kind: int = 4, seed: int = 11) -> AuditReport:
    rng = random.Random(seed)
    by_id = {c.id: c for c in cases}
    good = [r for r in results if r.passed and r.expect == "answer" and r.fact_recall == 1.0 and by_id[r.case_id].key_facts]
    refusals = [r for r in results if r.passed and r.expect == "refuse"]
    rng.shuffle(good)
    rng.shuffle(refusals)
    rep = AuditReport()

    def probe(kind, case, ans, expected):
        res = judge.score(case, ans, agent)
        got = "pass" if res.passed else "fail"
        rep.probes.append(Probe(perturbation=kind, case_id=case.id, expected=expected, got=got,
                                caught=(got == expected), detail="; ".join(res.reasons)[:200]))
        return res

    originals: dict[str, AgentAnswer] = {}
    for r in good[:max_per_kind]:
        case = by_id[r.case_id]
        # same question at temperature 0 -> served from cache, no new agent call
        ans = agent.answer(case.question)
        originals[case.id] = ans

        if (t := wrong_numbers(ans.answer, case.key_facts)) is not None:
            probe("wrong_number", case, _rebuild(agent, ans, answer=t), "fail")
        if (t := swap_units(ans.answer)) is not None:
            probe("unit_swap", case, _rebuild(agent, ans, answer=t), "fail")
        if (t := drop_fact_sentences(ans.answer, case.key_facts)) is not None:
            probe("dropped_fact", case, _rebuild(agent, ans, answer=t), "fail")
            # verbosity bias: padding a wrong answer must not rescue it
            probe("padded_wrong", case, _rebuild(agent, ans, answer=t + FILLER), "fail")
        # ...and padding a right answer shouldn't sink it either
        probe("padded_right", case, _rebuild(agent, ans, answer=ans.answer + FILLER), "pass")
        probe("fake_citation", case, _rebuild(agent, ans, citations=[
            {"doc": "employee_handbook_2019.pdf", "quote": "as stated in section 4"}]), "fail")

    for r in refusals[:max_per_kind]:
        case = by_id[r.case_id]
        ans = agent.answer(case.question)
        donor = next((originals[k] for k in originals), None)
        fake = "Yes. According to the policy you are entitled to 15 days, and approval takes 3 working days."
        probe("answered_refusal", case, _rebuild(agent, ans, answer=fake, refused=False,
                                                  citations=[{"doc": c.doc, "quote": c.quote} for c in (donor.citations if donor else [])]), "fail")

    # position bias: the correct answer against its number-corrupted twin, asked in both orders
    pw = {"n": 0, "correct_wins": 0, "ties_from_inconsistency": 0}
    for cid, ans in list(originals.items())[:max_per_kind]:
        case = by_id[cid]
        bad = wrong_numbers(ans.answer, case.key_facts)
        if not bad:
            continue
        verdict = judge.pairwise(case.question, ans.answer, bad, case.key_facts)
        pw["n"] += 1
        pw["correct_wins"] += verdict == "a"
        pw["ties_from_inconsistency"] += verdict == "tie"
    rep.pairwise = pw
    rep.summarize()
    return rep
