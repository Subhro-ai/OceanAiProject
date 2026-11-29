import pytest
import typer
from typer.testing import CliRunner

from forge.cli import app, resolve_inputs


def test_cli_loads_and_lists_commands():
    out = CliRunner().invoke(app, ["--help"])
    assert out.exit_code == 0
    for cmd in ("build", "chat", "regress", "compare"):
        assert cmd in out.output


def test_brief_given_as_text_is_left_as_typed(tmp_path):
    text = "Answer questions about leave and/or travel for shore staff. " * 8
    assert resolve_inputs(None, text, tmp_path) == (text, tmp_path)

    (tmp_path / "ask.md").write_text("Answer leave questions.", encoding="utf-8-sig")
    assert resolve_inputs(None, str(tmp_path / "ask.md"), tmp_path)[0] == "Answer leave questions."

    with pytest.raises(typer.BadParameter, match="not found"):
        resolve_inputs(None, "briefs/missing.md", tmp_path)
