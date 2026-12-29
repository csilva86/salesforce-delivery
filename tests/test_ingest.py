"""M1 gate: on fictitious documents, no name leaks and the way back restores them all."""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "examples" / "documentos"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
import ingest  # noqa: E402
import restore as restore_script  # noqa: E402
from delivery.anonymize import PATTERNS, PLACEHOLDER, fold  # noqa: E402
from delivery.contracts import validate  # noqa: E402

# Everything in the fictitious documents that must never reach requisitos/.
SECRETS = ["Mariana Teixeira", "Mariana", "Teixeira", "Rafael Lins", "Rafael", "Lins", "Pinheiro Alto",
           "Ribeirão Preto", "mariana.teixeira@pinheiroalto.example", "rafael.lins@pinheiroalto.example",
           "99876-5432", "3456-7890", "123.456.789-00", "12.345.678/0001-00", "fornecedor.pinheiroalto.example"]


@pytest.fixture()
def acme(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "LOCAL_CONFIG", tmp_path / "delivery.local.json")
    ws = tmp_path / "Área de Trabalho" / "clientes"
    ws.mkdir(parents=True)
    assert client.main(["init", str(ws)]) == 0
    assert client.main(["new", "acme"]) == 0
    folder = ws / "acme"
    (folder / "autorizacao.md").write_text(
        "---\nia_permitida: true\ncontrato: \"C-1\"\nautorizado_por: \"Fulano\"\ndata: 2026-12-29\n"
        "plano_api: \"Team\"\nretencao_registrada: true\n---\n", encoding="utf-8")
    shutil.copy(DOCS / "termos.txt", folder / "privado" / "termos.txt")
    return folder


def put(folder: Path, fmt: str) -> None:
    shutil.copy(DOCS / f"requisitos.{fmt}", folder / "entrada" / f"requisitos.{fmt}")


def chunks(folder: Path) -> dict:
    return json.loads((folder / "requisitos" / "chunks.json").read_text(encoding="utf-8"))


def leaks(text: str) -> list[str]:
    folded = fold(text)
    found = [s for s in SECRETS if re.search(r"(?<!\w)" + re.escape(fold(s)) + r"(?!\w)", folded)]
    found += [f"{kind}: {m.group(0)}" for kind, rx in PATTERNS for m in rx.finditer(PLACEHOLDER.sub(" ", text))]
    return found


@pytest.mark.parametrize("fmt", ["docx", "pdf", "xlsx", "md"])
def test_no_name_leaks_and_the_way_back_restores_all(acme, fmt):
    put(acme, fmt)
    assert ingest.main(["read", "acme"]) == 0
    assert validate(acme / "requisitos" / "chunks.json") == []
    text = (acme / "requisitos" / "chunks.json").read_text(encoding="utf-8")
    assert leaks(text) == []
    data = chunks(acme)
    assert data["document"]["format"] == fmt
    assert data["anonymization"]["status"] == "pending-review"
    assert data["anonymization"]["candidates"] == 0
    assert {"PESSOA", "EMPRESA", "EMAIL", "TELEFONE", "CPF"} <= set(data["anonymization"]["replacements"])

    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 0
    assert chunks(acme)["anonymization"]["status"] == "approved"
    assert json.loads((acme / "run-state.json").read_text(encoding="utf-8"))["stage"] == "extract"

    assert restore_script.main(["acme", "chunks.json"]) == 0
    back = (acme / "entrega" / "chunks.json").read_text(encoding="utf-8")
    assert PLACEHOLDER.search(back) is None
    for original in json.loads((acme / "privado" / "mapa.json").read_text(encoding="utf-8")).values():
        assert original in back


def test_a_name_missing_from_the_terms_blocks_approval(acme, capsys):
    doc = (DOCS / "requisitos.md").read_text(encoding="utf-8") + "\nA aprovação final é de Joana Prado.\n"
    (acme / "entrada" / "requisitos.md").write_text(doc, encoding="utf-8")
    assert ingest.main(["read", "acme"]) == 0
    assert chunks(acme)["anonymization"]["candidates"] == 2
    review = (acme / "privado" / "revisao.md").read_text(encoding="utf-8")
    assert "## Joana (1×)" in review and "## Prado (1×)" in review
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 1
    assert "Joana" in capsys.readouterr().err

    with (acme / "privado" / "termos.txt").open("a", encoding="utf-8") as f:
        f.write("pessoa: Joana Prado\n")
    assert ingest.main(["read", "acme"]) == 0
    assert "Joana" not in (acme / "requisitos" / "chunks.json").read_text(encoding="utf-8")
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 0


def test_ignore_list_clears_a_safe_word(acme):
    doc = (DOCS / "requisitos.md").read_text(encoding="utf-8") + "\nO módulo Biblioteca360 roda no Salesforce.\n"
    (acme / "entrada" / "requisitos.md").write_text(doc, encoding="utf-8")
    assert ingest.main(["read", "acme"]) == 0
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 1
    (acme / "privado" / "ignorar.txt").write_text("Biblioteca360\n", encoding="utf-8")
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 0


def test_nothing_is_read_before_authorisation(acme, capsys):
    (acme / "autorizacao.md").write_text(client.AUTH_TEMPLATE, encoding="utf-8")
    put(acme, "md")
    assert ingest.main(["read", "acme"]) == 1
    assert "NOT authorised" in capsys.readouterr().err
    assert not (acme / "requisitos" / "chunks.json").exists()
    assert not (acme / "privado" / "mapa.json").exists()


def blank_scan(folder: Path) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with (folder / "entrada" / "scan.pdf").open("wb") as f:
        writer.write(f)


def test_scanned_pdf_without_tesseract_says_how_to_install(acme, capsys, monkeypatch):
    import delivery.reader as reader

    monkeypatch.setattr(reader, "find_tesseract", lambda: None)
    blank_scan(acme)
    assert ingest.main(["read", "acme"]) == 1
    assert "Tesseract was not found" in capsys.readouterr().err


def ocr_available() -> bool:
    import delivery.reader as reader

    exe = reader.find_tesseract()
    try:
        return bool(exe) and {"por", "eng"} <= reader.tesseract_languages(exe)
    except Exception:
        return False


needs_ocr = pytest.mark.skipif(not ocr_available(), reason="Tesseract with por and eng is not installed")


@needs_ocr
def test_scanned_pdf_no_name_leaks_and_the_way_back_restores_all(acme):
    shutil.copy(DOCS / "requisitos-escaneado.pdf", acme / "entrada" / "requisitos-escaneado.pdf")
    assert ingest.main(["read", "acme"]) == 0
    text = (acme / "requisitos" / "chunks.json").read_text(encoding="utf-8")
    assert leaks(text) == []
    data = chunks(acme)
    assert data["document"]["format"] == "pdf-ocr"
    assert all(0 <= c["ocr_confidence"] <= 1 for c in data["chunks"])
    assert any("equipe da biblioteca" in c["text"] for c in data["chunks"])
    flags = ["--ocr-reviewed"] if data["anonymization"]["ocr_low_confidence"] else []
    assert ingest.main(["approve", "acme", "--by", "Consultor", *flags]) == 0
    assert restore_script.main(["acme", "chunks.json"]) == 0
    back = (acme / "entrega" / "chunks.json").read_text(encoding="utf-8")
    assert "Mariana Teixeira" in back and PLACEHOLDER.search(back) is None


@needs_ocr
def test_blank_scan_has_no_text(acme, capsys):
    blank_scan(acme)
    assert ingest.main(["read", "acme"]) == 1
    assert "no text found" in capsys.readouterr().err


def test_low_confidence_ocr_needs_the_consultants_review(acme, monkeypatch, capsys):
    """OCR misreads: '@' as 'O', a digit inside a name, a letter inside a CPF. None may leak."""
    import delivery.reader as reader

    misread = [("1. Acesso", 0.95),
               ("Contato: mariana.teixeira O pinheiroalto.example, Mariana Te1xeira, CPF 123.456.78g-00.", 0.61),
               ("Rafaei Lins aprova os acessos da equipe.", 0.92)]
    monkeypatch.setattr(reader, "ocr_pdf_pages", lambda path, numbers: {n: misread for n in numbers})
    blank_scan(acme)
    assert ingest.main(["read", "acme"]) == 0
    text = (acme / "requisitos" / "chunks.json").read_text(encoding="utf-8")
    for secret in ("mariana", "Te1xeira", "pinheiroalto", "Rafaei", "Lins", "78g"):
        assert secret.lower() not in text.lower(), secret
    data = chunks(acme)
    assert data["anonymization"]["ocr_low_confidence"] == 1
    assert "C-0001 (página 1, 61%)" in (acme / "privado" / "revisao.md").read_text(encoding="utf-8")
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 1
    assert "--ocr-reviewed" in capsys.readouterr().err
    assert ingest.main(["approve", "acme", "--by", "Consultor", "--ocr-reviewed"]) == 0
    assert chunks(acme)["anonymization"]["ocr_reviewed"] is True
    assert validate(acme / "requisitos" / "chunks.json") == []


def test_two_documents_need_a_choice(acme):
    put(acme, "md")
    put(acme, "docx")
    assert ingest.main(["read", "acme"]) == 1
    assert ingest.main(["read", "acme", "--doc", "requisitos.docx"]) == 0
    assert chunks(acme)["document"]["format"] == "docx"


def test_an_approved_reading_is_not_overwritten_by_accident(acme):
    put(acme, "md")
    assert ingest.main(["read", "acme"]) == 0
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 0
    assert ingest.main(["read", "acme"]) == 1
    assert ingest.main(["read", "acme", "--force"]) == 0
    assert chunks(acme)["anonymization"]["status"] == "pending-review"


def test_bad_terms_file_is_refused(acme, capsys):
    put(acme, "md")
    (acme / "privado" / "termos.txt").write_text("Mariana Teixeira\n", encoding="utf-8")
    assert ingest.main(["read", "acme"]) == 1
    assert "categoria: termo" in capsys.readouterr().err


def test_restore_stays_inside_requisitos(acme):
    put(acme, "md")
    assert ingest.main(["read", "acme"]) == 0
    assert restore_script.main(["acme", "../privado/mapa.json"]) == 1
    assert restore_script.main(["acme", "missing.json"]) == 1


def test_restore_lists_unknown_placeholders(acme, capsys):
    put(acme, "md")
    assert ingest.main(["read", "acme"]) == 0
    (acme / "requisitos" / "notes.md").write_text("[PESSOA_1] e [PESSOA_99]", encoding="utf-8")
    assert restore_script.main(["acme", "notes.md"]) == 0
    assert "[PESSOA_99]" in capsys.readouterr().out
    assert (acme / "entrega" / "notes.md").read_text(encoding="utf-8") == "Mariana Teixeira e [PESSOA_99]"
