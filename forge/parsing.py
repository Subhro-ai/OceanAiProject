"""Getting JSON out of small models.

3B-8B models wrap JSON in prose, use fences, leave trailing commas, emit
Python literals, or run out of tokens halfway through an object. These
helpers recover what's recoverable; anything else raises and the caller
retries with the error message.
"""

import json
import re

_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)
_THINK = re.compile(r"<think>.*?</think>", re.S)


def strip_think(text: str) -> str:
    # reasoning models (qwen3, deepseek-r1) prefix their answer with <think> blocks
    text = _THINK.sub("", text)
    if "<think>" in text:  # unterminated block, model ran out of tokens while thinking
        text = text.split("<think>")[0]
    return text.strip()


def _first_balanced(text: str) -> str | None:
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        return None
    start = min(starts)
    stack, in_str, esc = [], False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c in "{[":
            stack.append("}" if c == "{" else "]")
        elif c in "}]":
            if not stack:
                break
            stack.pop()
            if not stack:
                return text[start : i + 1]
    # never closed: hand back the tail so close_truncated() can try
    return text[start:]


def close_truncated(s: str) -> str:
    stack, in_str, esc = [], False, False
    for c in s:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c in "{[":
            stack.append("}" if c == "{" else "]")
        elif c in "}]" and stack:
            stack.pop()
    if in_str:
        s += '"'
    s = re.sub(r"[,:]\s*$", "", s.rstrip())
    # a dangling key like {"a": 1, "b"  -> drop it
    s = re.sub(r',\s*"[^"]*"\s*$', "", s)
    return s + "".join(reversed(stack))


def _cleanup(s: str) -> str:
    s = re.sub(r",\s*([}\]])", r"\1", s)
    s = re.sub(r"\bTrue\b", "true", s)
    s = re.sub(r"\bFalse\b", "false", s)
    s = re.sub(r"\bNone\b", "null", s)
    # smart quotes show up when models copy from PDFs
    s = s.replace("“", '"').replace("”", '"')
    return s


def extract_json(text: str):
    text = strip_think(text)
    candidates = [m.group(1) for m in _FENCE.finditer(text)]
    candidates.append(text)

    last_err = None
    for cand in candidates:
        blob = _first_balanced(cand)
        if blob is None:
            continue
        for attempt in (blob, _cleanup(blob), close_truncated(_cleanup(blob))):
            try:
                return json.loads(attempt)
            except json.JSONDecodeError as e:
                last_err = e
    raise ValueError(f"no parseable JSON in model output ({last_err}): {text[:200]!r}")
