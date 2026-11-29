import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.prompt import Prompt
from rich.table import Table

from forge.config import ROLES, ROOT, load_settings

# Windows consoles default to cp1252 and choke on rich's box characters
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure") and (_s.encoding or "").lower() != "utf-8":
        _s.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(add_completion=False)
console = Console()


def resolve_inputs(source: Path | None, brief: str | Path | None, docs: Path | None) -> tuple[str, Path]:
    """Accept either a folder holding brief.md + docs/, or explicit --brief/--docs."""
    if source is not None:
        brief = brief or next((source / n for n in ("brief.md", "brief.txt") if (source / n).exists()), None)
        docs = docs or (source / "docs" if (source / "docs").is_dir() else source)
    if brief is None or docs is None:
        raise typer.BadParameter("give a folder with brief.md and docs/, or --brief and --docs")
    return _brief_text(brief), docs


def _brief_text(brief: str | Path) -> str:
    """The brief is either a file or the paragraph itself. It stays a string until it is known to be
    a file: as a Path, Windows rewrites "and/or" to "and\\or"."""
    try:
        is_file = Path(brief).is_file()
    except (OSError, ValueError):  # a paragraph is often too long or odd to be a file name
        is_file = False
    if is_file:
        return Path(brief).read_text(encoding="utf-8-sig")
    if str(brief).strip().lower().endswith((".md", ".txt")):
        raise typer.BadParameter(f"brief file not found: {brief}")
    return str(brief)


def default_out(source: Path | None, docs: Path) -> Path:
    name = (source or docs.parent).resolve().name
    return ROOT / "runs" / name


def cli_approve(req):
    """Human checkpoint: the requester signs off on (or edits) the requirements before anything is generated."""
    import getpass

    from pydantic import ValidationError

    from forge.intake.requirements import Requirements

    while True:
        console.print(Markdown(req.to_markdown()))
        choice = Prompt.ask("approve these requirements?  [y]es / [e]dit / [n]o, stop", choices=["y", "e", "n"], default="y")
        if choice == "y":
            req.approved_by = getpass.getuser()
            return req
        if choice == "n":
            raise typer.Exit(1)
        edited = typer.edit(req.model_dump_json(indent=2), extension=".json")
        if edited:
            try:
                req = Requirements.model_validate_json(edited)
            except ValidationError as e:
                console.print(f"[red]not valid, keeping the previous version:[/red] {e}")


def cli_ask(question: str, default: str) -> str:
    console.print(f"\n[bold]{question}[/bold]")
    return Prompt.ask("[dim]answer (enter to accept default)[/dim]", default=default, show_default=True)


@app.command()
def models(provider: str = typer.Option(None, help="groq or ollama")):
    """Show which model each pipeline role will use."""
    s = load_settings(provider)
    t = Table(title=f"provider: {s.provider.name}")
    t.add_column("role")
    t.add_column("model")
    for r in ROLES:
        t.add_row(r, s.model(r))
    console.print(t)


@app.command()
def intake(
    source: Path = typer.Argument(None, help="folder containing brief.md and docs/"),
    brief: str = typer.Option(None, help="brief file (or the brief text itself)"),
    docs: Path = typer.Option(None, help="document folder"),
    out: Path = typer.Option(None, help="run directory"),
    auto: bool = typer.Option(False, help="don't ask questions, assume the defaults"),
):
    """Interview the requester and write requirements.json / requirements.md."""
    import json

    from forge.agent.spec import portable_path
    from forge.docs import load_folder, separate_brief
    from forge.intake.groundability import apply_groundability
    from forge.intake.interviewer import auto_answer, interview
    from forge.rag.chunker import ChunkingConfig, chunk_all
    from forge.rag.index import Index
    from forge.intake.profile import profile_documents
    from forge.llm import LLM

    brief_text, docs_dir = resolve_inputs(source, brief, docs)
    out = out or default_out(source, docs_dir)
    out.mkdir(parents=True, exist_ok=True)

    documents, skipped = load_folder(docs_dir)
    documents, brief_copies = separate_brief(documents, brief_text)
    skipped += [f"{name}: same text as the brief, not used as a source" for name in brief_copies]
    for s in skipped:
        console.print(f"[yellow]skipped[/yellow] {s}")
    if not documents:
        raise typer.Exit("no usable documents found")

    llm = LLM(trace_path=out / "trace.jsonl")
    with console.status("reading documents"):
        profiles = profile_documents(documents, llm)
    req = interview(llm, brief_text, profiles, ask=auto_answer if auto else cli_ask)

    with console.status("checking the documents can support each topic"):
        index = Index(chunk_all(documents, ChunkingConfig()))
        checks = apply_groundability(llm, index, req)
    (out / "groundability.json").write_text(
        json.dumps([c.model_dump() for c in checks], indent=2), encoding="utf-8"
    )
    for c in checks:
        colour = {"supported": "green", "partial": "yellow", "unsupported": "red", "tool": "cyan"}[c.final]
        console.print(f"[{colour}]{c.final:>11}[/{colour}]  {c.topic}  [dim]{'; '.join(c.reasons)}[/dim]")
    if req.gaps:
        console.print(f"[red]{len(req.gaps)} requested topic(s) are not covered by the documents "
                      f"and will be refused, not guessed.[/red]")

    (out / "run.json").write_text(json.dumps({"docs_dir": portable_path(docs_dir), "ignored_files": brief_copies}, indent=2), encoding="utf-8")
    (out / "requirements.json").write_text(req.model_dump_json(indent=2), encoding="utf-8")
    (out / "requirements.md").write_text(req.to_markdown(), encoding="utf-8")
    console.print(Markdown(req.to_markdown()))
    console.print(f"\n[green]wrote[/green] {out / 'requirements.md'}  ({llm.usage.tokens} tokens)")


@app.command()
def build(
    source: Path = typer.Argument(None, help="folder containing brief.md and docs/"),
    brief: str = typer.Option(None, help="brief file (or the brief text itself)"),
    docs: Path = typer.Option(None, help="document folder"),
    out: Path = typer.Option(None, help="run directory"),
    auto: bool = typer.Option(False, help="unattended: accept default answers to the interview"),
    max_tokens: int = typer.Option(None, help="token budget for the whole run"),
    max_minutes: float = typer.Option(None, help="time budget for the whole run"),
    tournament: int = typer.Option(0, help="number of candidate prompts to compete (2-3), 0 to skip"),
    seed: int = typer.Option(7),
):
    """Run the whole factory: interview, generate, test, fix, report."""
    from forge.intake.interviewer import auto_answer
    from forge.llm import BudgetExceeded
    from forge.optimize.loop import Budget
    from forge.pipeline import Incomplete
    from forge.pipeline import build as run_build

    brief_text, docs_dir = resolve_inputs(source, brief, docs)
    out = out or default_out(source, docs_dir)

    def emit(kind, data):
        if kind == "stage":
            extra = data.get("final") or data.get("error") or ""
            console.print(f"[cyan]{data['name']:<14}[/cyan] {data['status']} [dim]{extra}[/dim]")
        elif kind == "case":
            mark = "[green].[/green]" if data["passed"] else "[red]x[/red]"
            console.print(f"  {mark} {data['label']:<18} {data['case_id']:<7} {data['question'][:60]}  "
                          f"[dim]{'; '.join(data['reasons'])[:70]}[/dim]")
        elif kind == "changes":
            for c in data["changes"]:
                console.print(f"  [magenta]fix[/magenta] {c['category']} -> {c['target']}: {c['rationale'][:90]}")
        elif kind == "iteration":
            d = data["dev"]
            console.print(f"[bold]iteration {data['n']}[/bold] dev {d['passed']}/{d['n']}  {data['note']}")

    try:
        res = run_build(brief_text, docs_dir, out, ask=auto_answer if auto else cli_ask,
                        approve=None if auto else cli_approve,
                        budget=Budget(max_tokens=max_tokens, max_minutes=max_minutes), seed=seed,
                        tournament=tournament, emit=emit)
    except Incomplete as e:
        console.print(f"[red]stopped before the run finished:[/red] {escape(e.reason)}\n"
                      f"the agent (not fully tested) and a partial report are in {escape(str(e.out))}\n"
                      f"rerun the same command later; completed model calls replay from the cache")
        raise typer.Exit(2)
    except BudgetExceeded as e:
        # ran out before there was anything to report; finished calls are cached, so a rerun resumes cheaply
        console.print(f"[red]stopped before a report could be written:[/red] {e}\n"
                      f"rerun the same command later; completed model calls replay from the cache")
        raise typer.Exit(2)
    base, final = res["scorecards"]
    console.print(f"\n[bold]{base.line()}[/bold]\n[bold]{final.line()}[/bold]\nstopped: {res['summary']['stop_reason']}")
    console.print(f"[green]artifacts in[/green] {out}")


@app.command()
def regress(
    old_run: Path = typer.Argument(..., help="a finished run"),
    new_docs: Path = typer.Argument(..., help="the changed document folder"),
    out: Path = typer.Option(None, help="where to write the regression run"),
):
    """Documents changed: regenerate the agent and replay the old eval set against it."""
    from forge.regress import run_regression

    out = out or old_run.parent / f"{old_run.name}-regression"

    def emit(kind, data):
        if kind == "case":
            mark = "[green].[/green]" if data["passed"] else "[red]x[/red]"
            console.print(f"  {mark} {data['case_id']:<7} {data['question'][:70]}")
        elif kind == "stage":
            console.print(f"[cyan]{data['name']}[/cyan] {data['status']}")

    reg = run_regression(old_run, new_docs, out, emit=emit)
    console.print(Markdown((out / "regression.md").read_text(encoding="utf-8")))
    console.print(reg.counts)


@app.command()
def compare(
    run: Path = typer.Argument(..., help="a finished run"),
    agent_file: Path = typer.Argument(..., help="another agent definition, e.g. a hand-written one"),
):
    """Score another agent on a run's eval set and write factory_vs_human.md."""
    from forge.compare import compare as run_compare

    def show(r):
        mark = "[green]pass[/green]" if r.passed else "[red]FAIL[/red]"
        console.print(f"{mark} {r.case_id:<7} {r.question[:70]}")

    out = run_compare(run, agent_file, emit=show)
    console.print(Markdown(out.read_text(encoding="utf-8")))


@app.command()
def report(run: Path = typer.Argument(..., help="finished run directory")):
    """(Re)render report.md from a run's artifacts."""
    from forge.report import write_report

    p = write_report(run)
    console.print(Markdown(p.read_text(encoding="utf-8")))


@app.command()
def generate(run: Path = typer.Argument(..., help="run directory produced by `forge intake`")):
    """Generate the agent definition from requirements + documents."""
    import json

    from forge.agent.generator import generate_agent
    from forge.agent.spec import AgentSpec
    from forge.docs import load_folder
    from forge.intake.requirements import Requirements
    from forge.llm import LLM

    req = Requirements.model_validate_json((run / "requirements.json").read_text(encoding="utf-8"))
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    docs_dir = AgentSpec.model_construct(docs_dir=meta["docs_dir"]).docs_path()
    ignored = meta.get("ignored_files", [])
    documents, _ = load_folder(docs_dir, ignored)

    llm = LLM(trace_path=run / "trace.jsonl")
    spec = generate_agent(llm, req, documents, docs_dir)
    spec.ignored_files = ignored
    spec.save(run / "agent.json")

    for t in spec.tool_decisions:
        mark = "[green]attached[/green]" if t.attached else "[dim]skipped[/dim] "
        console.print(f"{mark}  {t.name:<13} [dim]{t.reason}[/dim]")
    for w in spec.config_rationale:
        console.print(f"[cyan]config[/cyan]    {w}")
    console.print(f"\n{spec.system_prompt}\n")
    console.print(f"[green]wrote[/green] {run / 'agent.json'}")


@app.command()
def evals(
    run: Path = typer.Argument(..., help="run directory with requirements.json and agent.json"),
    seed: int = typer.Option(7),
):
    """Generate the eval set from the documents."""
    from forge.agent.spec import AgentSpec
    from forge.docs import load_folder
    from forge.evals.generator import build_evals
    from forge.intake.requirements import Requirements
    from forge.llm import LLM

    req = Requirements.model_validate_json((run / "requirements.json").read_text(encoding="utf-8"))
    spec = AgentSpec.load(run / "agent.json")
    documents, _ = load_folder(spec.docs_path(), spec.ignored_files)
    llm = LLM(trace_path=run / "trace.jsonl")
    es = build_evals(llm, req, documents, spec.tools, seed=seed)
    (run / "evals.json").write_text(es.model_dump_json(indent=2), encoding="utf-8")

    t = Table(title=f"{len(es.cases)} eval cases")
    for col in ("id", "split", "expect", "question", "key facts"):
        t.add_column(col, overflow="fold")
    for c in es.cases:
        t.add_row(c.id, c.split, c.expect, c.question, "; ".join(c.key_facts))
    console.print(t)
    console.print(es.summary())
    for r in es.rejected:
        console.print(f"[dim]rejected[/dim] [{r.kind}] {r.question[:80]}  [yellow]{r.reason}[/yellow]")


@app.command("eval")
def eval_cmd(
    run: Path = typer.Argument(..., help="run directory with agent.json and evals.json"),
    agent_file: Path = typer.Option(None, "--agent", help="evaluate a different agent definition on this run's evals"),
    split: str = typer.Option("all", help="all | dev | holdout"),
    no_llm_judge: bool = typer.Option(False, help="deterministic checks only"),
):
    """Run the eval set against an agent and print the scorecard."""
    from forge.evals.generator import EvalSet
    from forge.evals.judge import Judge, run_cases
    from forge.evals.scorecard import scorecard
    from forge.llm import LLM
    from forge.runtime import Agent

    es = EvalSet.model_validate_json((run / "evals.json").read_text(encoding="utf-8"))
    cases = es.cases if split == "all" else es.split(split)
    llm = LLM(trace_path=run / "trace.jsonl")
    agent = Agent.from_file(agent_file or run / "agent.json", llm)
    judge = Judge(llm, use_llm=not no_llm_judge)

    def show(r):
        mark = "[green]pass[/green]" if r.passed else "[red]FAIL[/red]"
        console.print(f"{mark} {r.case_id:<7} {r.question[:70]}  [dim]{'; '.join(r.reasons)}[/dim]")

    results = run_cases(agent, judge, cases, on_result=show)
    sc = scorecard(results, label=(agent_file or run / "agent.json").stem, usage=llm.usage.snapshot())
    import json as _json

    (run / "eval_results.json").write_text(_json.dumps([r.model_dump() for r in results], indent=2), encoding="utf-8")
    console.print(f"\n[bold]{sc.line()}[/bold]")
    console.print(sc.metrics)


@app.command()
def audit(run: Path = typer.Argument(..., help="run directory after `forge eval`")):
    """Feed the judge answers that were broken on purpose and report what it catches."""
    from forge.evals.audit import run_audit
    from forge.evals.generator import EvalSet
    from forge.evals.judge import CaseResult, Judge
    from forge.llm import LLM
    from forge.runtime import Agent

    es = EvalSet.model_validate_json((run / "evals.json").read_text(encoding="utf-8"))
    import json as _json

    results = [CaseResult.model_validate(x) for x in _json.loads((run / "eval_results.json").read_text(encoding="utf-8"))]
    llm = LLM(trace_path=run / "trace.jsonl")
    agent = Agent.from_file(run / "agent.json", llm)
    rep = run_audit(agent, Judge(llm), es.cases, results)
    (run / "judge_audit.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")

    t = Table(title="judge audit")
    for col in ("perturbation", "expected", "caught"):
        t.add_column(col)
    for k, v in rep.detection.items():
        exp = "pass" if k == "padded_right" else "fail"
        t.add_row(k, exp, f"{v['caught']}/{v['n']}")
    console.print(t)
    console.print(f"pairwise (position-swapped): {rep.pairwise}")
    for p in rep.probes:
        if not p.caught:
            console.print(f"[red]missed[/red] {p.perturbation} on {p.case_id}: got {p.got} [dim]{p.detail}[/dim]")


@app.command()
def chat(
    agent_file: Path = typer.Argument(..., help="agent.json produced by the factory"),
    ask: str = typer.Option(None, "--ask", "-q", help="ask a single question and exit"),
):
    """Chat with any generated agent definition."""
    from forge.llm import LLM
    from forge.runtime import Agent

    if agent_file.is_dir():
        agent_file = agent_file / "agent.json"
    llm = LLM()
    with console.status("loading documents"):
        agent = Agent.from_file(agent_file, llm)
    console.print(f"[bold]{agent.spec.name}[/bold] [dim]({len(agent.docs)} documents, tools: "
                  f"{', '.join(agent.spec.tools) or 'none'})[/dim]")

    history: list[tuple[str, str]] = []
    while True:
        q = ask or Prompt.ask("\n[bold cyan]you[/bold cyan]")
        if q.strip().lower() in ("exit", "quit", ":q"):
            break
        a = agent.answer(q, history)
        style = "yellow" if a.refused else "white"
        console.print(f"[bold]{agent.spec.name}[/bold] [{style}]{a.answer}[/{style}]")
        for t in a.tool_calls:
            console.print(f"  [magenta]tool[/magenta] {t.name}({t.args}) -> {t.result[:120]}")
        for c in a.citations:
            mark = "[green]verified[/green]" if c.verified else "[red]unverified[/red]" if c.quote else "[dim]no quote[/dim]"
            console.print(f"  [dim]source[/dim] {c.doc} {mark} [dim]{c.quote[:90]}[/dim]")
        for e in a.contract_errors:
            console.print(f"  [red]contract[/red] {e}")
        console.print(f"  [dim]{a.confidence} confidence, {a.seconds}s[/dim]")
        history.append((q, a.answer))
        if ask:
            break


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context):
    """ForgeAI: run `forge` on its own for the interactive session, or use a command below."""
    if ctx.invoked_subcommand is None:
        from forge.shell import run_shell

        run_shell(console)


if __name__ == "__main__":
    app()
