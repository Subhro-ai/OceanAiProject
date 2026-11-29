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
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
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


def test_token_window_tracks_actual_usage():
    import time
    from forge.llm import _RateLimiter

    lim = _RateLimiter(rpm=0, tpm=1000)
    slot = lim.acquire(800)
    lim.settle(slot, 120)
    t0 = time.monotonic()
    lim.acquire(500)  # would block if the 800 estimate were still counted
    assert time.monotonic() - t0 < 0.5
    assert lim._used(time.monotonic()) == 620


def test_retries_then_raises_the_real_error(tmp_path, monkeypatch):
    import httpx
    import openai
    import pytest

    import forge.llm as llm_mod

    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    llm, _ = make_llm(tmp_path, [])

    calls = {"n": 0}

    def boom(**kw):
        calls["n"] += 1
        raise openai.APIConnectionError(request=httpx.Request("POST", "http://x"))

    llm.client.chat.completions.create = boom
    with pytest.raises(openai.APIConnectionError):
        llm.chat("agent", [{"role": "user", "content": "x"}])
    assert calls["n"] == 8


def _parse_failure(text):
    import httpx
    import openai

    req = httpx.Request("POST", "http://x")
    return openai.BadRequestError(
        "Error code: 400 - Parsing failed. The model generated output that could not be parsed.",
        response=httpx.Response(400, request=req),
        body={"error": {"message": "Parsing failed", "failed_generation": text}},
    )


def test_unparseable_generation_is_retried_then_returned(tmp_path):
    import json

    llm, _ = make_llm(tmp_path, [])
    calls = {"n": 0}

    def flaky(**kw):
        calls["n"] += 1
        raise _parse_failure('{"answer": "42 days"')

    llm.client.chat.completions.create = flaky
    out = llm.chat("agent", [{"role": "user", "content": "x"}])
    assert out == '{"answer": "42 days"' and calls["n"] == 2
    assert json.loads((tmp_path / "trace.jsonl").read_text().splitlines()[-1])["rejected_by_provider"]
    assert not list((tmp_path / "cache").rglob("*.json"))  # never cached


def test_other_bad_requests_still_raise(tmp_path):
    import httpx
    import openai
    import pytest

    llm, _ = make_llm(tmp_path, [])

    def bad(**kw):
        raise openai.BadRequestError("model not found", response=httpx.Response(400, request=httpx.Request("POST", "http://x")),
                                     body={"error": {"message": "model not found"}})

    llm.client.chat.completions.create = bad
    with pytest.raises(openai.BadRequestError):
        llm.chat("agent", [{"role": "user", "content": "x"}])


def test_daily_limit_stops_instead_of_retrying(tmp_path):
    import httpx
    import openai
    import pytest

    from forge.llm import BudgetExceeded

    llm, _ = make_llm(tmp_path, [])
    calls = {"n": 0}

    def tpd(**kw):
        calls["n"] += 1
        raise openai.RateLimitError(
            "Rate limit reached for model on tokens per day (TPD): Limit 200000, Used 199474",
            response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)

    llm.client.chat.completions.create = tpd
    with pytest.raises(BudgetExceeded):
        llm.chat("agent", [{"role": "user", "content": "x"}])
    assert calls["n"] == 1

