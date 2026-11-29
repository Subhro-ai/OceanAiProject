"""The interactive session, driven through a pipe like a person typing at the prompt."""

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

import forge.pipeline
from forge import shell as shell_mod
from forge.llm import BudgetExceeded
from forge.shell import BuildView, Shell


def drive(keys: str) -> str:
    con = Console(width=120, force_terminal=False, color_system=None, record=True)
    with create_pipe_input() as inp:
        inp.send_text(keys)
        with create_app_session(input=inp, output=DummyOutput()):
            Shell(con).loop()
    return con.export_text()


def test_unknown_command_and_short_text_do_not_end_the_session():
    out = drive("/bogus\nhello\n/quit\n")
    assert "unknown command /bogus" in out
    assert "describe it in a sentence or more" in out
    assert out.rstrip().endswith("bye")


def test_help_keeps_bracketed_usage():
    out = drive("/help\n/quit\n")
    assert "/report [run]" in out and "/build <folder> [--auto]" in out


def test_build_view_tracks_stages_cases_and_iterations():
    v = BuildView("demo", interactive=False, tournament=0)
    assert [k for k, _ in v.stages] == ["intake", "groundability", "generate", "evals", "baseline", "holdout", "audit", "done"]
    v.on_event("stage", {"name": "intake", "status": "start", "tokens": 10})
    v.on_event("stage", {"name": "intake", "status": "done", "questions": 3, "tokens": 900})
    v.on_event("stage", {"name": "evals", "status": "done", "total": 24, "by_kind": {"answerable": 14}})
    v.on_event("stage", {"name": "baseline", "status": "start"})
    v.on_event("case", {"label": "iter0", "case_id": "ans-01", "passed": True, "question": "a [bracketed] question", "reasons": []})
    v.on_event("case", {"label": "iter0", "case_id": "ans-02", "passed": False, "question": "q2", "reasons": ["missing key facts"]})
    v.on_event("iteration", {"n": 0, "dev": {"passed": 1, "n": 2}, "note": "baseline"})
    v.on_event("stage", {"name": "holdout", "status": "start"})
    assert v.status["intake"] == "done" and v.status["baseline"] == "done" and v.status["holdout"] == "running"
    assert v.detail["intake"] == "3 question(s)" and v.detail["evals"].startswith("24 cases")
    assert v.detail["baseline"] == "iter0: 1/2 passing so far"
    con = Console(width=120, record=True, color_system=None)
    con.print(v)
    text = con.export_text()
    assert "a [bracketed] question" in text and "iteration 0" in text and "900 tokens" in text


def test_build_answers_the_interview_inline(monkeypatch, tmp_path):
    asked = []

    def fake_build(brief, docs_dir, out, ask, approve, budget, tournament, emit, **kw):
        emit("stage", {"name": "intake", "status": "start", "tokens": 0})
        asked.append(ask("Who will use it?", "shore staff"))
        asked.append(ask("Anything it must refuse?", "legal advice"))
        emit("stage", {"name": "intake", "status": "done", "questions": 2, "tokens": 50})
        raise BudgetExceeded("out of tokens")

    monkeypatch.setattr(forge.pipeline, "build", fake_build)
    monkeypatch.setattr(shell_mod, "RUNS", tmp_path)
    monkeypatch.setattr("forge.cli.default_out", lambda source, docs: tmp_path / "x")
    docs = tmp_path / "docs"
    docs.mkdir()
    brief = "An assistant that answers leave policy questions for shore staff in three offices"
    out = drive(f"{brief}\n{docs}\nn\n/quit\n")
    # unattended ('n' to the interview): nothing is asked, every answer is left to the recorded default
    assert asked == [None, None]
    assert "stopped before a report could be written" in out

    asked.clear()
    out = drive(f"{brief}\n{docs}\ny\nmaritime crew\n\n/quit\n")
    assert asked == ["maritime crew", ""]  # enter skips; the interviewer records the default as assumed
    assert "Who will use it?" in out


def test_logo_static_off_terminal_and_fits_its_width():
    from forge import logo

    con = Console(width=120, force_terminal=False, color_system=None, record=True)
    assert not logo.animated(con)
    logo.show(con)
    lines = [ln for ln in con.export_text().splitlines() if ln.strip()]
    assert len(lines) == 5 and max(len(ln) for ln in lines) <= 120
    assert logo.frame(-99).plain.strip() == ""  # before the hot band arrives nothing is drawn
    narrow = Console(width=40, force_terminal=False, color_system=None, record=True)
    logo.show(narrow)
    assert "FORGE AI" in narrow.export_text()


def test_a_run_cut_short_still_leaves_an_agent_and_a_report(monkeypatch, tmp_path):
    from forge.agent.spec import AgentSpec
    from forge.llm import QuotaExhausted
    from forge.pipeline import Incomplete

    def stops_while_grading(brief, docs_dir, out, ask, approve, budget, seed, tournament, emit, progress):
        out.mkdir(parents=True, exist_ok=True)
        (out / "requirements.json").write_text('{"brief": "answer leave questions", "gaps": [{"topic": "payroll"}]}')
        (out / "scorecard.json").write_text("{}")  # left by an earlier run in the same folder
        progress["spec"] = AgentSpec(name="Leave helper", description="d", prompt_sections={}, docs_dir=".")
        emit("stage", {"name": "baseline", "status": "start"})
        emit("case", {"label": "iter0", "passed": False, "question": "How long is leave?", "reasons": ["missing facts"]})
        raise QuotaExhausted("some-model: provider daily limit reached")

    monkeypatch.setattr(forge.pipeline, "_run", stops_while_grading)
    with pytest.raises(Incomplete) as stopped:
        forge.pipeline.build("answer leave questions", tmp_path, tmp_path / "run")

    assert stopped.value.reason == "some-model: provider daily limit reached"
    run = tmp_path / "run"
    assert AgentSpec.load(run / "agent.json").name == "Leave helper"
    assert not (run / "scorecard.json").exists()
    report = (run / "report.md").read_text(encoding="utf-8")
    assert "stopped during the **baseline** stage" in report and "- payroll" in report
    assert "0 of 1 graded cases passed" in report and "failed: How long is leave? (missing facts)" in report


def test_a_failure_before_any_agent_exists_is_raised_as_is(monkeypatch, tmp_path):
    def stops_at_once(*args):
        raise BudgetExceeded("out of tokens")

    monkeypatch.setattr(forge.pipeline, "_run", stops_at_once)
    with pytest.raises(BudgetExceeded):
        forge.pipeline.build("brief", tmp_path, tmp_path / "run")
    assert not (tmp_path / "run").exists()
