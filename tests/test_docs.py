from datetime import datetime

import openpyxl

from forge.docs import load_folder, separate_brief
from forge.docs.loader import Document
from forge.rag.chunker import ChunkingConfig, chunk_document

POLICY = """# Leave Policy

1. Annual Leave

Shore staff accrue 24 days of annual leave per calendar year. Leave must be requested at least two weeks in advance through the HR portal.

Unused leave of up to 5 days may be carried into the next year. Anything above that lapses on 31 March.

2. Sick Leave

Employees get 12 days of paid sick leave. A medical certificate is required for absences longer than two consecutive days.
"""


def make_folder(tmp_path):
    (tmp_path / "leave.md").write_text(POLICY, encoding="utf-8")
    (tmp_path / "parts.csv").write_text(
        "part_no,name,price_usd,lead_days\nP-100,Fuel injector,420.50,14\nP-200,Impeller,1310,30\n", encoding="utf-8"
    )
    (tmp_path / "logo.png").write_bytes(b"\x89PNG")
    return tmp_path


def test_load_folder_reports_skipped(tmp_path):
    docs, skipped = load_folder(make_folder(tmp_path))
    assert {d.doc_id for d in docs} == {"leave.md", "parts.csv"}
    assert any("logo.png" in s for s in skipped)


def test_csv_kept_as_table(tmp_path):
    docs, _ = load_folder(make_folder(tmp_path))
    csv_doc = next(d for d in docs if d.kind == "csv")
    assert csv_doc.columns == ["part_no", "name", "price_usd", "lead_days"]
    assert csv_doc.table[1]["name"] == "Impeller"


def test_sections_tracked(tmp_path):
    docs, _ = load_folder(make_folder(tmp_path))
    md = next(d for d in docs if d.kind == "md")
    chunks = chunk_document(md, ChunkingConfig(size=60, overlap=0))
    sections = [c.section for c in chunks]
    assert "1. Annual Leave" in sections
    assert "2. Sick Leave" in sections
    sick = next(c for c in chunks if c.section == "2. Sick Leave")
    assert "medical certificate" in sick.text
    assert "24 days" not in sick.text


def test_chunk_size_respected():
    body = " ".join(f"Sentence number {i} is here." for i in range(200))
    doc = Document("long.txt", "txt", [(1, body)])
    chunks = chunk_document(doc, ChunkingConfig(size=100, overlap=20))
    assert len(chunks) > 5
    assert all(len(c.text.split()) <= 125 for c in chunks)


def test_overlap_carries_text():
    body = " ".join(f"Fact {i} holds." for i in range(60))
    doc = Document("o.txt", "txt", [(1, body)])
    chunks = chunk_document(doc, ChunkingConfig(size=50, overlap=12))
    first_tail = chunks[0].text.split()[-3:]
    assert " ".join(first_tail) in chunks[1].text


def test_page_numbers():
    p1 = " ".join(f"Intro line {i}." for i in range(15))
    p2 = " ".join(f"Second page line {i}." for i in range(15))
    doc = Document("p.pdf", "pdf", [(1, p1), (2, p2)])
    chunks = chunk_document(doc, ChunkingConfig(size=45, overlap=0))
    assert chunks[0].page == 1
    assert chunks[-1].page == 2
    assert "Second page" in chunks[-1].text


def test_table_chunks_have_header(tmp_path):
    docs, _ = load_folder(make_folder(tmp_path))
    csv_doc = next(d for d in docs if d.kind == "csv")
    chunks = chunk_document(csv_doc, ChunkingConfig(size=40, overlap=0))
    assert "part_no" in chunks[0].section
    assert "Fuel injector" in chunks[0].text


PDF_LIKE = """Shore Staff Leave Policy (HR-POL-004, rev. 3)
1. Scope & Applicability
1.1 This policy applies to all shore-based employees of Halcyon Maritime Services Pvt.
Ltd. employed at the Mumbai head-office, Singapore office, or Rotterdam office.
1.2 The policy is reviewed annually on 30 June.
2. Eligibility & Probationary Restrictions
2.1 Probation Period - All newly hired shore staff serve a 3-month probation.
4.1 Standard Ports (no extra fee)
Region | Ports
Europe | Rotterdam (NL), Hamburg (DE)"""


def test_pdf_text_without_blank_lines():
    doc = Document("leave.pdf", "pdf", [(1, PDF_LIKE)])
    chunks = chunk_document(doc, ChunkingConfig(size=60, overlap=0))
    sections = [c.section for c in chunks]
    assert "1. Scope & Applicability" in sections
    assert "2. Eligibility & Probationary Restrictions" in sections
    # numbered clause with body text is not a heading, a short numbered title is
    assert not any(s.endswith("Probation Period - All newly hired shore staff serve a 3-month probation.") for s in sections)
    assert "2. Eligibility & Probationary Restrictions > 4.1 Standard Ports (no extra fee)" in sections
    scope = next(c for c in chunks if c.section == "1. Scope & Applicability")
    assert "Pvt. Ltd. employed" in scope.text  # wrapped line re-joined


def test_short_document_not_dropped():
    doc = Document("tiny.md", "md", [(1, "1. Annual Leave\n\nStaff accrue 24 days of annual leave per year.")])
    chunks = chunk_document(doc, ChunkingConfig(size=180, overlap=30))
    assert len(chunks) == 1 and "24 days" in chunks[0].text


def test_no_overlap_only_chunks():
    body = "\n\n".join(f"Paragraph {i} has a few words in it." for i in range(30))
    doc = Document("o.md", "md", [(1, body + "\n\n2. Next Section\n\nShort tail.")])
    chunks = chunk_document(doc, ChunkingConfig(size=60, overlap=20))
    texts = [c.text for c in chunks]
    assert len(texts) == len(set(texts))
    assert chunks[-1].text == "Short tail."


def test_brief_beside_the_documents_is_not_a_source(tmp_path):
    brief = "# Brief\n\nAnswer questions about port fees and berth booking.\n"
    (tmp_path / "brief.md").write_text(brief, encoding="utf-8")
    (tmp_path / "request.txt").write_text(brief, encoding="utf-8-sig")  # same brief under another name
    (tmp_path / "gate.md").write_text("Gate passes are issued from 0800 to 1700.", encoding="utf-8")

    docs, skipped = load_folder(tmp_path)
    assert [d.doc_id for d in docs] == ["gate.md", "request.txt"]
    assert skipped == ["brief.md: taken to be the brief, not a source (rename it if it is a document)"]

    docs, copies = separate_brief(docs, brief)
    assert [d.doc_id for d in docs] == ["gate.md"] and copies == ["request.txt"]
    # the chat runner reloads the folder later and has to leave the same files out
    assert [d.doc_id for d in load_folder(tmp_path, ignore=copies)[0]] == ["gate.md"]


def test_excel_and_tsv_load_as_tables(tmp_path):
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "Prices"
    ws.append(["Spares price list 2026"])
    ws.append(["All prices in USD"])
    ws.append([])
    ws.append(["part_no", "price", "discount", "valid_to"])
    ws.append(["P-100", 420.5, 0.05, datetime(2026, 12, 31)])
    ws.append(["P-200", 1310.0, 0.1, None])
    ws["C5"].number_format = ws["C6"].number_format = "0%"
    book.create_sheet("Terms").append(["Orders ship within 14 days."])
    book.create_sheet("Old").append(["part_no", "price"])
    book["Old"].sheet_state = "hidden"
    book.save(tmp_path / "catalogue.xlsx")
    (tmp_path / "stock.tsv").write_text("part_no\tqty\nP-100\t7\n", encoding="utf-8")

    docs, skipped = load_folder(tmp_path)
    by_id = {d.doc_id: d for d in docs}
    assert not skipped
    assert set(by_id) == {"catalogue (Prices).xlsx", "catalogue (Terms).xlsx", "stock.tsv"}
    prices = by_id["catalogue (Prices).xlsx"]
    assert prices.columns == ["part_no", "price", "discount", "valid_to"]
    assert prices.table == [
        {"part_no": "P-100", "price": "420.5", "discount": "5%", "valid_to": "2026-12-31"},
        {"part_no": "P-200", "price": "1310", "discount": "10%", "valid_to": ""},
    ]
    chunks = chunk_document(prices, ChunkingConfig())
    assert chunks[0].section == "notes" and "All prices in USD" in chunks[0].text
    assert "part_no: P-200; price: 1310" in chunks[1].text
    assert by_id["catalogue (Terms).xlsx"].table is None
    assert by_id["stock.tsv"].table == [{"part_no": "P-100", "qty": "7"}]
