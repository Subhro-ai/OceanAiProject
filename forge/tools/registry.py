"""Tools the factory can attach to a generated agent.

Each tool carries two things the selector uses: a hard precondition on the
inputs (no CSV in the folder -> csv_lookup can never be attached) and the
signals in the requirements that justify it. The LLM proposes tools, but a
tool only survives if both checks pass.
"""

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from typing import Callable

import httpx

from forge.docs.loader import Document
from forge.tools.calculator import calculate


@dataclass
class ToolContext:
    docs: list[Document] = field(default_factory=list)

    @property
    def tables(self) -> dict[str, Document]:
        return {d.doc_id: d for d in self.docs if d.table is not None}


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str]
    needed_when: str
    signals: list[str]
    run: Callable[[ToolContext, dict], str]
    precondition: Callable[[ToolContext], str | None] = lambda ctx: None  # returns a reason it can't be used
    # topics this tool answers on its own, without the documents (a forecast, today's date)
    serves: list[str] = field(default_factory=list)

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "params": self.params}


# csv lookup

def _csv_lookup(ctx: ToolContext, args: dict) -> str:
    tables = ctx.tables
    if not tables:
        return "error: no tables loaded"
    name = args.get("file")
    if name and name not in tables:
        name = next((t for t in tables if name.lower() in t.lower()), None)
    targets = [tables[name]] if name else list(tables.values())

    filters = {str(k).lower(): str(v).lower() for k, v in (args.get("filters") or {}).items()}
    words = [w for w in re.findall(r"[\w.\-/]+", str(args.get("query", "")).lower()) if len(w) > 1]
    limit = min(int(args.get("limit", 10)), 25)

    results = []
    for doc in targets:
        cols = {c.lower(): c for c in doc.columns}
        for row in doc.table:
            ok = True
            for k, v in filters.items():
                col = cols.get(k) or next((c for lc, c in cols.items() if k in lc), None)
                if col is None or v not in str(row.get(col, "")).lower():
                    ok = False
                    break
            if ok and words:
                blob = " ".join(str(x) for x in row.values()).lower()
                ok = all(w in blob for w in words)
            if ok:
                results.append({"_file": doc.doc_id, **row})
    if not results:
        cols = {d.doc_id: d.columns for d in targets}
        return f"no rows matched. available columns: {json.dumps(cols)}"
    more = f"\n({len(results) - limit} more rows not shown)" if len(results) > limit else ""
    return json.dumps(results[:limit], ensure_ascii=False) + more


def _needs_table(ctx: ToolContext) -> str | None:
    return None if ctx.tables else "no CSV/tabular file in the document folder"


# weather

def _weather(ctx: ToolContext, args: dict) -> str:
    loc = str(args.get("location", "")).strip()
    if not loc:
        return "error: location is required"
    days = max(1, min(int(args.get("days", 3)), 7))
    with httpx.Client(timeout=15) as c:
        g = c.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": loc, "count": 1}).json()
        if not g.get("results"):
            return f"error: unknown location {loc!r}"
        p = g["results"][0]
        f = c.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": p["latitude"], "longitude": p["longitude"], "forecast_days": days, "timezone": "auto",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
            },
        ).json()
    d = f["daily"]
    rows = [
        f"{d['time'][i]}: {d['temperature_2m_min'][i]}-{d['temperature_2m_max'][i]}C, "
        f"rain {d['precipitation_sum'][i]}mm, wind max {d['wind_speed_10m_max'][i]}km/h"
        for i in range(len(d["time"]))
    ]
    return f"{p['name']}, {p.get('country', '')}:\n" + "\n".join(rows)


def _today(ctx: ToolContext, args: dict) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    return json.dumps({"date": now.date().isoformat(), "weekday": now.strftime("%A"), "utc_time": now.strftime("%H:%M")})


REGISTRY: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            name="csv_lookup",
            description="Look up rows in the tabular data files. Use for exact values such as part numbers, prices, stock or lead times.",
            params={
                "query": "words that must all appear in the row, e.g. a part number or name",
                "filters": "optional object of column -> value (substring match)",
                "file": "optional file name to restrict the search",
            },
            needed_when="the documents include a table/CSV and users will ask for specific values from it",
            signals=["catalog", "catalogue", "price", "stock", "part", "sku", "inventory", "lookup", "table",
                     "spreadsheet", "list of", "lead time", "quantity"],
            run=_csv_lookup,
            precondition=_needs_table,
        ),
        Tool(
            name="calculator",
            description="Evaluate an arithmetic expression, e.g. '3 * 420.5 * 0.9'. Use instead of doing maths in your head.",
            params={"expression": "arithmetic expression; supports + - * / ** % round min max sqrt"},
            needed_when="answers require arithmetic: totals, quotes, pro-rating, percentages, unit conversions",
            signals=["calculate", "total", "cost", "quote", "sum", "percentage", "pro-rata", "prorat", "how much",
                     "budget", "discount", "convert", "multiply", "estimate"],
            run=lambda ctx, a: calculate(str(a.get("expression", ""))),
        ),
        Tool(
            name="weather",
            description="Current weather forecast for a named place (Open-Meteo).",
            params={"location": "city or port name", "days": "1-7, default 3"},
            needed_when="users ask about current/forecast weather or sea/port conditions at a location",
            signals=["weather", "forecast", "wind", "rain", "temperature", "storm", "sea state", "conditions at"],
            run=_weather,
            serves=["weather", "forecast"],
        ),
        Tool(
            name="current_date",
            description="Today's date and weekday (UTC).",
            params={},
            needed_when="answers depend on today's date: deadlines, notice periods counted from today, 'how many days until'",
            signals=["today", "deadline", "due date", "how many days until", "this week", "current date", "expiry",
                     "expire", "notice period", "days left", "overdue"],
            run=_today,
            serves=["today's date", "current date", "what day it is"],
        ),
    ]
}


def run_tool(name: str, ctx: ToolContext, args: dict) -> str:
    tool = REGISTRY.get(name)
    if tool is None:
        return f"error: unknown tool {name!r}"
    try:
        return tool.run(ctx, args or {})
    except Exception as e:
        return f"error: {e}"


def signal_hits(tool: Tool, text: str) -> list[str]:
    # whole words plus a short suffix ("prices", "calculated", "prorata") but not "sum" inside "summary"
    t = text.lower()
    return [s for s in tool.signals if re.search(r"\b" + re.escape(s) + r"\w{0,3}\b", t)]


def serving_tool(text: str) -> str | None:
    """The tool that can answer a topic the documents don't cover, if there is one."""
    t = text.lower()
    for tool in REGISTRY.values():
        if any(re.search(r"\b" + re.escape(s) + r"\w{0,3}\b", t) for s in tool.serves):
            return tool.name
    return None


@dataclass
class ToolDecision:
    name: str
    attached: bool
    reason: str


def gate(proposed: dict[str, str], ctx: ToolContext, requirements_text: str) -> list[ToolDecision]:
    """Final say on tools. `proposed` maps tool name -> the LLM's justification.

    A proposed tool is dropped if its precondition fails or nothing in the
    requirements actually asks for it. A tool whose precondition holds and
    whose signals are strong (2+ hits) is attached even if the LLM forgot it,
    since small models routinely under-select."""
    out = []
    for name, tool in REGISTRY.items():
        blocked = tool.precondition(ctx)
        hits = signal_hits(tool, requirements_text)
        why = proposed.get(name)
        if blocked:
            out.append(ToolDecision(name, False, f"blocked: {blocked}" + (" (was proposed)" if why else "")))
        elif why and hits:
            out.append(ToolDecision(name, True, f"proposed: {why} | requirement signals: {', '.join(hits[:4])}"))
        elif why:
            out.append(ToolDecision(name, False, f"rejected: proposed ('{why}') but no requirement mentions {tool.needed_when}"))
        elif len(hits) >= 2:
            out.append(ToolDecision(name, True, f"added: not proposed, but requirements clearly need it ({', '.join(hits[:4])})"))
        else:
            out.append(ToolDecision(name, False, "not needed"))
    return out
