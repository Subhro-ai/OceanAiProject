"""The interactive session: `forge` with no arguments.

A prompt with history and completion, slash commands for the whole factory, a live
view of a build while it runs (interview questions and the sign-off are answered
inline), and a chat mode that talks to any generated agent.
"""

import json
import os
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from prompt_toolkit import PromptSession
from prompt_toolkit import prompt as pt_prompt
from prompt_toolkit.completion import Completer, Completion, PathCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import HTML, fragment_list_to_text, to_formatted_text
from prompt_toolkit.history import FileHistory
from prompt_toolkit.styles import Style
from rich.console import Group
from rich.live import Live
from rich.markup import escape
from rich.markdown import Markdown
from rich.padding import Padding
from rich.panel import Panel
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from forge.config import ROLES, ROOT, load_settings

RUNS = ROOT / "runs"
HISTORY = ROOT / ".cache" / "shell_history"
ACCENT = "#4f9cf9"

STAGES = [
    ("intake", "Interview"),
    ("groundability", "Groundability"),
    ("checkpoint", "Sign-off"),
    ("generate", "Generate agent"),
    ("evals", "Generate evals"),
    ("tournament", "Prompt tournament"),
    ("baseline", "Test and fix"),
    ("holdout", "Holdout"),
    ("audit", "Judge audit"),
    ("done", "Report"),
]


class Cancelled(Exception):
    pass


@dataclass
class Command:
    fn: Callable
    usage: str
    help: str
    complete: str = ""  # "run" | "path" | "provider"
    chat_only: bool = False


# run data


def run_names() -> list[str]:
    if not RUNS.exists():
        return []
    return sorted(d.name for d in RUNS.iterdir() if (d / "agent.json").exists())


def _read(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _short(p: Path) -> Path:
    return p.relative_to(ROOT) if p.is_relative_to(ROOT) else p


def _pct(b: dict | None) -> str:
    return f"{b['rate']:.0%}" if b else "-"


def _score(b: dict | None) -> str:
    if not b:
        return "-"
    return f"{b['passed']}/{b['n']}  {b['rate']:.0%}  [dim]CI {b['ci'][0]:.0%}-{b['ci'][1]:.0%}[/dim]"


def final_results(run: Path) -> list[dict]:
    """The answers the final agent gave: its best dev iteration plus the holdout."""
    its = [json.loads(x) for x in (run / "iterations.jsonl").read_text(encoding="utf-8").splitlines()
           if x.strip()] if (run / "iterations.jsonl").exists() else []
    best = max([i["n"] for i in its if i.get("kept")] or [0])
    return _read(run / "results" / f"dev_iter{best}.json", []) + _read(run / "results" / "holdout_final.json", [])


# the live build view


class BuildView:
    def __init__(self, name: str, interactive: bool, tournament: int):
        self.name = name
        self.t0 = time.monotonic()
        self.stages = [(k, n) for k, n in STAGES
                       if (k != "checkpoint" or interactive) and (k != "tournament" or tournament > 1)]
        self.status: dict[str, str] = {}
        self.detail: dict[str, str] = {}
        self.cases: list[dict] = []
        self.label = ""
        self.iterations: list[str] = []
        self.tokens = 0
        self.spinner = Spinner("dots", style=ACCENT)

    def on_event(self, kind: str, d: dict):
        self.tokens = d.get("tokens", self.tokens)
        if kind == "stage":
            name, status = d["name"], d["status"]
            if status == "start":
                for k, s in self.status.items():  # a stage starting means the one before it finished
                    if s == "running":
                        self.status[k] = "done"
                self.status[name] = "running"
            else:
                self.status[name] = "error" if status == "error" else "done"
                self.detail[name] = self._detail(name, d)
        elif kind == "case":
            if d["label"] != self.label:
                self.label, self.cases = d["label"], []
            self.cases.append(d)
            ok = sum(c["passed"] for c in self.cases)
            key = "holdout" if d["label"].startswith("holdout") else "baseline"
            self.detail[key] = f"{d['label']}: {ok}/{len(self.cases)} passing so far"
        elif kind == "changes":
            for c in d["changes"]:
                self.iterations.append(f"  [magenta]fix[/magenta] {c['category'].replace('_', ' ')} -> "
                                       f"{c['target']}  [dim]{escape(c['rationale'][:70])}[/dim]")
        elif kind == "iteration":
            dv = d["dev"]
            mark = "[green]kept[/green]" if d.get("kept") or d["n"] == 0 else "[yellow]reverted[/yellow]"
            note = "baseline" if d["n"] == 0 else f"{mark} [dim]{escape(d['note'])}[/dim]"
            self.iterations.append(f"[bold]iteration {d['n']}[/bold]  dev {dv['passed']}/{dv['n']}  {note}")

    @staticmethod
    def _detail(name: str, d: dict) -> str:
        if name == "intake":
            return f"{d.get('questions', 0)} question(s)"
        if name == "groundability":
            counts: dict[str, int] = {}
            for c in d.get("checks", []):
                counts[c["final"]] = counts.get(c["final"], 0) + 1
            return " · ".join(f"{v} {k}" for k, v in counts.items())
        if name == "generate":
            tools = [t["name"] for t in d.get("tools", []) if t.get("attached")]
            return "tools: " + (", ".join(tools) or "none")
        if name == "evals":
            return f"{d.get('total', 0)} cases · " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in d.get("by_kind", {}).items())
        if name == "tournament":
            return f"winner: {d.get('winner')}"
        if name == "checkpoint":
            return f"approved by {d.get('approved_by')}"
        if name == "audit" and d.get("error"):
            return f"[red]{d['error'][:60]}[/red]"
        return ""

    def __rich__(self):
        mins, secs = divmod(int(time.monotonic() - self.t0), 60)
        head = Text.assemble(("building ", "dim"), (self.name, "bold"), (f"   {mins}:{secs:02d}", "dim"),
                             (f"   {self.tokens:,} tokens" if self.tokens else "", "dim"))
        rows = Table.grid(padding=(0, 1))
        rows.add_column(width=2)
        rows.add_column(width=18)
        rows.add_column()
        for key, label in self.stages:
            s = self.status.get(key, "pending")
            icon = {"done": Text("✓", style="green"), "error": Text("!", style="red"),
                    "pending": Text("·", style="dim")}.get(s, self.spinner)
            rows.add_row(icon, Text(label, style="bold" if s == "running" else "dim" if s == "pending" else ""),
                         Text.from_markup(self.detail.get(key, "")))
        parts = [head, Text(""), rows]
        if self.iterations:
            parts += [Text("")] + [Text.from_markup(x) for x in self.iterations[-8:]]
        if self.cases and self.status.get("done") != "done":
            parts.append(Text(""))
            for c in self.cases[-5:]:
                mark = "[green].[/green]" if c["passed"] else "[red]x[/red]"
                why = "; ".join(c.get("reasons", []))[:50]
                parts.append(Text.from_markup(f"  {mark} [dim]{c['case_id']:<7}[/dim] {escape(c['question'][:62])}  [dim]{escape(why)}[/dim]"))
        return Panel(Group(*parts), border_style="dim", padding=(1, 2))


# completion


class _Completer(Completer):
    def __init__(self, shell: "Shell"):
        self.shell = shell
        self.paths = PathCompleter(expanduser=True)

    def get_completions(self, document, event):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        parts = text.split(" ")
        if len(parts) == 1:
            for name, c in self.shell.commands.items():
                if name.startswith(parts[0][1:]) and (not c.chat_only or self.shell.agent):
                    yield Completion("/" + name, start_position=-len(parts[0]), display_meta=c.help)
            return
        cmd = self.shell.commands.get(parts[0][1:])
        word = parts[-1]
        if not cmd or word.startswith("-"):
            return
        if cmd.complete == "run":
            for r in run_names():
                if r.startswith(word):
                    yield Completion(r, start_position=-len(word))
        elif cmd.complete == "provider":
            for p in ("groq", "ollama"):
                if p.startswith(word):
                    yield Completion(p, start_position=-len(word))
        elif cmd.complete == "path":
            yield from self.paths.get_completions(Document(word, len(word)), event)


# the session


class Shell:
    def __init__(self, console):
        self.console = console
        self.run: Path | None = None
        self.agent = None
        self.history: list[tuple[str, str]] = []
        self.llm = None
        self.build_tokens = 0
        self.commands: dict[str, Command] = {
            "help": Command(self.cmd_help, "/help", "show the commands"),
            "runs": Command(self.cmd_runs, "/runs", "list finished runs and their scores"),
            "open": Command(self.cmd_open, "/open <run>", "make a run current and show its scorecard", "run"),
            "report": Command(self.cmd_report, "/report [run]", "print the run's report.md", "run"),
            "fails": Command(self.cmd_fails, "/fails [run]", "what still fails, and why", "run"),
            "evals": Command(self.cmd_evals, "/evals [run]", "the eval set the factory wrote", "run"),
            "agent": Command(self.cmd_agent, "/agent [run]", "the generated agent: tools, retrieval, prompt", "run"),
            "chat": Command(self.cmd_chat, "/chat [run]", "talk to a run's agent", "run"),
            "new": Command(self.cmd_new, "/new", "start a new agent: brief, documents, build"),
            "build": Command(self.cmd_build, "/build <folder> [--auto] [--max-tokens N] [--tournament N]",
                             "build from a folder with brief.md and docs/", "path"),
            "compare": Command(self.cmd_compare, "/compare <agent.json>", "score another agent on the current run's evals", "path"),
            "regress": Command(self.cmd_regress, "/regress <docs folder>", "documents changed: replay the old evals", "path"),
            "models": Command(self.cmd_models, "/models", "which model each role uses"),
            "provider": Command(self.cmd_provider, "/provider groq|ollama", "switch the model provider", "provider"),
            "clear": Command(self.cmd_clear, "/clear", "clear the screen (and the chat history in chat)"),
            "back": Command(self.cmd_back, "/back", "leave chat", chat_only=True),
            "quit": Command(self.cmd_quit, "/quit", "leave forge"),
        }
        self.commands["exit"] = self.commands["quit"]
        HISTORY.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.session = PromptSession(
                history=FileHistory(str(HISTORY)), completer=_Completer(self), complete_while_typing=True,
                bottom_toolbar=self.toolbar, style=Style.from_dict({"bottom-toolbar": "noreverse #8b95a7 bg:default"}),
            )
        except Exception:  # not a Windows console (Git Bash's mintty, some IDE panes): plain input instead
            self.session = None

    def read(self, message, completer=None) -> str:
        if self.session is None:
            return input(fragment_list_to_text(to_formatted_text(message)))
        return pt_prompt(message, completer=completer)

    # chrome

    def settings(self):
        return load_settings()

    def tokens(self) -> int:
        return self.build_tokens + (self.llm.usage.tokens if self.llm else 0)

    def toolbar(self):
        s = self.settings()
        where = f"chat with <b>{self.agent.spec.name}</b>" if self.agent else (
            f"run <b>{self.run.name}</b>" if self.run else "no run open")
        return HTML(f" {s.provider.name} · agent {s.model('agent')} · {where} · "
                    f"{self.tokens():,} tokens this session · <b>/help</b>")

    def banner(self):
        from rich import box

        from forge import logo

        s = self.settings()
        n = len(run_names())
        self.console.print()
        logo.show(self.console)
        self.console.print()
        self.console.print(Text.assemble(("  the agent that builds agents", "italic #8b95a7"),
                                         ("  ·  brief in, tested agent out", "#5f6878")))
        self.console.print()
        info = Table.grid(padding=(0, 2))
        info.add_column(style="#8b95a7")
        info.add_column()
        info.add_row("provider", f"{s.provider.name}  [#8b95a7]{s.model('agent')} answers · {s.model('judge')} judges[/]")
        info.add_row("runs", f"{n} finished in {_short(RUNS)}/")
        info.add_row("", "")
        info.add_row("start", Text.assemble(("describe the agent you need, or try ", "#8b95a7"), ("/runs", f"bold {ACCENT}"),
                                            (" ", ""), ("/chat", f"bold {ACCENT}"), (" ", ""), ("/help", f"bold {ACCENT}")))
        self.console.print(Padding(Panel(info, box=box.ROUNDED, border_style="#2a3b5c", padding=(1, 2), expand=False),
                                   (0, 0, 1, 2)))

    def prompt_text(self):
        if self.agent:
            return HTML(f"<b><style fg='#a5b4fc'>{self.agent.spec.name}</style></b> › ")
        return HTML(f"<b><style fg='{ACCENT}'>forge</style></b> › ")

    # loop

    def loop(self):
        self.banner()
        while True:
            try:
                line = (self.session.prompt(self.prompt_text) if self.session else self.read(self.prompt_text())).strip()
            except KeyboardInterrupt:
                continue
            except EOFError:
                break
            if not line:
                continue
            try:
                if line.startswith("/"):
                    if self.dispatch(line) == "quit":
                        break
                elif self.agent:
                    self.ask_agent(line)
                else:
                    self.start_from_brief(line)
            except KeyboardInterrupt:
                self.console.print("[yellow]interrupted[/yellow]")
            except Cancelled as e:
                self.console.print(f"[yellow]{escape(str(e) or 'cancelled')}[/yellow]")
            except Exception as e:  # a failed command must not end the session
                self.console.print(f"[red]{type(e).__name__}:[/red] {escape(str(e))}")
        self.console.print("[dim]bye[/dim]")

    def dispatch(self, line: str):
        try:
            parts = shlex.split(line[1:], posix=os.name != "nt")
        except ValueError:
            parts = line[1:].split()
        if not parts:
            return self.cmd_help([])
        name, args = parts[0].lower(), [a.strip('"') for a in parts[1:]]
        cmd = self.commands.get(name) or next(
            (c for k, c in self.commands.items() if k.startswith(name) and len(name) >= 2), None)
        if not cmd:
            self.console.print(f"unknown command /{name}. [dim]/help lists them[/dim]")
            return None
        return cmd.fn(args)

    # helpers

    def _run_arg(self, args: list[str], need=True) -> Path | None:
        if args:
            p = RUNS / args[0] if (RUNS / args[0]).exists() else Path(args[0])
            if not (p / "agent.json").exists():
                raise Cancelled(f"no finished run at {args[0]} (try /runs)")
            self.run = p
        if need and not self.run:
            raise Cancelled("no run open: /open <run> first, or pass a run name")
        return self.run

    def _llm(self):
        from forge.llm import LLM

        if self.llm is None:
            self.llm = LLM()
        return self.llm

    def _ask_inline(self, question: str, default: str) -> str:
        self.console.print(Text.assemble(("? ", f"bold {ACCENT}"), (question, "bold")))
        if default:
            self.console.print(Text(f"  enter skips it, and the report records this assumption: {default}", style="dim"))
        # an empty answer counts as skipped, so the default is reported as assumed rather than as said
        return self.read(HTML(f"  <style fg='{ACCENT}'>›</style> ")).strip()

    def _approve_inline(self, req):
        import getpass

        import typer
        from pydantic import ValidationError

        from forge.intake.requirements import Requirements

        while True:
            self.console.print(Panel(Markdown(req.to_markdown()), title="requirements", border_style=ACCENT,
                                     padding=(1, 2)))
            ans = self.read(HTML("approve? <b>[Y]</b>es / <b>[e]</b>dit / <b>[n]</b>o, stop › ")).strip().lower()
            if ans in ("", "y", "yes"):
                req.approved_by = getpass.getuser()
                return req
            if ans in ("n", "no"):
                raise Cancelled("stopped at sign-off; nothing was generated")
            edited = typer.edit(req.model_dump_json(indent=2), extension=".json")
            if edited:
                try:
                    req = Requirements.model_validate_json(edited)
                except ValidationError as e:
                    self.console.print(f"[red]not valid, keeping the previous version:[/red] {e}")

    def _yes(self, question: str, default=True) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        ans = self.read(HTML(f"{question} <b>{hint}</b> › ")).strip().lower()
        return default if not ans else ans.startswith("y")

    # building

    def start_from_brief(self, text: str):
        if len(text.split()) < 6:
            self.console.print("[dim]To start a new agent, describe it in a sentence or more "
                               "(who it is for, what it should answer). /help lists the commands.[/dim]")
            return
        self.console.print(Text.assemble(("brief: ", "dim"), (text, "italic")))
        docs = self.read(HTML("documents folder › "),
                         completer=PathCompleter(only_directories=True, expanduser=True)).strip().strip('"')
        if not docs:
            raise Cancelled("no documents folder given")
        docs_dir = Path(docs).expanduser()
        if not docs_dir.is_dir():
            raise Cancelled(f"not a folder: {docs_dir}")
        self._build(text, docs_dir, None, interactive=self._yes("interview me and let me sign off?"))

    def cmd_new(self, args):
        brief = self.read(HTML("describe the agent you need › ")).strip()
        if brief:
            self.start_from_brief(brief)

    def cmd_build(self, args):
        from forge.cli import resolve_inputs

        if not args:
            raise Cancelled("usage: /build <folder> [--auto] [--max-tokens N] [--tournament N]")
        folder, opts = Path(args[0]).expanduser(), args[1:]

        def opt(name, cast=int):
            if name in opts and opts.index(name) + 1 < len(opts):
                return cast(opts[opts.index(name) + 1])
            return None

        brief, docs_dir = resolve_inputs(folder, None, None)
        self._build(brief, docs_dir, folder, interactive="--auto" not in opts,
                    max_tokens=opt("--max-tokens"), tournament=opt("--tournament") or 0)

    def _build(self, brief: str, docs_dir: Path, source: Path | None, interactive: bool,
               max_tokens: int | None = None, tournament: int = 0):
        from forge.cli import default_out
        from forge.intake.interviewer import auto_answer
        from forge.llm import BudgetExceeded
        from forge.optimize.loop import Budget
        from forge.pipeline import Incomplete
        from forge.pipeline import build as run_build

        out = default_out(source, docs_dir)
        if (out / "agent.json").exists():
            name = self.read(HTML(f"<b>{out.name}</b> already exists. run name (enter overwrites) › ")).strip()
            out = RUNS / re.sub(r"[^\w.-]+", "-", name) if name else out
        view = BuildView(out.name, interactive, tournament)
        live = Live(view, console=self.console, refresh_per_second=8, transient=True)

        def paused(fn):
            def wrapped(*a):
                live.stop()
                self.console.print(view)
                try:
                    return fn(*a)
                finally:
                    live.start()
            return wrapped

        self.console.print(f"[dim]writing to {_short(out)}. "
                           f"Ctrl+C stops; finished model calls are cached, so a rerun resumes cheaply.[/dim]")
        live.start()
        try:
            res = run_build(brief, docs_dir, out, ask=paused(self._ask_inline) if interactive else auto_answer,
                            approve=paused(self._approve_inline) if interactive else None,
                            budget=Budget(max_tokens=max_tokens), tournament=tournament, emit=view.on_event)
        except Incomplete as e:
            self.build_tokens += view.tokens
            self.run = out
            raise Cancelled(f"stopped before the run finished: {e.reason}. The agent and a partial report are saved: "
                            f"/report shows how far it got, /chat talks to the agent")
        except BudgetExceeded as e:
            self.build_tokens += view.tokens
            raise Cancelled(f"stopped before a report could be written: {e}. Rerun later; finished calls replay from the cache")
        except BaseException:
            self.build_tokens += view.tokens
            raise
        finally:
            live.stop()
        self.console.print(view)
        self.build_tokens += res["llm"].usage.tokens
        self.run = out
        self._scorecard(out)
        self.console.print("[dim]next: /report, /fails, /agent, or /chat to talk to it[/dim]")

    # looking at runs

    def cmd_runs(self, args):
        names = run_names()
        if not names:
            self.console.print("no finished runs yet. Describe an agent to build one.")
            return
        t = Table(box=None, padding=(0, 2), header_style="dim")
        for col in ("run", "agent", "tools", "baseline", "final", "95% CI", "iterations"):
            t.add_column(col)
        for n in names:
            d = RUNS / n
            sc, spec = _read(d / "scorecard.json", {}), _read(d / "agent.json", {})
            f = (sc.get("final") or {}).get("overall")
            label = "regression" if (d / "regression.json").exists() else ""
            t.add_row(f"[bold]{n}[/bold]" + (f" [dim]{label}[/dim]" if label else ""), spec.get("name", ""),
                      ", ".join(spec.get("tools", [])) or "[dim]none[/dim]",
                      _pct((sc.get("baseline") or {}).get("overall")), f"[bold]{_pct(f)}[/bold]",
                      f"{f['ci'][0]:.0%}-{f['ci'][1]:.0%}" if f else "-", str(sc.get("iterations", "-")))
        self.console.print(Padding(t, (1, 0)))

    def cmd_open(self, args):
        if not args:
            raise Cancelled("usage: /open <run>   (tab completes run names)")
        self._run_arg(args)
        self._scorecard(self.run)

    def _scorecard(self, run: Path):
        sc, spec = _read(run / "scorecard.json", {}), _read(run / "agent.json", {})
        if not sc:
            self.console.print(f"[bold]{run.name}[/bold] [dim]has no scorecard (a regression or unfinished run)[/dim]")
            return
        f, b = sc["final"], sc["baseline"]
        g = Table.grid(padding=(0, 3))
        g.add_column(style="dim")
        g.add_column()
        g.add_row("agent", f"[bold]{escape(spec.get('name') or '')}[/bold]")
        g.add_row("", f"[dim]{escape(spec.get('description') or '')}[/dim]")
        g.add_row("tools", ", ".join(spec.get("tools", [])) or "none")
        g.add_row("final", _score(f["overall"]))
        g.add_row("baseline", _score(b["overall"]))
        g.add_row("dev", f"{_score(f['dev'])}   [dim]the critic saw these[/dim]")
        g.add_row("holdout", f"{_score(f['holdout'])}   [dim]never shown to it[/dim]")
        g.add_row("stopped", f"{escape(str(sc.get('stop_reason')))}  [dim]({sc.get('iterations')} iteration(s), {sc.get('minutes')} min)[/dim]")
        self.console.print(Panel(g, title=f"[bold]{run.name}[/bold]", title_align="left", border_style=ACCENT,
                                 padding=(1, 2)))

    def cmd_report(self, args):
        run = self._run_arg(args)
        p = run / "report.md"
        if not p.exists():
            raise Cancelled("this run has no report.md")
        self.console.print(Padding(Markdown(p.read_text(encoding="utf-8")), (1, 2)))

    def cmd_fails(self, args):
        from forge.evals.judge import CaseResult
        from forge.optimize.critic import classify

        run = self._run_arg(args)
        rows = [r for r in final_results(run) if not r.get("passed")]
        if not rows:
            self.console.print("every case passes.")
            return
        diag = {d["case_id"]: d for d in _read(run / "final_diagnoses.json", []) or []}
        t = Table(box=None, padding=(0, 2), header_style="dim", show_lines=False)
        for col, kw in (("case", {}), ("split", {}), ("category", {"style": ACCENT}), ("question", {"ratio": 3}),
                        ("evidence", {"ratio": 3})):
            t.add_column(col, overflow="fold", **kw)
        for r in rows:
            cat, ev = classify(CaseResult.model_validate(r))
            why = diag.get(r["case_id"], {}).get("why", "")
            t.add_row(r["case_id"], r["split"], cat.replace("_", " "), escape(r["question"]),
                      escape(ev) + (f"\n[dim]{escape(why)}[/dim]" if why else ""))
        self.console.print(Padding(t, (1, 0)))

    def cmd_evals(self, args):
        run = self._run_arg(args)
        es = _read(run / "evals.json", {})
        t = Table(box=None, padding=(0, 2), header_style="dim")
        for col, kw in (("id", {}), ("split", {}), ("kind", {}), ("expect", {}), ("question", {"ratio": 4}),
                        ("key facts", {"ratio": 2})):
            t.add_column(col, overflow="fold", **kw)
        for c in es.get("cases", []):
            t.add_row(c["id"], c["split"], c["kind"], c["expect"], escape(c["question"]),
                      escape("; ".join(c.get("key_facts", []))))
        self.console.print(Padding(t, (1, 0)))
        self.console.print(f"[dim]{len(es.get('cases', []))} cases, {len(es.get('rejected', []))} generated cases "
                           f"rejected by validation[/dim]")

    def cmd_agent(self, args):
        from forge.agent.spec import AgentSpec

        run = self._run_arg(args)
        spec = AgentSpec.load(run / "agent.json")
        g = Table.grid(padding=(0, 3))
        g.add_column(style="dim")
        g.add_column()
        g.add_row("name", f"[bold]{spec.name}[/bold] v{spec.version}")
        g.add_row("tools", ", ".join(spec.tools) or "none")
        for t in spec.tool_decisions:
            g.add_row("", f"{'[green]attached[/green]' if t.attached else '[dim]skipped[/dim] '}  {t.name}  [dim]{escape(t.reason)}[/dim]")
        g.add_row("retrieval", ", ".join(f"{k}={v}" for k, v in spec.retrieval.model_dump().items()))
        g.add_row("chunking", ", ".join(f"{k}={v}" for k, v in spec.chunking.model_dump().items()))
        g.add_row("declines", escape(", ".join(spec.refuse_topics)) or "-")
        self.console.print(Panel(g, title="agent definition", title_align="left", border_style=ACCENT, padding=(1, 2)))
        self.console.print(Panel(Text(spec.system_prompt), title="system prompt", title_align="left", border_style="dim",
                                 padding=(1, 2)))

    # chat

    def cmd_chat(self, args):
        from forge.runtime import Agent

        run = self._run_arg(args)
        with self.console.status("loading the agent's documents", spinner="dots"):
            self.agent = Agent.from_file(run / "agent.json", self._llm())
        self.history = []
        spec = self.agent.spec
        self.console.print(Text.assemble(
            ("chatting with ", "dim"), (spec.name, "bold"),
            (f"  ({len(self.agent.docs)} documents · tools: {', '.join(spec.tools) or 'none'})", "dim")))
        self.console.print("[dim]ask anything; /back to leave, /clear to forget the conversation[/dim]")

    def ask_agent(self, q: str):
        with self.console.status("retrieving, reading, answering", spinner="dots"):
            a = self.agent.answer(q, self.history)
        self.history.append((q, a.answer))
        foot = f"{a.confidence} confidence · {a.seconds}s · {len(a.retrieved)} passages"
        self.console.print(Panel(Markdown(a.answer), border_style="yellow" if a.refused else "#a5b4fc",
                                 title="declined" if a.refused else None, title_align="left",
                                 subtitle=f"[dim]{foot}[/dim]", subtitle_align="right", padding=(0, 1)))
        for t in a.tool_calls:
            args = json.dumps(t.args, ensure_ascii=False) if isinstance(t.args, dict) else t.args
            self.console.print(f"  [magenta]tool[/magenta] {t.name}({escape(args)}) [dim]→ {escape(t.result[:110])}[/dim]")
        for c in a.citations:
            mark = "[green]✓ verified[/green]" if c.verified else "[red]✗ not found[/red]" if c.quote else "[dim]no quote[/dim]"
            self.console.print(f"  [dim]source[/dim] {escape(c.doc)} {mark} [dim]{escape(c.quote[:90])}[/dim]")
        for e in a.contract_errors:
            self.console.print(f"  [red]contract[/red] {escape(e)}")

    def cmd_back(self, args):
        if self.agent:
            self.console.print(f"[dim]left the chat with {self.agent.spec.name}[/dim]")
        self.agent, self.history = None, []

    # stretch goals

    def cmd_compare(self, args):
        from forge.compare import compare

        run = self._run_arg([])
        if not args:
            raise Cancelled("usage: /compare <agent.json>  (e.g. baseline/hr_handwritten.json)")

        def show(r):
            self.console.print(f"  {'[green].[/green]' if r.passed else '[red]x[/red]'} [dim]{r.case_id:<7}[/dim] {r.question[:70]}")

        out = compare(run, Path(args[0]).expanduser(), emit=show)
        self.console.print(Padding(Markdown(out.read_text(encoding="utf-8")), (1, 2)))

    def cmd_regress(self, args):
        from forge.regress import run_regression

        run = self._run_arg([])
        if not args:
            raise Cancelled("usage: /regress <changed docs folder>")
        out = run.parent / f"{run.name}-regression"

        def emit(kind, d):
            if kind == "case":
                self.console.print(f"  {'[green].[/green]' if d['passed'] else '[red]x[/red]'} [dim]{d['case_id']:<7}[/dim] {d['question'][:70]}")

        with self.console.status("regenerating the agent from the changed documents", spinner="dots"):
            run_regression(run, Path(args[0]).expanduser(), out, emit=emit)
        self.console.print(Padding(Markdown((out / "regression.md").read_text(encoding="utf-8")), (1, 2)))

    # settings and housekeeping

    def cmd_models(self, args):
        s = self.settings()
        t = Table(box=None, padding=(0, 2), header_style="dim", title=f"provider: {s.provider.name}", title_justify="left")
        t.add_column("role")
        t.add_column("model")
        for r in ROLES:
            t.add_row(r, s.model(r))
        self.console.print(Padding(t, (1, 0)))

    def cmd_provider(self, args):
        if not args or args[0] not in ("groq", "ollama"):
            raise Cancelled("usage: /provider groq|ollama")
        os.environ["FORGE_PROVIDER"] = args[0]
        if self.llm:
            self.build_tokens += self.llm.usage.tokens
        self.llm, self.agent, self.history = None, None, []
        self.cmd_models([])

    def cmd_clear(self, args):
        if self.agent:
            self.history = []
            self.console.print("[dim]conversation forgotten[/dim]")
        else:
            self.console.clear()

    def cmd_help(self, args):
        t = Table(box=None, padding=(0, 2), show_header=False)
        t.add_column(style=f"bold {ACCENT}")
        t.add_column(style="dim")
        seen = set()
        for c in self.commands.values():
            if id(c) in seen or (c.chat_only and not self.agent):
                continue
            seen.add(id(c))
            t.add_row(escape(c.usage), c.help)
        self.console.print(Padding(t, (1, 0, 0, 0)))
        self.console.print("[dim]  anything else you type starts a new agent from that brief (or, in chat, "
                           "goes to the agent). Tab completes commands, run names and paths.[/dim]\n")

    def cmd_quit(self, args):
        return "quit"


def run_shell(console):
    Shell(console).loop()
