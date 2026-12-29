"""Read a requirements document into segments: text plus where it came from.

Formats: docx, pdf, xlsx and md. A pdf page without a text layer (scanned) is
read by OCR on this machine (M1.1): Tesseract, Portuguese and English, with the
page rendered in memory and passed on stdin, so no image of the client's
document is ever written to disk. Each OCR paragraph keeps its confidence.

A segment is one paragraph, one table row or one spreadsheet row, with its
section (the last heading seen), page or sheet and row. Segments are later
grouped into chunks (`to_chunks`) after anonymisation.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SUPPORTED = {".docx": "docx", ".pdf": "pdf", ".xlsx": "xlsx", ".md": "md"}
MAX_CHUNK_CHARS = 1200
MIN_PDF_CHARS_PER_PAGE = 20  # below this, a page is treated as scanned and goes to OCR
OCR_LANGUAGES = ("por", "eng")
OCR_DPI = 300
OCR_TIMEOUT = 180
LOW_CONFIDENCE = 0.80  # an OCR chunk below this is reviewed by the consultant before any agent
WINDOWS_TESSERACT = (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                     os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"))


class ReadError(Exception):
    """The document cannot be read (format, scanned pdf, empty)."""


@dataclass
class Segment:
    text: str
    section: str
    page: int | None = None
    sheet: str | None = None
    row: int | None = None
    ocr_confidence: float | None = None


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


HEADING = re.compile(r"^\d+(\.\d+)*\.?\s+\S")


def is_heading(line: str) -> bool:
    """A short numbered line ("2. Empréstimos", "3.1 Acesso") starts a new section."""
    return bool(HEADING.match(line)) and len(line) <= 80 and not line.endswith(".")


def read_pdf(path: Path) -> list[Segment]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [(i, page.extract_text() or "") for i, page in enumerate(reader.pages, start=1)]
    if not pages:
        raise ReadError(f"{path.name}: no pages.")
    scanned = [n for n, text in pages if len(clean(text)) < MIN_PDF_CHARS_PER_PAGE]
    ocr = ocr_pdf_pages(path, scanned) if scanned else {}
    out, section = [], "Documento"
    for number, text in pages:
        if number in ocr:
            for para, conf in ocr[number]:
                if is_heading(para):
                    section = para
                    continue
                out.append(Segment(para, section, page=number, ocr_confidence=conf))
            continue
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
            if is_heading(line):
                flush()
                section = line
                continue
            para.append(line)
            if line.endswith((".", ":", ";")) and len(" ".join(para)) > 200:
                flush()
        flush()
    return [s for s in out if s.text]


# --- OCR (M1.1) ---------------------------------------------------------------------


def find_tesseract() -> str | None:
    """DELIVERY_TESSERACT, then PATH, then the usual Windows install folders."""
    candidates = [os.environ.get("DELIVERY_TESSERACT"), shutil.which("tesseract"), *WINDOWS_TESSERACT]
    return next((c for c in candidates if c and Path(c).is_file()), None)


@lru_cache(maxsize=4)
def tesseract_languages(exe: str) -> frozenset[str]:
    res = subprocess.run([exe, "--list-langs"], capture_output=True, timeout=60)
    lines = (res.stdout or res.stderr).decode("utf-8", "replace").splitlines()
    return frozenset(line.strip() for line in lines[1:] if line.strip())


def require_tesseract() -> str:
    exe = find_tesseract()
    if exe is None:
        raise ReadError("This pdf is scanned and needs OCR, but Tesseract was not found. Install it "
                        "(docs/setup.md, step 7) or set DELIVERY_TESSERACT to tesseract.exe.")
    missing = [lang for lang in OCR_LANGUAGES if lang not in tesseract_languages(exe)]
    if missing:
        raise ReadError(f"Tesseract has no language data for {', '.join(missing)}: add "
                        f"{', '.join(m + '.traineddata' for m in missing)} to its tessdata folder (docs/setup.md, step 7).")
    return exe


def ocr_png(png: bytes, exe: str) -> list[tuple[str, float]]:
    """Paragraphs and their mean word confidence (0-1) from Tesseract's TSV, image on stdin."""
    res = subprocess.run([exe, "stdin", "stdout", "-l", "+".join(OCR_LANGUAGES), "--dpi", str(OCR_DPI), "tsv"],
                         input=png, capture_output=True, timeout=OCR_TIMEOUT)
    if res.returncode != 0:
        raise ReadError(f"Tesseract failed: {res.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return parse_tsv(res.stdout.decode("utf-8", "replace"))


def parse_tsv(tsv: str) -> list[tuple[str, float]]:
    paragraphs: dict[tuple[int, int], list[tuple[int, str, float]]] = {}
    for line in tsv.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        word, conf = cols[11].strip(), float(cols[10])
        if not word or conf < 0:
            continue
        key = (int(cols[2]), int(cols[3]))
        paragraphs.setdefault(key, []).append((int(cols[4]), word, conf))
    out = []
    for key in sorted(paragraphs):
        words = paragraphs[key]
        lines: dict[int, list[str]] = {}
        for line_no, word, _ in words:
            lines.setdefault(line_no, []).append(word)
        # A heading on its own line inside a block becomes its own paragraph.
        current: list[str] = []
        confs = [c for _, _, c in words]
        mean = round(sum(confs) / len(confs) / 100, 3)
        for line_no in sorted(lines):
            text = " ".join(lines[line_no])
            if is_heading(text):
                if current:
                    out.append((clean(" ".join(current)), mean))
                    current = []
                out.append((text, mean))
            else:
                current.append(text)
        if current:
            out.append((clean(" ".join(current)), mean))
    return out


def ocr_pdf_pages(path: Path, numbers: list[int]) -> dict[int, list[tuple[str, float]]]:
    import pypdfium2 as pdfium

    exe = require_tesseract()
    pdf = pdfium.PdfDocument(str(path))
    try:
        out = {}
        for n in numbers:
            image = pdf[n - 1].render(scale=OCR_DPI / 72).to_pil().convert("L")
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            out[n] = ocr_png(buf.getvalue(), exe)
        return out
    finally:
        pdf.close()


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
            if seg.ocr_confidence is not None:
                chunk["ocr_confidence"] = seg.ocr_confidence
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
