import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.prompt import Prompt
from rich.table import Table

from forge.config import ROLES, ROOT, load_settings

# Windows consoles default to cp1252 and choke on rich's box characters
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure") and (_s.encoding or "").lower() != "utf-8":
        _s.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


def resolve_inputs(source: Path | None, brief: Path | None, docs: Path | None) -> tuple[str, Path]:
    """Accept either a folder holding brief.md + docs/, or explicit --brief/--docs."""
    if source is not None:
        brief = brief or next((source / n for n in ("brief.md", "brief.txt") if (source / n).exists()), None)
        docs = docs or (source / "docs" if (source / "docs").is_dir() else source)
    if brief is None or docs is None:
        raise typer.BadParameter("give a folder with brief.md and docs/, or --brief and --docs")
    text = brief.read_text(encoding="utf-8") if brief.exists() else str(brief)
    return text, docs


def default_out(source: Path | None, docs: Path) -> Path:
    name = (source or docs.parent).resolve().name
    return ROOT / "runs" / name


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
    brief: Path = typer.Option(None, help="brief file (or the brief text itself)"),
    docs: Path = typer.Option(None, help="document folder"),
    out: Path = typer.Option(None, help="run directory"),
    auto: bool = typer.Option(False, help="don't ask questions, assume the defaults"),
):
    """Interview the requester and write requirements.json / requirements.md."""
    import json

    from forge.docs import load_folder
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
        colour = {"supported": "green", "partial": "yellow", "unsupported": "red"}[c.final]
        console.print(f"[{colour}]{c.final:>11}[/{colour}]  {c.topic}  [dim]{'; '.join(c.reasons)}[/dim]")
    if req.gaps:
        console.print(f"[red]{len(req.gaps)} requested topic(s) are not covered by the documents "
                      f"and will be refused, not guessed.[/red]")

    (out / "requirements.json").write_text(req.model_dump_json(indent=2), encoding="utf-8")
    (out / "requirements.md").write_text(req.to_markdown(), encoding="utf-8")
    console.print(Markdown(req.to_markdown()))
    console.print(f"\n[green]wrote[/green] {out / 'requirements.md'}  ({llm.usage.tokens} tokens)")


@app.callback()
def main():
    pass


if __name__ == "__main__":
    app()
