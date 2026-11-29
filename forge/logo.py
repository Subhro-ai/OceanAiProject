"""The startup wordmark: block letters forged left to right by a white-hot band that cools to an
ember-to-gold gradient. Animated only on a real terminal; anywhere else it prints the final frame."""

import os
import time

from rich.color import Color
from rich.live import Live
from rich.style import Style
from rich.text import Text

LETTERS = {
    "F": ["█████", "█    ", "████ ", "█    ", "█    "],
    "O": [" ███ ", "█   █", "█   █", "█   █", " ███ "],
    "R": ["████ ", "█   █", "████ ", "█  █ ", "█   █"],
    "G": [" ████", "█    ", "█  ██", "█   █", " ████"],
    "E": ["█████", "█    ", "████ ", "█    ", "█████"],
    "A": [" ███ ", "█   █", "█████", "█   █", "█   █"],
    "I": ["███", " █ ", " █ ", " █ ", "███"],
}


def _word(word: str, r: int) -> str:
    return "  ".join(LETTERS[c][r] for c in word)


# 'AI' sits a little apart from 'FORGE'
ROWS = [_word("FORGE", r) + "    " + _word("AI", r) for r in range(5)]
WIDTH = len(ROWS[0])

EMBER = (122, 46, 14)
ORANGE = (232, 163, 61)
GOLD = (246, 213, 142)
WHITE_HOT = (255, 246, 222)


def _mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _settled(x: int, y: int):
    """Final colour: ember at the bottom-left, gold at the top-right."""
    t = 0.75 * x / WIDTH + 0.25 * (4 - y) / 4
    return _mix(EMBER, ORANGE, t * 2) if t < 0.5 else _mix(ORANGE, GOLD, (t - 0.5) * 2)


def frame(head: float | None = None, scale: int = 2) -> Text:
    """One frame. `head` is the column of the hot band; None = fully cooled. `scale` = characters per
    pixel across: terminal cells are about twice as tall as wide, so 2 gives square pixels."""
    out = Text(no_wrap=True, overflow="crop")
    for y, row in enumerate(ROWS):
        out.append("  ")
        for x, ch in enumerate(row):
            if ch == " ":
                out.append(" " * scale)
                continue
            if head is None:
                rgb = _settled(x, y)
            else:
                d = head - x - (4 - y) * 0.6  # the band leans, so the strike looks hammered, not wiped
                if d < 0:
                    out.append(" " * scale)
                    continue
                rgb = WHITE_HOT if d < 2 else _mix(WHITE_HOT, _settled(x, y), (d - 2) / 9)
            out.append(ch * scale, style=Style(color=Color.from_rgb(*rgb), bold=True))
        out.append("\n")
    out.rstrip()
    return out


def _scale(console) -> int:
    """2 when the wide letters fit, 1 for a narrower window, 0 when even those don't."""
    return next((s for s in (2, 1) if console.width >= WIDTH * s + 4), 0)


def animated(console) -> bool:
    return (console.is_terminal and console.color_system is not None and _scale(console) > 0
            and not os.environ.get("FORGE_NO_ANIMATION"))


def show(console, seconds: float = 1.1):
    """Print the wordmark, forging it first when the terminal can show that."""
    scale = _scale(console)
    if not scale:
        console.print(Text("  FORGE AI", style="bold #e8a33d"))
        return
    if not animated(console):
        console.print(frame(scale=scale))
        return
    steps = 34
    span = WIDTH + 14
    with Live(frame(-99, scale), console=console, auto_refresh=False, transient=False) as live:
        for i in range(steps + 1):
            live.update(frame(-3 + span * i / steps, scale), refresh=True)
            time.sleep(seconds / steps)
        live.update(frame(scale=scale), refresh=True)
