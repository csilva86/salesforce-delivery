"""Read a requirements document into segments: text plus where it came from.

Formats in M1: docx, pdf with a text layer, xlsx and md. A scanned pdf (no
text layer) is refused with a clear message; OCR arrives in M1.1.

A segment is one paragraph, one table row or one spreadsheet row, with its
section (the last heading seen), page or sheet and row. Segments are later
grouped into chunks (`to_chunks`) after anonymisation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SUPPORTED = {".docx": "docx", ".pdf": "pdf", ".xlsx": "xlsx", ".md": "md"}
MAX_CHUNK_CHARS = 1200
MIN_PDF_CHARS_PER_PAGE = 20  # below this on every page, the pdf is treated as scanned


class ReadError(Exception):
    """The document cannot be read (format, scanned pdf, empty)."""


@dataclass
class Segment:
    text: str
    section: str
    page: int | None = None
    sheet: str | None = None
    row: int | None = None


def clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u00ad", "")
    return re.sub(r"[ \t]+", " ", text).strip()


# --- formats ------------------------------------------------------------------------


def read_md(path: Path) -> list[Segment]:
    section, out, buf = "Documento", [], []

    def flush():
        if buf:
            out.append(Segment(clean(" ".join(buf)), section))
            buf.clear()

    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            flush()
            section = clean(m.group(1)) or section
        elif not line.strip():
            flush()
        else:
            buf.append(line.strip())
    flush()
    return [s for s in out if s.text]


def read_docx(path: Path) -> list[Segment]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    section, out = "Documento", []
    body = doc.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            text = clean(p.text)
            if not text:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            if re.match(r"^(heading|título|titulo|title)\b", style, re.I):
                section = text
            else:
                out.append(Segment(text, section))
        elif tag == "tbl":
            table = Table(child, doc)
            rows = [[clean(c.text) for c in r.cells] for r in table.rows]
            if not rows:
                continue
            header = rows[0]
            for n, cells in enumerate(rows[1:], start=2):
                pairs = [f"{h}: {v}" if h else v for h, v in zip(header, cells) if v]
                if pairs:
                    out.append(Segment("; ".join(pairs), section, row=n))
    return out


def read_pdf(path: Path) -> list[Segment]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [(i, page.extract_text() or "") for i, page in enumerate(reader.pages, start=1)]
    if not pages or all(len(clean(t)) < MIN_PDF_CHARS_PER_PAGE for _, t in pages):
        raise ReadError("This pdf has no text layer (scanned). OCR arrives in M1.1; until then, "
                        "ask the client for the docx or a pdf exported from the editor.")
    out, section = [], "Documento"
    for number, text in pages:
        para: list[str] = []

        def flush():
            if para:
                out.append(Segment(clean(" ".join(para)), section, page=number))
                para.clear()

        for line in text.splitlines():
            line = clean(line)
            if not line:
                flush()
                continue
            # A short numbered line ("2. Empréstimos", "3.1 Acesso") starts a new section.
            if re.match(r"^\d+(\.\d+)*\.?\s+\S", line) and len(line) <= 80 and not line.endswith("."):
                flush()
                section = line
                continue
            para.append(line)
            if line.endswith((".", ":", ";")) and len(" ".join(para)) > 200:
                flush()
        flush()
    return [s for s in out if s.text]


def read_xlsx(path: Path) -> list[Segment]:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        header: list[str] | None = None
        for n, row in enumerate(ws.iter_rows(values_only=True), start=1):
            values = [clean(str(v)) if v is not None else "" for v in row]
            if not any(values):
                continue
            if header is None:
                header = values
                continue
            pairs = [f"{h}: {v}" if h else v for h, v in zip(header + [""] * len(values), values) if v]
            out.append(Segment("; ".join(pairs), ws.title, sheet=ws.title, row=n))
    wb.close()
    return out


def read(path: Path) -> tuple[str, list[Segment]]:
    path = Path(path)
    fmt = SUPPORTED.get(path.suffix.lower())
    if fmt is None:
        raise ReadError(f"{path.suffix or 'no extension'}: supported formats are {', '.join(SUPPORTED)}.")
    try:
        segments = {"docx": read_docx, "pdf": read_pdf, "xlsx": read_xlsx, "md": read_md}[fmt](path)
    except ReadError:
        raise
    except Exception as exc:  # a broken file must stop the run, not crash it
        raise ReadError(f"cannot read {path.name} as {fmt}: {type(exc).__name__}: {exc}") from exc
    if not segments:
        raise ReadError(f"{path.name}: no text found.")
    return fmt, segments


# --- chunks ---------------------------------------------------------------------------


def split_long(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, buf = [], ""
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        while len(sentence) > limit:  # a sentence with no stop
            if buf:
                parts.append(buf)
                buf = ""
            parts.append(sentence[:limit])
            sentence = sentence[limit:]
        if buf and len(buf) + 1 + len(sentence) > limit:
            parts.append(buf)
            buf = sentence
        else:
            buf = f"{buf} {sentence}".strip()
    if buf:
        parts.append(buf)
    return parts


def to_chunks(segments: list[Segment]) -> list[dict]:
    """One chunk per segment (long ones split by sentence), numbered C-0001..."""
    chunks = []
    for seg in segments:
        for text in split_long(seg.text):
            chunk = {"id": f"C-{len(chunks) + 1:04d}", "section": seg.section or "Documento",
                     "page": seg.page, "text": text}
            if seg.sheet is not None:
                chunk["sheet"] = seg.sheet
            if seg.row is not None:
                chunk["row"] = seg.row
            chunks.append(chunk)
    if len(chunks) > 9999:
        raise ReadError("more than 9999 chunks; split the document.")
    return chunks


PT_WORDS = {"de", "que", "o", "a", "do", "da", "em", "um", "para", "com", "não", "uma", "os", "no", "na", "por",
            "deve", "cada", "quando", "sistema", "usuário", "cliente", "são", "ser"}
EN_WORDS = {"the", "of", "and", "to", "in", "is", "that", "for", "it", "with", "as", "be", "must", "should",
            "each", "when", "system", "user", "customer", "are"}


def language(texts: list[str]) -> str:
    words = re.findall(r"[a-zà-ú]+", " ".join(texts).lower())
    pt = sum(w in PT_WORDS for w in words)
    en = sum(w in EN_WORDS for w in words)
    return "en" if en > pt else "pt"
