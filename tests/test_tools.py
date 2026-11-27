import json

import pytest

from forge.docs.loader import Document
from forge.tools import ToolContext, gate, run_tool
from forge.tools.calculator import calculate


@pytest.mark.parametrize(
    "expr,expected",
    [
        ("2 + 3 * 4", "14"),
        ("3 * 420.50", "1261.5"),
        ("15% of 200", "30"),
        ("1,200 * 1.1", "1320"),
        ("round(10 / 3, 2)", "3.33"),
        ("2^10", "1024"),
        ("sqrt(16) + abs(-2)", "6"),
    ],
)
def test_calculator(expr, expected):
    assert calculate(expr) == expected


@pytest.mark.parametrize("bad", ["__import__('os')", "open('x')", "a + 1", "9 ** 9999", "1/0", "[1,2]"])
def test_calculator_rejects(bad):
    with pytest.raises(ValueError):
        calculate(bad)


def table_ctx():
    rows = [
        {"part_no": "P-100", "name": "Fuel injector", "price_usd": "420.50", "supplier": "Nordmarine"},
        {"part_no": "P-200", "name": "Impeller", "price_usd": "1310", "supplier": "Kowa"},
        {"part_no": "P-201", "name": "Impeller seal kit", "price_usd": "88", "supplier": "Kowa"},
    ]
    doc = Document("parts.csv", "csv", [(1, "")], table=rows, columns=list(rows[0]))
    return ToolContext(docs=[doc, Document("policy.md", "md", [(1, "text")])])


def test_csv_lookup_query():
    out = json.loads(run_tool("csv_lookup", table_ctx(), {"query": "P-100"}))
    assert len(out) == 1 and out[0]["name"] == "Fuel injector"


def test_csv_lookup_filters_fuzzy_column():
    out = json.loads(run_tool("csv_lookup", table_ctx(), {"filters": {"supplier": "kowa", "name": "impeller"}}))
    assert {r["part_no"] for r in out} == {"P-200", "P-201"}


def test_csv_lookup_no_match_lists_columns():
    out = run_tool("csv_lookup", table_ctx(), {"query": "turbocharger"})
    assert "no rows matched" in out and "price_usd" in out


def test_unknown_tool_and_errors_are_strings():
    assert run_tool("nope", ToolContext(), {}).startswith("error")
    assert run_tool("calculator", ToolContext(), {"expression": "1/0"}).startswith("error")


def test_current_date():
    assert "weekday" in json.loads(run_tool("current_date", ToolContext(), {}))


HR_REQ = "Answer HR policy questions for shore staff about leave, travel claims and code of conduct."
SPARES_REQ = (
    "Help ship engineers find spare parts in the catalogue, check price and lead time from suppliers, "
    "and calculate the total cost of a quote including discount."
)


def attached(decisions):
    return {d.name for d in decisions if d.attached}


def test_hr_agent_gets_no_weather_even_if_proposed():
    ctx = ToolContext(docs=[Document("leave.pdf", "pdf", [(1, "x")])])
    d = gate({"weather": "might be useful", "csv_lookup": "lookups"}, ctx, HR_REQ)
    assert attached(d) == set()
    reasons = {x.name: x.reason for x in d}
    assert reasons["csv_lookup"].startswith("blocked")
    assert reasons["weather"].startswith("rejected")


def test_spares_agent_gets_table_and_calculator():
    d = gate({"csv_lookup": "parts catalogue"}, table_ctx(), SPARES_REQ)
    # calculator added by the gate from strong signals even though the LLM missed it
    assert attached(d) == {"csv_lookup", "calculator"}


def test_signals_match_words_not_substrings():
    from forge.tools.registry import REGISTRY, signal_hits

    calc = REGISTRY["calculator"]
    assert signal_hits(calc, "give a one-sentence summary") == []
    assert "total" in signal_hits(calc, "work out order totals")
    assert "calculate" in signal_hits(calc, "it calculates the price")
