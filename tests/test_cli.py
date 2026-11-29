from typer.testing import CliRunner

from forge.cli import app


def test_cli_loads_and_lists_commands():
    out = CliRunner().invoke(app, ["--help"])
    assert out.exit_code == 0
    for cmd in ("build", "chat", "regress", "compare"):
        assert cmd in out.output
