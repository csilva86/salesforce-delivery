"""Units of the reader and the anonymiser."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from delivery.anonymize import Anonymizer, TermsError, candidates, parse_terms, restore  # noqa: E402
from delivery.reader import MAX_CHUNK_CHARS, ReadError, Segment, language, read, split_long, to_chunks  # noqa: E402

DOCS = ROOT / "examples" / "documentos"


# --- reader -------------------------------------------------------------------------


def test_docx_keeps_sections_and_table_rows():
    fmt, segs = read(DOCS / "requisitos.docx")
    assert fmt == "docx"
    assert any(s.section == "2. Acesso" and "equipe da biblioteca" in s.text for s in segs)
    rows = [s for s in segs if s.row]
    assert rows and rows[0].text.startswith("Requisito: Limite de 3")


def test_pdf_keeps_pages_and_sections():
    fmt, segs = read(DOCS / "requisitos.pdf")
    assert fmt == "pdf" and all(s.page == 1 for s in segs)
    assert any(s.section.startswith("3. Dados") for s in segs)


def test_xlsx_rows_carry_sheet_and_row():
    fmt, segs = read(DOCS / "requisitos.xlsx")
    assert fmt == "xlsx"
    assert [s.row for s in segs] == [2, 3, 4, 5]
    assert segs[0].text.startswith("Id: R1; Requisito: Cada colaborador")


def test_unsupported_and_broken_files(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    with pytest.raises(ReadError, match="supported formats"):
        read(tmp_path / "a.txt")
    (tmp_path / "b.docx").write_bytes(b"not a zip")
    with pytest.raises(ReadError, match="cannot read"):
        read(tmp_path / "b.docx")


def test_long_text_is_split_by_sentence():
    text = "Frase curta número um. " * 200
    parts = split_long(text.strip())
    assert all(len(p) <= MAX_CHUNK_CHARS for p in parts) and len(parts) > 1
    assert " ".join(parts) == text.strip()
    chunks = to_chunks([Segment(text.strip(), "S")])
    assert chunks[0]["id"] == "C-0001" and chunks[-1]["id"] == f"C-{len(parts):04d}"


def test_language():
    assert language(["O sistema deve enviar um aviso para o cliente."]) == "pt"
    assert language(["The system must send a reminder to the user when the loan is due."]) == "en"


# --- anonymiser --------------------------------------------------------------------


def test_terms_ignore_case_and_accents():
    a = Anonymizer(parse_terms("local: São José dos Campos\nempresa: Açúcar Doce"))
    out = a.anonymize("Fábricas em SAO JOSE DOS CAMPOS e sao josé dos campos; marca acucar doce.")
    assert out == "Fábricas em [LOCAL_1] e [LOCAL_1]; marca [EMPRESA_1]."


def test_person_parts_need_a_capital():
    a = Anonymizer(parse_terms("pessoa: Rosa Lins"))
    assert a.anonymize("Rosa aprova; a cor rosa; Lins revisa.") == "[PESSOA_1] aprova; a cor rosa; [PESSOA_1] revisa."


def test_patterns_and_same_placeholder_for_same_value():
    a = Anonymizer([])
    out = a.anonymize("ana@x.example e ANA@X.EXAMPLE, tel (11) 91234-5678, cpf 11122233344, "
                      "cnpj 11.222.333/0001-99, https://x.example/a?b=1")
    assert out == "[EMAIL_1] e [EMAIL_1], tel [TELEFONE_1], cpf [CPF_1], cnpj [CNPJ_1], [URL_1]"


def test_dates_and_small_numbers_stay():
    a = Anonymizer([])
    text = "Até 2026-12-29, 3 livros, 2.000 títulos, versão 2.162.7, 85% de cobertura."
    assert a.anonymize(text) == text


def test_restore_is_the_inverse():
    a = Anonymizer(parse_terms("pessoa: Ana Souza\nempresa: Editora Aurora"))
    text = "Ana Souza (ana@aurora.example) da Editora Aurora."
    assert restore(a.anonymize(text), a.mapping) == text


def test_terms_file_errors():
    with pytest.raises(TermsError, match="categoria: termo"):
        parse_terms("Ana Souza")
    with pytest.raises(TermsError, match="unknown category"):
        parse_terms("cliente: Ana")
    assert parse_terms("# comment\n\npessoa: Ana Souza  # owner\nPESSOA: ana souza") == [("pessoa", "Ana Souza")]


def test_candidates_skip_common_words_and_placeholders():
    found = dict(candidates(["O Sistema deve avisar [PESSOA_1]. Reunião com Joana na ACME, conta 123456789012."]))
    assert set(found) == {"Joana", "ACME", "123456789012"}
    assert dict(candidates(["Joana"], ignore={"joana"})) == {}


# --- OCR (M1.1) -------------------------------------------------------------------------


def test_parse_tsv_groups_paragraphs_and_confidence():
    from delivery.reader import parse_tsv

    head = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
    rows = [(1, 1, 1, "2. Acesso", 90), (1, 1, 2, "Só a equipe", 80), (1, 1, 3, "cria livros.", 70),
            (2, 1, 1, "Outro bloco", 60)]
    lines = [head, "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t-1\t "]
    for block, par, line, text, conf in rows:
        for w, word in enumerate(text.split(), start=1):
            lines.append(f"5\t1\t{block}\t{par}\t{line}\t{w}\t0\t0\t1\t1\t{conf}\t{word}")
    out = parse_tsv("\n".join(lines))
    assert [p for p, _ in out] == ["2. Acesso", "Só a equipe cria livros.", "Outro bloco"]
    assert out[2][1] == 0.6


def test_ocr_mode_catches_misreads():
    a = Anonymizer(parse_terms("pessoa: Mariana Teixeira\nempresa: Pinheiro Alto"))
    out = a.anonymize("mariana.teixeira O pinheiroalto.example; Te1xeira; Pinheir0 Alto; CPF 123.456.78g-0O", ocr=True)
    assert out == "[EMAIL_1]; [PESSOA_1]; [EMPRESA_1] Alto; CPF [NUMERO_1]"


def test_lower_case_names_and_fuzzy_matching_are_ocr_only():
    a = Anonymizer(parse_terms("pessoa: Rosa Teixeira"))
    assert a.anonymize("a cor rosa e Teixera") == "a cor rosa e Teixera"
    assert a.anonymize("a cor rosa e Teixera", ocr=True) == "a cor [PESSOA_1] e [PESSOA_1]"


def test_bare_domains_go_and_public_ones_stay():
    a = Anonymizer([])
    out = a.anonymize("Site pinheiroalto.com.br, login.salesforce.com, arquivo chunks.json, versão 2.162.7, S.A.")
    assert out == "Site [URL_1], login.salesforce.com, arquivo chunks.json, versão 2.162.7, S.A."
