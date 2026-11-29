from pathlib import Path

from forge.docs.loader import Document
from forge.regress import CaseDelta, Regression, compare_docs, render


def test_compare_docs():
    old = [Document("a.pdf", "pdf", [(1, "Staff get 24 days of leave.")]), Document("b.pdf", "pdf", [(1, "same")])]
    new = [Document("a.pdf", "pdf", [(1, "Staff get 26 days of leave.")]), Document("b.pdf", "pdf", [(1, "same")]),
           Document("c.pdf", "pdf", [(1, "new")])]
    ch = {d.doc_id: d for d in compare_docs(old, new)}
    assert ch["a.pdf"].status == "changed" and 0.8 < ch["a.pdf"].similarity < 1
    assert ch["b.pdf"].status == "unchanged"
    assert ch["c.pdf"].status == "added"


def test_render_orders_broken_first():
    reg = Regression(docs=[], counts={"broke": 1, "still passes": 1}, cases=[
        CaseDelta(case_id="a", question="q", before=True, after=True, status="still passes"),
        CaseDelta(case_id="b", question="q", before=True, after=False, status="broke", reasons=["missing key facts"]),
    ])
    md = render(reg, Path("runs/x"), Path("docs2"))
    assert md.index("| b |") < md.index("| a |")
