#!/usr/bin/env python3
"""Read the client's document and anonymise it (M1). Human only: it opens entrada/ and privado/.

    python scripts/ingest.py read <client> [--doc FILE] [--force]
    python scripts/ingest.py approve <client> --by "<name>" [--ocr-reviewed]

`read`
  1. stops unless the client is authorised (G3, autorizacao.md);
  2. reads the one document in entrada/ (docx, pdf, xlsx or md; --doc picks one); scanned
     pdf pages go through OCR on this machine (Tesseract, M1.1);
  3. replaces URLs, e-mails, CPF, CNPJ, phones and the terms in privado/termos.txt;
  4. writes requisitos/chunks.json (anonymised, status pending-review),
     privado/mapa.json (placeholder -> original) and privado/revisao.md (what
     still looks like a name, with context, for you to review).

`approve` marks the anonymisation as reviewed. It refuses while any candidate
from revisao.md is neither a term (termos.txt: rerun `read`) nor listed as
safe (ignorar.txt, one word per line). When OCR read chunks with low
confidence, it also needs --ocr-reviewed: you compared those chunks (listed in
revisao.md) with the original. Extraction (M2) starts only after it.

Exit codes: 0 ok, 1 refused (fix and rerun), 2 setup error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
from delivery import state  # noqa: E402
from delivery.anonymize import Anonymizer, TermsError, candidates, parse_terms  # noqa: E402
from delivery.contracts import errors  # noqa: E402
from delivery.reader import LOW_CONFIDENCE, SUPPORTED, ReadError, language, read, to_chunks  # noqa: E402

TERMS_TEMPLATE = """# Client terms to anonymise: one per line, `categoria: termo`.
# Categories: pessoa, empresa, produto, local, outro. Case and accents do not matter.
# Example:
#   pessoa: Ana Souza
#   empresa: Editora Aurora
"""
IGNORE_TEMPLATE = """# Words from revisao.md that are safe to send (not names), one per line.
"""
CONTEXTS = 3


class IngestError(Exception):
    pass


def pick_document(entrada: Path, name: str | None) -> Path:
    if name:
        path = entrada / name
        if not path.is_file():
            raise IngestError(f"{name} is not in entrada/.")
        return path
    docs = sorted(p for p in entrada.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)
    if not docs:
        raise IngestError(f"entrada/ has no document ({', '.join(SUPPORTED)}).")
    if len(docs) > 1:
        raise IngestError(f"entrada/ has {len(docs)} documents; pick one with --doc.")
    return docs[0]


def read_list(path: Path, template: str) -> str:
    if not path.exists():
        path.write_text(template, encoding="utf-8")
    return path.read_text(encoding="utf-8-sig")


def ignore_words(privado: Path) -> set[str]:
    text = read_list(privado / "ignorar.txt", IGNORE_TEMPLATE)
    return {line.split("#", 1)[0].strip() for line in text.splitlines() if line.split("#", 1)[0].strip()}


def low_confidence(chunks: list[dict]) -> list[dict]:
    return [c for c in chunks if c.get("ocr_confidence") is not None and c["ocr_confidence"] < LOW_CONFIDENCE]


def review_report(found: list[tuple[str, int]], chunks: list[dict]) -> str:
    lines = ["# Revisão da anonimização", "",
             "Cada palavra abaixo ainda parece um nome ou um identificador. Para cada uma:",
             "", "- se é do cliente, ponha em `termos.txt` (`pessoa: ...`, `empresa: ...`) e rode `read` de novo;",
             "- se é segura, ponha em `ignorar.txt`.", "",
             "O `approve` só aceita quando esta lista estiver vazia.", ""]
    if not found:
        lines.append("Nenhum candidato. Confira uma amostra dos trechos e rode `approve`.")
    for word, count in found:
        lines.append(f"## {word} ({count}×)")
        shown = 0
        for c in chunks:
            if word in c["text"] and shown < CONTEXTS:
                i = c["text"].index(word)
                ctx = c["text"][max(0, i - 60): i + len(word) + 60].replace("\n", " ")
                lines.append(f"- {c['id']}: …{ctx}…")
                shown += 1
        lines.append("")
    low = low_confidence(chunks)
    if low:
        lines += ["# Trechos com OCR de baixa confiança", "",
                  f"O OCR leu {len(low)} trecho(s) com confiança abaixo de {LOW_CONFIDENCE:.0%}. Compare cada um "
                  "com o original: um nome lido errado pode ter escapado. Se achar um, ponha em `termos.txt` "
                  "e rode `read` de novo. Depois, aprove com `--ocr-reviewed`.", ""]
        for c in low:
            lines.append(f"- {c['id']} (página {c.get('page')}, {c['ocr_confidence']:.0%}): {c['text']}")
        lines.append("")
    return "\n".join(lines) + "\n"


def cmd_read(name: str, doc: str | None, force: bool) -> str:
    folder = client.client_dir(name)
    ok, msg = client.cmd_check_auth(name)
    if not ok:
        raise IngestError(msg)
    started = time.monotonic()
    out_path = folder / "requisitos" / "chunks.json"
    if out_path.exists() and not force:
        current = json.loads(out_path.read_text(encoding="utf-8"))
        if (current.get("anonymization") or {}).get("status") == "approved":
            raise IngestError("chunks.json is already approved; rerun with --force to read again "
                              "(the approval is cleared and M2 waits for a new one).")
    source = pick_document(folder / "entrada", doc)
    privado = folder / "privado"
    try:
        terms = parse_terms(read_list(privado / "termos.txt", TERMS_TEMPLATE))
    except TermsError as exc:
        raise IngestError(str(exc)) from exc
    fmt, segments = read(source)
    anon = Anonymizer(terms)
    for seg in segments:
        ocr = seg.ocr_confidence is not None
        seg.text = anon.anonymize(seg.text, ocr=ocr)
        seg.section = anon.anonymize(seg.section, ocr=ocr)
        if seg.sheet:
            seg.sheet = anon.anonymize(seg.sheet)
    if any(seg.ocr_confidence is not None for seg in segments):
        fmt = "pdf-ocr"
    chunks = to_chunks(segments)
    found = candidates([c["text"] for c in chunks] + [c["section"] for c in chunks], ignore_words(privado))
    replacements: dict[str, int] = {}
    for ph in anon.mapping:
        kind = ph[1:].rsplit("_", 1)[0]
        replacements[kind] = replacements.get(kind, 0) + 1
    data = {
        "schema_version": 1,
        "document": {"id": "DOC-01", "format": fmt, "language": language([c["text"] for c in chunks]),
                     "pages": max((c["page"] or 0 for c in chunks), default=0) or None,
                     "sha256": hashlib.sha256(source.read_bytes()).hexdigest()},
        "anonymized": True,
        "anonymization": {"status": "pending-review", "terms": len(terms), "replacements": replacements,
                          "candidates": len(found), "ocr_low_confidence": len(low_confidence(chunks)),
                          "by": None, "on": None},
        "chunks": chunks,
    }
    problems = errors(data, "chunks.schema.json")
    if problems:
        raise IngestError(f"chunks.json would be invalid: {problems[:3]}")
    (privado / "mapa.json").write_text(json.dumps(anon.mapping, indent=2, ensure_ascii=False) + "\n",
                                       encoding="utf-8")
    (privado / "revisao.md").write_text(review_report(found, chunks), encoding="utf-8")
    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    state.record(folder, "ingest", "ingest.read", time.monotonic() - started)
    kinds = ", ".join(f"{k} {v}" for k, v in sorted(replacements.items())) or "none"
    low = len(low_confidence(chunks))
    return (f"Read {source.name} ({fmt}): {len(chunks)} chunks.\n"
            f"Placeholders: {kinds}.\n"
            f"Candidates to review: {len(found)} (privado/revisao.md).\n"
            + (f"OCR chunks with low confidence: {low} (compare them with the original; approve with "
               f"--ocr-reviewed).\n" if low else "")
            + ("Next: review revisao.md, update termos.txt or ignorar.txt, and run `read` again.\n"
               if found else "") +
            f"When the list is empty: python scripts/ingest.py approve {name} --by \"<your name>\"")


def cmd_approve(name: str, by: str, ocr_reviewed: bool = False) -> str:
    folder = client.client_dir(name)
    if not by.strip():
        raise IngestError("--by needs your name.")
    path = folder / "requisitos" / "chunks.json"
    if not path.exists():
        raise IngestError(f"No chunks.json yet. Run `python scripts/ingest.py read {name}` first.")
    data = json.loads(path.read_text(encoding="utf-8"))
    found = candidates([c["text"] for c in data["chunks"]] + [c["section"] for c in data["chunks"]],
                       ignore_words(folder / "privado"))
    if found:
        listed = ", ".join(w for w, _ in found[:10]) + (" ..." if len(found) > 10 else "")
        raise IngestError(f"G2: {len(found)} candidates are still open ({listed}). "
                          "Put each in termos.txt (then `read` again) or in ignorar.txt.")
    low = low_confidence(data["chunks"])
    if low and not ocr_reviewed:
        raise IngestError(f"G2: OCR read {len(low)} chunk(s) with low confidence ({', '.join(c['id'] for c in low[:10])}). "
                          "Compare them with the original (privado/revisao.md), then approve with --ocr-reviewed.")
    data["anonymization"].update(status="approved", candidates=0, by=by.strip(), on=date.today().isoformat())
    if low:
        data["anonymization"]["ocr_reviewed"] = True
    problems = errors(data, "chunks.schema.json")
    if problems:
        raise IngestError(f"chunks.json would be invalid: {problems[:3]}")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    state.set_stage(folder, "extract")
    return f"Anonymisation approved by {by.strip()}. {len(data['chunks'])} chunks are ready for extraction (M2)."


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Read and anonymise the client's document (see docstring).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("read")
    r.add_argument("client")
    r.add_argument("--doc")
    r.add_argument("--force", action="store_true")
    a = sub.add_parser("approve")
    a.add_argument("client")
    a.add_argument("--by", required=True)
    a.add_argument("--ocr-reviewed", action="store_true",
                   help="you compared the low-confidence OCR chunks with the original")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "read":
            print(cmd_read(args.client, args.doc, args.force))
        else:
            print(cmd_approve(args.client, args.by, args.ocr_reviewed))
    except (IngestError, ReadError, client.ClientError) as exc:
        print(f"[ingest] {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[ingest] setup error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
