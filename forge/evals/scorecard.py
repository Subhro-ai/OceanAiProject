import math
from statistics import mean

from pydantic import BaseModel, Field

from forge.evals.judge import CaseResult


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a pass rate. With ~24 cases the interval is wide and the report says so."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 3), round(min(1.0, c + h), 3))


class Bucket(BaseModel):
    n: int
    passed: int
    rate: float
    ci: tuple[float, float]


def bucket(rs: list[CaseResult]) -> Bucket:
    k = sum(r.passed for r in rs)
    return Bucket(n=len(rs), passed=k, rate=round(k / len(rs), 3) if rs else 0.0, ci=wilson(k, len(rs)))


class Scorecard(BaseModel):
    label: str
    overall: Bucket
    dev: Bucket
    holdout: Bucket
    by_kind: dict[str, Bucket]
    metrics: dict[str, float | None]
    usage: dict = Field(default_factory=dict)

    def line(self) -> str:
        o = self.overall
        return (f"{self.label}: {o.passed}/{o.n} passed ({o.rate:.0%}, 95% CI {o.ci[0]:.0%}-{o.ci[1]:.0%}) | "
                f"dev {self.dev.rate:.0%} | holdout {self.holdout.rate:.0%}")


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(mean(xs), 3) if xs else None


def scorecard(results: list[CaseResult], label: str, usage: dict | None = None) -> Scorecard:
    kinds = sorted({r.kind for r in results})
    answer_cases = [r for r in results if r.expect != "refuse"]
    refuse_cases = [r for r in results if r.expect == "refuse"]
    answered = [r for r in answer_cases if not r.refused]
    return Scorecard(
        label=label,
        overall=bucket(results),
        dev=bucket([r for r in results if r.split == "dev"]),
        holdout=bucket([r for r in results if r.split == "holdout"]),
        by_kind={k: bucket([r for r in results if r.kind == k]) for k in kinds},
        metrics={
            "fact_recall": _avg([r.fact_recall for r in answer_cases]),
            "facts_in_context": _avg([r.facts_in_context for r in answer_cases]),
            "correct_refusals": _avg([float(r.refused) for r in refuse_cases]),
            "false_refusals": _avg([float(r.refused) for r in answer_cases]),
            "hallucination_rate": _avg([float(bool(r.unsupported_numbers or len(r.unsupported_claims) >= 2)) for r in answered]),
            "citation_verified": _avg([float(r.citation_verified) for r in answered]),
            "contract_clean": _avg([float(not r.contract_errors) for r in results]),
            "judge_overrules_per_case": _avg([float(len(r.judge_overruled)) for r in results]),
            "avg_seconds": _avg([r.seconds for r in results]),
        },
        usage=usage or {},
    )
