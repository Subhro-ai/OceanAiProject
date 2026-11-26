from functools import cache
from pathlib import Path
from string import Template

DIR = Path(__file__).parent


@cache
def _load(name: str) -> Template:
    return Template((DIR / f"{name}.md").read_text(encoding="utf-8"))


def render(name: str, **kw) -> str:
    # $placeholders rather than {braces}, so JSON examples in prompts don't need escaping
    return _load(name).substitute(**{k: str(v) for k, v in kw.items()})
