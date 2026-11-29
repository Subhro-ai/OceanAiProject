"""Deterministic text checks shared by the groundability guard, the runtime and the judge."""

import re


_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
# "25 000", "74 999": a space (or the narrow / no-break spaces PDFs use) as the thousands separator
_SPACED = re.compile(r"(?<![\d.,])(\d{1,3})((?:[ \u00a0\u202f\u2009]\d{3})+)(?!\d)")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_STOP = set("the a an of to in on for and or is are per with by at from be as any all its it this that".split())


def _join_thousands(s: str) -> str:
    s = _SPACED.sub(lambda m: m.group(1) + re.sub(r"\D", "", m.group(2)), s)
    return _THOUSANDS.sub("", s)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _join_thousands(s.lower())).strip()


def numbers(s: str) -> list[float]:
    return [float(x) for x in _NUM.findall(_join_thousands(s))]


def fact_in(fact: str, text: str) -> bool:
    """Does `text` state `fact`? Numbers must match exactly (1,245.60 == 1245.6);
    words only need to mostly be there, since answers rephrase."""
    f, t = norm(fact), norm(text)
    if not f:
        return False
    if f in t:
        return True
    fn, tn = numbers(fact), numbers(text)
    if fn and not all(any(abs(a - b) < 1e-6 for b in tn) for a in fn):
        return False
    words = [w for w in f.split() if not w.isdigit() and len(w) > 2 and w not in _STOP]
    if not words:
        return bool(fn)
    if fn:
        # the fact's words must sit next to its number: "24 weeks ... 5 days" doesn't state "24 days"
        toks = re.findall(r"\d+(?:\.\d+)?|[a-z]+", _THOUSANDS.sub("", text.lower()))
        near: list[str] = []
        for i, tok in enumerate(toks):
            if tok[0].isdigit() and any(abs(float(tok) - a) < 1e-6 for a in fn):
                near += toks[max(0, i - 2): i + 4]
        t = " ".join(near)
    tw = set(t.split())
    hit = sum(w in tw or w.rstrip("s") in tw or w + "s" in tw for w in words)
    return hit / len(words) >= 0.6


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
