import typer
from rich.console import Console
from rich.table import Table

from forge.config import ROLES, load_settings

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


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


@app.callback()
def main():
    pass


if __name__ == "__main__":
    app()
