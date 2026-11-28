"""Synthesizes the demo document sets from the specs in demos/<name>/synthesis.json.

    uv run python demos/synthesize.py hr-policy
    uv run python demos/synthesize.py ship-spares --model llama-3.3-70b-versatile

Documents are generated in order, and a spec can list earlier files under
"uses" so later documents stay consistent with them (supplier names in the
supplier PDFs match the catalogue, etc.).
"""

import argparse
import csv
import io
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fpdf import FPDF  # noqa: E402

from forge.llm import LLM  # noqa: E402

HERE = Path(__file__).resolve().parent

SYSTEM = (
    "You write realistic internal company documents for a fictional company. "
    "Be specific: concrete numbers, names, dates, thresholds, exceptions and procedures. "
    "Never mention that the document is fictional or generated. Output only the document."
)

_ASCII = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
    "•": "-", " ": " ", "…": "...", "€": "EUR ", "≤": "<=", "≥": ">=",
    "‐": "-", "‑": "-", " ": " ", "−": "-",
})


_EXTRA = str.maketrans({
    0x2010: "-", 0x2011: "-", 0x2212: "-", 0x2248: "~", 0x2192: "->", 0x2190: "<-", 0x2713: "x",
    0x2002: " ", 0x2003: " ", 0x2009: " ", 0x202F: " ", 0x2502: "|", 0x20B9: "INR ", 0x00D7: "x",
})


def latin1(s: str) -> str:
    s = s.translate(_ASCII).translate(_EXTRA)
    # anything left outside latin-1: try its compatibility decomposition before giving up
    s = "".join(c if ord(c) < 256 else unicodedata.normalize("NFKD", c) for c in s)
    return s.encode("latin-1", "replace").decode("latin-1")


def render_pdf(markdown: str, title: str, out: Path):
    pdf = FPDF()
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_margins(20, 18, 20)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(0, 8, latin1(title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    for line in markdown.splitlines():
        s = line.rstrip()
        if not s.strip():
            pdf.ln(2.5)
            continue
        if s.startswith("# ") and s[2:].strip() == title:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            size = {1: 14, 2: 13, 3: 11.5, 4: 11}[len(m.group(1))]
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", size)
            pdf.multi_cell(0, 6.5, latin1(m.group(2).replace("**", "")), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
            continue
        if re.match(r"^\|?\s*:?-{3,}", s):  # markdown table separator row
            continue
        pdf.set_font("Helvetica", "", 10.5)
        text = latin1(s.replace("**", "").replace("__", ""))
        if s.lstrip().startswith(("- ", "* ")):
            pdf.set_x(26)
            pdf.multi_cell(0, 5.4, "- " + text.lstrip()[2:], new_x="LMARGIN", new_y="NEXT")
        elif s.startswith("|"):
            cells = [c.strip().replace("**", "") for c in s.strip("|").split("|")]
            pdf.multi_cell(0, 5.4, latin1("   |   ".join(cells)), new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.multi_cell(0, 5.4, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(out))


def clean_csv(text: str, min_rows: int) -> str:
    text = re.sub(r"^```\w*\n?|```$", "", text.strip(), flags=re.M).strip()
    rows = list(csv.reader(io.StringIO(text)))
    header = rows[0]
    good = [r for r in rows[1:] if len(r) == len(header)]
    if len(good) < min_rows:
        raise ValueError(f"only {len(good)} well-formed rows, wanted {min_rows}")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(good)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("demo")
    ap.add_argument("--model", help="override the generator model for synthesis")
    ap.add_argument("--only", help="regenerate a single file")
    args = ap.parse_args()

    root = HERE / args.demo
    spec = json.loads((root / "synthesis.json").read_text(encoding="utf-8"))
    out_dir = root / "docs"
    out_dir.mkdir(exist_ok=True)

    llm = LLM()
    if args.model:
        llm.settings.overrides["generator"] = args.model

    made: dict[str, str] = {}
    for doc in spec["documents"]:
        target = out_dir / doc["file"]
        if args.only and doc["file"] != args.only:
            if target.exists() and doc["file"].endswith(".csv"):
                made[doc["file"]] = target.read_text(encoding="utf-8")
            continue

        context = ""
        for dep in doc.get("uses", []):
            if dep in made:
                context += f"\n\nExisting document {dep} (stay consistent with it):\n{made[dep][:6000]}"
        prompt = spec["company"] + "\n\n" + doc["prompt"] + context

        print(f"-> {doc['file']}")
        text = llm.chat("generator", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                        temperature=0.6, max_tokens=6000, tag="synthesis")
        if doc["file"].endswith(".csv"):
            text = clean_csv(text, doc.get("min_rows", 20))
            target.write_text(text, encoding="utf-8")
        else:
            render_pdf(text, doc["title"], target)
        made[doc["file"]] = text
    print(json.dumps(llm.usage.snapshot(), indent=2))


if __name__ == "__main__":
    main()
