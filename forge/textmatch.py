"""Deterministic text checks shared by the groundability guard, the runtime and the judge."""

import re


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _fragment_in(words: list[str], blob: str) -> bool:
    # tolerate small edits (models drop a word or fix punctuation): 85% of the words, contiguous
    for size in range(len(words), max(2, int(len(words) * 0.85)) - 1, -1):
        for i in range(0, len(words) - size + 1):
            if " ".join(words[i : i + size]) in blob:
                return True
    return False


def _row_quote_in(quote: str, passages: list[str]) -> bool:
    """A quoted table row ("part_no: X; price: Y") with some columns left out.
    Every field must appear, and all of them in the same row."""
    fields = [norm(f) for f in quote.split(";") if norm(f)]
    for p in passages:
        for line in p.splitlines():
            ln = norm(line)
            if all(f in ln for f in fields):
                return True
    return False


def quote_in(quote: str, passages: list[str]) -> bool:
    if ";" in quote and quote.count(":") >= 2 and _row_quote_in(quote, passages):
        return True
    blob = " ".join(norm(p) for p in passages)
    # models stitch quotes together with ellipses; check each piece on its own
    frags = [norm(f).split() for f in re.split(r"\.\.\.|…", quote)]
    frags = [f for f in frags if len(f) >= 3]
    if not frags:
        return False
    found = [f for f in frags if _fragment_in(f, blob)]
    return bool(found) and max(len(f) for f in found) >= 4 and len(found) >= 0.7 * len(frags)
