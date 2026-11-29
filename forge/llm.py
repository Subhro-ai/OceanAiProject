import hashlib
import json
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

import openai
from pydantic import BaseModel, ValidationError

from forge.config import Settings, load_settings
from forge.parsing import extract_json, strip_think

T = TypeVar("T", bound=BaseModel)


class BudgetExceeded(RuntimeError):
    pass


class QuotaExhausted(BudgetExceeded):
    """The provider's daily allowance is used up (Groq free tier: tokens/requests per day). Retrying
    for minutes or hours won't help a run, so it is treated like the run's own token budget."""


class GenerationRejected(RuntimeError):
    """The provider refused to return what the model wrote (Groq: 'Parsing failed', usually a
    gpt-oss reply that looked like a malformed tool call). The raw text is often attached."""

    def __init__(self, text: str):
        super().__init__("provider could not parse the model's output")
        self.text = text


@dataclass
class RoleUsage:
    calls: int = 0
    cached: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0

    @property
    def tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class Usage:
    by_role: dict[str, RoleUsage] = field(default_factory=lambda: defaultdict(RoleUsage))

    @property
    def tokens(self) -> int:
        return sum(r.tokens for r in self.by_role.values())

    @property
    def seconds(self) -> float:
        return sum(r.seconds for r in self.by_role.values())

    @property
    def calls(self) -> int:
        return sum(r.calls for r in self.by_role.values())

    def snapshot(self) -> dict:
        return {
            "calls": self.calls,
            "tokens": self.tokens,
            "seconds": round(self.seconds, 1),
            "by_role": {k: vars(v) for k, v in self.by_role.items()},
        }


class _RateLimiter:
    """Per-model pacing for requests/min and tokens/min.

    Token use isn't known until the response comes back, so each call reserves
    an estimate and settle() swaps it for the real number."""

    def __init__(self, rpm: int, tpm: int):
        self.interval = 60.0 / rpm if rpm else 0.0
        self.tpm = tpm
        self.next_at = 0.0
        self.window: deque[list] = deque()  # [timestamp, tokens]
        self.lock = threading.Lock()

    def _used(self, now: float) -> int:
        while self.window and now - self.window[0][0] > 60:
            self.window.popleft()
        return sum(t for _, t in self.window)

    def acquire(self, est_tokens: int) -> list | None:
        with self.lock:
            if self.interval:
                now = time.monotonic()
                if now < self.next_at:
                    time.sleep(self.next_at - now)
                self.next_at = max(time.monotonic(), self.next_at) + self.interval
            if not self.tpm:
                return None
            est = min(est_tokens, self.tpm)
            while self._used(time.monotonic()) + est > self.tpm and self.window:
                time.sleep(max(0.2, 60 - (time.monotonic() - self.window[0][0]) + 0.1))
            slot = [time.monotonic(), est]
            self.window.append(slot)
            return slot

    def settle(self, slot: list | None, actual: int):
        if slot is not None:
            with self.lock:
                slot[1] = actual


def _estimate_tokens(messages: list[dict], max_tokens: int) -> int:
    chars = sum(len(str(m.get("content", ""))) for m in messages)
    return int(chars / 3.5) + min(max_tokens, 1200)


class LLM:
    def __init__(
        self,
        settings: Settings | None = None,
        trace_path: Path | None = None,
        max_tokens_budget: int | None = None,
        use_cache: bool = True,
    ):
        self.settings = settings or load_settings()
        p = self.settings.provider
        self.client = openai.OpenAI(base_url=p.base_url, api_key=p.api_key, max_retries=0, timeout=p.timeout)
        self._limiters: dict[str, _RateLimiter] = {}
        self.usage = Usage()
        self.trace_path = trace_path
        self.budget = max_tokens_budget
        self.use_cache = use_cache
        self._trace_lock = threading.Lock()

    def _cache_file(self, key: dict) -> Path:
        h = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:32]
        return self.settings.cache_dir / h[:2] / f"{h}.json"

    def _trace(self, rec: dict):
        if not self.trace_path:
            return
        with self._trace_lock:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def chat(
        self,
        role: str,
        messages: list[dict],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        tag: str = "",
    ) -> str:
        model = self.settings.model(role)
        key = {"model": model, "messages": messages, "t": temperature, "max": max_tokens}
        cache_file = self._cache_file(key)
        ru = self.usage.by_role[role]

        # only deterministic calls are cached, otherwise sampling diversity
        # (e.g. tournament candidates) would collapse to one answer
        if self.use_cache and temperature == 0 and cache_file.exists():
            out = json.loads(cache_file.read_text(encoding="utf-8"))["text"]
            ru.cached += 1
            self._trace({"role": role, "model": model, "tag": tag, "cached": True, "messages": messages, "output": out})
            return out

        if self.budget is not None and self.usage.tokens >= self.budget:
            raise BudgetExceeded(f"token budget of {self.budget} used up")

        t0 = time.monotonic()
        try:
            resp = self._call_with_retries(model, messages, temperature, max_tokens)
        except GenerationRejected as e:
            # use what the model wrote; callers already cope with malformed output. Not cached.
            out = strip_think(e.text)
            ru.calls += 1
            self._trace({"role": role, "model": model, "tag": tag, "cached": False, "rejected_by_provider": True,
                         "seconds": round(time.monotonic() - t0, 2), "messages": messages, "output": out})
            return out
        dt = time.monotonic() - t0

        raw = resp.choices[0].message.content or ""
        out = strip_think(raw)
        u = resp.usage
        ru.calls += 1
        ru.seconds += dt
        if u:
            ru.prompt_tokens += u.prompt_tokens or 0
            ru.completion_tokens += u.completion_tokens or 0

        if self.use_cache and temperature == 0:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"text": out}, ensure_ascii=False), encoding="utf-8")

        self._trace({
            "role": role, "model": model, "tag": tag, "cached": False,
            "seconds": round(dt, 2),
            "tokens": [u.prompt_tokens, u.completion_tokens] if u else None,
            "messages": messages, "output": out,
        })
        return out

    def _limiter(self, model: str) -> _RateLimiter:
        if model not in self._limiters:
            p = self.settings.provider
            self._limiters[model] = _RateLimiter(p.rpm, p.tpm)
        return self._limiters[model]

    def _call_with_retries(self, model, messages, temperature, max_tokens, attempts=8):
        delay = 2.0
        limiter = self._limiter(model)
        extra = self.settings.provider.extra_for(model)
        rejected = 0
        for i in range(attempts):
            slot = limiter.acquire(_estimate_tokens(messages, max_tokens))
            try:
                resp = self.client.chat.completions.create(
                    model=model, messages=messages, temperature=temperature, max_tokens=max_tokens,
                    **({"extra_body": extra} if extra else {}),
                )
                limiter.settle(slot, resp.usage.total_tokens if resp.usage else 0)
                return resp
            except openai.RateLimitError as e:
                if _daily_limit(e):
                    limiter.settle(slot, 0)
                    raise QuotaExhausted(f"{model}: provider daily limit reached") from e
                err, wait = e, max(_retry_after(e) or 0, delay)
            except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as e:
                err, wait = e, delay
            except openai.BadRequestError as e:
                text = _failed_generation(e)
                if text is None:
                    raise
                # sampling differs between calls on Groq, so one more try often comes back clean
                limiter.settle(slot, 0)
                rejected += 1
                if rejected >= 2:
                    raise GenerationRejected(text) from e
                continue
            limiter.settle(slot, 0)
            if i == attempts - 1:
                raise err
            time.sleep(wait)
            delay = min(delay * 2, 60)

    def json(
        self,
        role: str,
        messages: list[dict],
        schema: type[T] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1500,
        tag: str = "",
        retries: int = 2,
    ):
        """Ask for JSON, repair what we can, and on failure show the model its own
        error once or twice before giving up."""
        msgs = list(messages)
        for attempt in range(retries + 1):
            text = self.chat(role, msgs, temperature=temperature if attempt == 0 else 0.3,
                             max_tokens=max_tokens, tag=tag)
            try:
                data = extract_json(text)
                return schema.model_validate(data) if schema else data
            except (ValueError, ValidationError) as e:
                if attempt == retries:
                    raise
                err = str(e)[:600]
                msgs = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That was not valid. Error:\n{err}\n\nReply with only the corrected JSON."},
                ]


def _failed_generation(e: openai.BadRequestError) -> str | None:
    """The raw model text Groq attaches to a 'could not be parsed' error, or None for other 400s."""
    body = e.body if isinstance(e.body, dict) else {}
    body = body.get("error", body) if isinstance(body.get("error", body), dict) else body
    if "failed_generation" in body:
        return str(body.get("failed_generation") or "")
    return "" if "parsing failed" in str(e).lower() else None


def _daily_limit(e: openai.RateLimitError) -> bool:
    msg = str(e).lower()
    return "per day" in msg or "(tpd)" in msg or "(rpd)" in msg


def _retry_after(e: openai.RateLimitError) -> float | None:
    try:
        v = e.response.headers.get("retry-after")
        return float(v) + 0.5 if v else None
    except Exception:
        return None
