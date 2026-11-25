from types import SimpleNamespace

from pydantic import BaseModel

from forge.config import PROVIDERS, Settings
from forge.llm import LLM


class FakeCompletions:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def create(self, **kw):
        self.calls += 1
        text = self.replies.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
        )


def make_llm(tmp_path, replies):
    s = Settings(provider=PROVIDERS["ollama"], cache_dir=tmp_path / "cache")
    llm = LLM(s, trace_path=tmp_path / "trace.jsonl")
    fake = FakeCompletions(replies)
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    return llm, fake


def test_cache_hit_skips_call(tmp_path):
    llm, fake = make_llm(tmp_path, ["hello"])
    msgs = [{"role": "user", "content": "hi"}]
    assert llm.chat("agent", msgs) == "hello"
    assert llm.chat("agent", msgs) == "hello"
    assert fake.calls == 1
    assert llm.usage.by_role["agent"].cached == 1
    assert len((tmp_path / "trace.jsonl").read_text().splitlines()) == 2


def test_sampled_calls_not_cached(tmp_path):
    llm, fake = make_llm(tmp_path, ["a", "b"])
    msgs = [{"role": "user", "content": "hi"}]
    llm.chat("agent", msgs, temperature=0.8)
    llm.chat("agent", msgs, temperature=0.8)
    assert fake.calls == 2


class Out(BaseModel):
    answer: str
    score: int


def test_json_retry_on_schema_error(tmp_path):
    llm, fake = make_llm(tmp_path, ['{"answer": "x"}', '{"answer": "x", "score": 3}'])
    out = llm.json("judge", [{"role": "user", "content": "rate"}], schema=Out)
    assert out.score == 3
    assert fake.calls == 2


def test_usage_counts_tokens(tmp_path):
    llm, _ = make_llm(tmp_path, ["one", "two"])
    llm.chat("agent", [{"role": "user", "content": "1"}])
    llm.chat("judge", [{"role": "user", "content": "2"}])
    assert llm.usage.tokens == 30
    assert llm.usage.snapshot()["calls"] == 2


def test_budget(tmp_path):
    import pytest
    from forge.llm import BudgetExceeded

    llm, _ = make_llm(tmp_path, ["one", "two"])
    llm.budget = 10
    llm.chat("agent", [{"role": "user", "content": "1"}])
    with pytest.raises(BudgetExceeded):
        llm.chat("agent", [{"role": "user", "content": "2"}])
