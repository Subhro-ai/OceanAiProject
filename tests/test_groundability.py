from forge.intake.groundability import apply_groundability
from forge.textmatch import quote_in
from forge.intake.requirements import Requirements, Topic
from forge.rag.index import Index
from tests.fakes import ScriptedLLM
from tests.test_index import CHUNKS, BagOfWordsEmbedder

PASSAGES = ["Shore staff accrue 24 days of annual leave per year.", "Up to 5 unused days may be carried over."]


def test_quote_exact_and_punctuation():
    assert quote_in("accrue 24 days of annual leave", PASSAGES)
    assert quote_in("Shore staff accrue 24 days, of annual-leave", PASSAGES)


def test_quote_with_ellipsis():
    assert quote_in("accrue 24 days of annual leave ... 5 unused days may be carried", PASSAGES)


def test_invented_quote_rejected():
    assert not quote_in("staff receive 30 days of paid annual leave", PASSAGES)
    assert not quote_in("24 days", PASSAGES)  # too short to prove anything


def req():
    return Requirements(
        agent_name="hr", purpose="p", audience="a", tone="t", answer_style="s",
        must_answer=[
            Topic(name="Annual leave", description="days of annual leave"),
            Topic(name="Salary bands", description="pay grades and promotion"),
            Topic(name="Sick leave", description="sick leave days"),
        ],
        must_refuse=[Topic(name="Legal advice")],
    )


def verdicts(messages):
    text = messages[-1]["content"]
    if "Topic: Annual leave" in text:
        return {"verdict": "supported", "quote": "accrue 24 days of annual leave", "evidence": ["leave.md#0"]}
    if "Topic: Salary bands" in text:
        # confidently wrong: claims support, quote is invented, cites a passage it never saw
        return {"verdict": "supported", "quote": "band C staff earn between 40k and 60k", "evidence": ["pay.pdf#3"]}
    return {"verdict": "supported", "quote": "invented words not in any passage", "evidence": ["leave.md#1"]}


def test_overconfident_verdicts_are_downgraded():
    llm = ScriptedLLM({"ground:": verdicts})
    r = req()
    checks = {c.topic: c for c in apply_groundability(llm, Index(CHUNKS, BagOfWordsEmbedder()), r)}

    assert checks["Annual leave"].final == "supported"
    assert checks["Salary bands"].final == "unsupported"
    assert checks["Sick leave"].final == "partial"  # real evidence id, but its quote didn't check out

    assert [t.name for t in r.must_answer] == ["Annual leave", "Sick leave"]
    assert [t.name for t in r.gaps] == ["Salary bands"]
    assert "Salary bands" in [t.name for t in r.must_refuse]


ROWS = ["part_no: P-1; name: Pump; supplier: Kowa; price: 10\npart_no: P-2; name: Seal; supplier: Nord; price: 99"]


def test_row_quote_with_columns_dropped():
    assert quote_in("part_no: P-1; supplier: Kowa; price: 10", ROWS)
    # fields mixed from two different rows must not verify
    assert not quote_in("part_no: P-1; supplier: Nord; price: 99", ROWS)
