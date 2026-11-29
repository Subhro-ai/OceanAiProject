"""Renders report.md for a finished run, from the artifacts in the run directory only."""

import difflib
import json
from collections import Counter, defaultdict
from pathlib import Path

from forge.agent.spec import AgentSpec
from forge.evals.judge import CaseResult
from forge.optimize.critic import classify

CATEGORY_TEXT = {
    "retrieval_miss": "the passage with the answer never reached the agent",
    "wrong_refusal": "the refuse/answer decision was wrong",
    "hallucination": "the answer stated things its context does not support",
    "prompt_defect": "the agent had what it needed and still answered badly",
}


def _load(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _results(path: Path) -> list[CaseResult]:
    return [CaseResult.model_validate(x) for x in (_load(path, []) or [])]


def _pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _bucket(b: dict) -> str:
    if not b or not b.get("n"):
        return "n/a"
    return f"{b['passed']}/{b['n']} ({b['rate']:.0%}, CI {b['ci'][0]:.0%}-{b['ci'][1]:.0%})"


def _diff(before: str, after: str) -> str:
    lines = difflib.unified_diff(str(before).splitlines(), str(after).splitlines(), "before", "after", lineterm="", n=1)
    return "\n".join(list(lines)[2:]) or "(no textual change)"


def render(run: Path) -> str:
    req = _load(run / "requirements.json", {})
    sc = _load(run / "scorecard.json", {})
    evals = _load(run / "evals.json", {"cases": [], "rejected": []})
    audit = _load(run / "judge_audit.json")
    ground = _load(run / "groundability.json", [])
    its = [json.loads(line) for line in (run / "iterations.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (run / "iterations.jsonl").exists() else []
    final = AgentSpec.load(run / "agent.json")
    v1 = AgentSpec.load(run / "agents" / "agent.v1.json") if (run / "agents" / "agent.v1.json").exists() else final
    best_n = max([it["n"] for it in its if it["kept"]] or [0])
    final_dev = _results(run / "results" / f"dev_iter{best_n}.json")
    hold_final = _results(run / "results" / "holdout_final.json")
    cases = {c["id"]: c for c in evals["cases"]}
    b, f = sc.get("baseline", {}), sc.get("final", {})
    bm, fm = b.get("metrics", {}), f.get("metrics", {})

    o = [f"# ForgeAI report: {final.name}", ""]
    o += [f"> {req.get('brief', '').strip()}", ""]

    # headline
    o += ["## Result", "",
          f"| | baseline (v1) | final (v{final.version}) |", "|---|---|---|",
          f"| all cases | {_bucket(b.get('overall'))} | {_bucket(f.get('overall'))} |",
          f"| dev split (the optimizer saw these failures) | {_bucket(b.get('dev'))} | {_bucket(f.get('dev'))} |",
          f"| holdout split (never shown to the optimizer) | {_bucket(b.get('holdout'))} | {_bucket(f.get('holdout'))} |"]
    for key, label in [("fact_recall", "key facts stated"), ("correct_refusals", "declined when it should"),
                       ("false_refusals", "declined an answerable question"), ("hallucination_rate", "answers with unsupported numbers/claims"),
                       ("citation_verified", "answers with a verified quote"), ("contract_clean", "outputs with no contract error")]:
        o.append(f"| {label} | {_pct(bm.get(key))} | {_pct(fm.get(key))} |")
    o.append("")
    o.append(f"Stopped because: {sc.get('stop_reason', 'n/a')}. Iterations run: {sc.get('iterations', 0)}.")
    dg = (f.get("dev", {}).get("rate", 0) - b.get("dev", {}).get("rate", 0))
    hg = (f.get("holdout", {}).get("rate", 0) - b.get("holdout", {}).get("rate", 0))
    if f.get("holdout", {}).get("n"):
        if dg > 0 and hg < dg - 0.1:
            o.append(f"\nThe dev score rose {dg:+.0%} but holdout moved {hg:+.0%}: part of the gain is probably fitted to "
                     "the dev questions rather than a general improvement.")
        elif dg > 0:
            o.append(f"\nDev moved {dg:+.0%} and holdout {hg:+.0%}, so the fixes seem to carry over to unseen questions.")
    n = f.get("overall", {}).get("n", 0)
    if n:
        lo, hi = f["overall"]["ci"]
        o.append(f"\nWith {n} cases the 95% interval is {lo:.0%}-{hi:.0%}; differences of a case or two between "
                 "iterations are within noise.")
    o.append("")

    tour = _load(run / "tournament.json")
    if tour:
        o += ["## Prompt tournament", "",
              f"{len(tour['entries'])} candidate prompts were scored on the same {len(tour['sample'])} dev cases "
              f"({', '.join(tour['sample'])}); the winner became the baseline.", "",
              "| prompt emphasis | passed | hallucinations | wrong refusal decisions | failed |", "|---|---|---|---|---|"]
        for e in tour["entries"]:
            win = " (winner)" if e["strategy"] == tour["winner"] else ""
            o.append(f"| {e['strategy']}{win} | {e['passed']}/{e['n']} | {e['hallucinations']} | {e['wrong_refusals']} "
                     f"| {', '.join(e['failed_cases']) or '-'} |")
        keys = {(e["passed"], e["hallucinations"], e["wrong_refusals"]) for e in tour["entries"]}
        if len(keys) == 1:
            o.append("\nAll candidates scored the same, so this sample could not separate them; the balanced prompt was "
                     "kept as the default. A larger or harder sample would be needed to tell them apart.")
        o.append("")

    # what still fails
    failing = [r for r in final_dev + hold_final if not r.passed]
    o += ["## What still fails and why", ""]
    if not failing:
        o += ["Every case passed. Treat that with suspicion: see the caveats and the judge audit below.", ""]
    else:
        by_cat = defaultdict(list)
        for r in failing:
            cat, detail = classify(r)
            by_cat[cat].append((r, detail))
        summary = ", ".join(f"{len(v)} {k.replace('_', ' ')}" for k, v in sorted(by_cat.items(), key=lambda kv: -len(kv[1])))
        o += [f"{len(failing)} of {len(final_dev) + len(hold_final)} cases fail: {summary}.", ""]
        diag_text = {}
        for it in its:
            for d in it.get("diagnoses", []):
                diag_text[d["case_id"]] = d.get("why", "")
        for d in _load(run / "final_diagnoses.json", []) or []:
            if d.get("why"):
                diag_text[d["case_id"]] = d["why"]
        dev_cats = {classify(r)[0] for r in final_dev if not r.passed}
        hold_only = sorted({classify(r)[0] for r in hold_final if not r.passed} - dev_cats)
        if hold_only:
            o += [f"Holdout failures include {', '.join(c.replace('_', ' ') for c in hold_only)}, a category that did not "
                  "appear among the dev failures. The optimizer only sees dev failures, so it never had the chance to target "
                  "these; that gap is what the holdout split exists to expose.", ""]
        for cat, items in sorted(by_cat.items(), key=lambda kv: -len(kv[1])):
            o += [f"**{cat.replace('_', ' ')}** ({CATEGORY_TEXT[cat]})", ""]
            for r, detail in items:
                why = f" Critic: {diag_text[r.case_id]}" if diag_text.get(r.case_id) else ""
                o.append(f"- `{r.case_id}` ({r.split}) {r.question}  \n  {detail}.{why}")
            o.append("")

    # iterations
    o += ["## Iterations", "", "| iteration | dev score | changes | fixed | broke | outcome |", "|---|---|---|---|---|---|"]
    for it in its:
        ch = ", ".join(c["target"] for c in it.get("changes", [])) or "-"
        o.append(f"| {it['n']} | {it['dev']['passed']}/{it['dev']['n']} | {ch} | {', '.join(it.get('fixed', [])) or '-'} "
                 f"| {', '.join(it.get('broke', [])) or '-'} | {it.get('note', '')} |")
    o.append("")
    best_so_far = its[0]["dev"]["passed"] if its else 0
    for it in its[1:]:
        cats = ", ".join(f"{v} {k}" for k, v in it.get("categories", {}).items())
        o += [f"### Iteration {it['n']}", "", f"Failures going in: {cats or 'n/a'}.", ""]
        for c in it.get("changes", []):
            o.append(f"- **{c['category']} -> `{c['target']}`**: {c['rationale']}  \n  targets: {', '.join(c['addresses'])}")
            if c["target"].startswith("prompt."):
                o += ["", "```diff", _diff(c["before"], c["after"]), "```"]
            else:
                o.append(f"  `{c['before']}` -> `{c['after']}`")
        o += ["", f"Dev score {best_so_far} -> {it['dev']['passed']} ({it['note']}). Tokens: {it.get('tokens', 0):,}.", ""]
        if it["kept"]:
            best_so_far = it["dev"]["passed"]

    # what was built
    o += ["## The generated agent", "", "**Tools**", "", "| tool | attached | reason |", "|---|---|---|"]
    for t in final.tool_decisions:
        o.append(f"| {t.name} | {'yes' if t.attached else 'no'} | {t.reason} |")
    o += ["", "**Retrieval**", ""]
    o.append(f"- chunks of {final.chunking.size} words (overlap {final.chunking.overlap}); top-{final.retrieval.k}, "
             f"{final.retrieval.mode} with dense weight {final.retrieval.dense_weight}, neighbours "
             f"{'on' if final.retrieval.expand_neighbors else 'off'}, query rewrite {'on' if final.retrieval.query_rewrite else 'off'}")
    o += [f"- {w}" for w in v1.config_rationale]
    if ground:
        o += ["", "**Groundability** (checked before generation)", "", "| topic | verdict | evidence |", "|---|---|---|"]
        for g in ground:
            o.append(f"| {g['topic']} | {g['final']} | sim {g['max_similarity']}, quote {'verified' if g['quote_found'] else 'not verified'}"
                     f"{'; ' + '; '.join(g['reasons']) if g['reasons'] else ''} |")
    o += ["", "<details><summary>Final system prompt</summary>", "", "```", final.system_prompt, "```", "", "</details>", ""]

    # eval set
    kinds = Counter(c["kind"] for c in evals["cases"])
    splits = Counter(c["split"] for c in evals["cases"])
    o += ["## Eval set", "",
          f"{len(evals['cases'])} generated cases ({', '.join(f'{v} {k}' for k, v in kinds.items())}); "
          f"{splits.get('dev', 0)} dev / {splits.get('holdout', 0)} holdout. "
          f"{len(evals['rejected'])} generated cases were rejected by validation:", ""]
    for r in evals["rejected"]:
        o.append(f"- [{r['kind']}] {r['question'][:110]} -- *{r['reason']}*")
    o.append("")

    # judge
    o += ["## How far to trust the judge", ""]
    if audit:
        o += ["Answers that passed were corrupted on purpose and re-scored through the same runtime checks and judge:", "",
              "| corruption | should | caught |", "|---|---|---|"]
        for k, v in audit["detection"].items():
            o.append(f"| {k.replace('_', ' ')} | {'pass' if k == 'padded_right' else 'fail'} | {v['caught']}/{v['n']} |")
        pw = audit.get("pairwise", {})
        if pw.get("n"):
            o.append(f"\nPairwise, asked in both orders: the correct answer won {pw['correct_wins']}/{pw['n']} times; "
                     f"{pw['ties_from_inconsistency']} verdicts flipped with the order and were scored as ties.")
        missed = [p for p in audit["probes"] if not p["caught"]]
        if missed:
            o.append("\nMissed: " + "; ".join(f"{p['perturbation']} on {p['case_id']}" for p in missed) + ".")
    usage = f.get("usage", {})
    o.append(f"\nThe LLM judge was overruled {_pct(fm.get('judge_overrules_per_case'))} times per case on average "
             "(a credited fact whose quoted span was not in the answer, or an 'unsupported' claim whose numbers were in the context).")
    o.append("")

    # caveats
    roles = sorted((usage.get("by_role") or {}).keys())
    o += ["## Caveats", "",
          f"- {n} cases is a small sample; read the intervals, not the point estimates.",
          "- The eval questions are generated by an LLM from the same documents. They test what the documents say, "
          "not what real users will ask; the rejected-case list above shows what validation caught, not what it missed.",
          "- Key-fact matching is strict about numbers and loose about wording. A correct answer phrased very differently "
          "can be marked as missing a fact (the LLM judge can credit it, but only with a verifiable quote).",
          "- The optimizer only sees dev failures. If holdout did not improve, the fixes did not generalise.",
          f"- Models by role: {', '.join(roles) or 'see trace.jsonl'}. Full prompts and outputs are in trace.jsonl."]
    if usage:
        o += ["", "## Cost", "", f"{usage.get('calls', 0)} LLM calls, {usage.get('tokens', 0):,} tokens, "
              f"{sc.get('minutes', '?')} minutes.", "", "| role | calls | cached | tokens |", "|---|---|---|---|"]
        for role, u in (usage.get("by_role") or {}).items():
            o.append(f"| {role} | {u['calls']} | {u['cached']} | {u['prompt_tokens'] + u['completion_tokens']:,} |")
    return "\n".join(o).rstrip() + "\n"


def write_report(run: Path) -> Path:
    p = run / "report.md"
    p.write_text(render(run), encoding="utf-8")
    return p


def write_partial_report(run: Path, stage: str, reason: str, graded: list[dict]) -> Path:
    """report.md for a run that stopped after its agent was generated."""
    req = _load(run / "requirements.json", {})
    agent = AgentSpec.load(run / "agent.json")
    evals = _load(run / "evals.json")
    o = [f"# ForgeAI partial report: {agent.name}", "", f"> {req.get('brief', '').strip()}", "",
         "## The run did not finish", "",
         f"It stopped during the **{stage}** stage: {reason}", "",
         "A finished run reports scores, failure diagnoses and a judge audit. This one has no final score, "
         "so do not treat the agent as tested.", "",
         "## What there is", "",
         f"- `agent.json` (version {agent.version}), which the chat runner loads like any other: `forge chat <this folder>`",
         "- `requirements.md`",
         f"- `evals.json`, {len(evals['cases'])} cases" if evals else "- no eval set: the run stopped before one was written",
         ""]
    if gaps := req.get("gaps"):
        o += ["## What the documents do not cover", "", "The agent is told to refuse these:", ""]
        o += [f"- {g['topic']}" for g in gaps] + [""]

    o += ["## What was graded", ""]
    if graded:
        failed = [g for g in graded if not g["passed"]]
        total = sum(c["split"] == "dev" for c in evals["cases"]) if evals else len(graded)
        o += [f"{len(graded) - len(failed)} of {len(graded)} graded cases passed on the first version of the agent, "
              f"out of {total} dev cases. This is not a score: the rest were never run.", ""]
        o += [f"- failed: {g['question']} ({'; '.join(g['reasons'])})" for g in failed]
    else:
        o.append("No eval case was graded.")

    o += ["", "## To finish", "",
          "Run the same command again; finished model calls replay from the cache. After a provider's daily limit, "
          "wait for the allowance to refill first, or set `FORGE_PROVIDER=ollama` to start again on local models.", ""]
    p = run / "report.md"
    p.write_text("\n".join(o), encoding="utf-8")
    return p
