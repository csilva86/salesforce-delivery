#!/usr/bin/env python3
"""Build the fictitious requirement documents used by the M1 tests and the demo.

    python examples/documentos/build_examples.py

Writes requisitos.docx, requisitos.pdf (with a text layer), requisitos.xlsx,
requisitos.md and requisitos-escaneado.pdf (the same pdf as images only, so it
needs OCR) beside this file. Every name, company, e-mail, phone, CPF and
CNPJ is invented; the CPF and CNPJ numbers have invalid check digits on purpose,
and e-mails use the reserved .example domain.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

TITLE = "Requisitos funcionais - Biblioteca corporativa da Editora Pinheiro Alto"
INTRO = ("EXEMPLO FICTÍCIO. A Editora Pinheiro Alto, com sede em Ribeirão Preto, mantém uma biblioteca "
         "corporativa com cerca de 2.000 livros e quer controlar os empréstimos no Salesforce. "
         "Responsável pelo projeto: Mariana Teixeira (mariana.teixeira@pinheiroalto.example, (16) 99876-5432).")
SECTIONS = [
    ("1. Empréstimos", [
        "Cada colaborador pode ter no máximo 3 livros emprestados ao mesmo tempo. O sistema deve impedir "
        "um quarto empréstimo e mostrar uma mensagem clara.",
        "Quando faltar um dia para a devolução, o colaborador recebe um aviso por e-mail. "
        "Mariana quer ver os atrasos num painel toda segunda-feira.",
    ]),
    ("2. Acesso", [
        "Só a equipe da biblioteca cria e edita livros; os demais colaboradores apenas consultam. "
        "Rafael Lins, da TI, administra os acessos.",
    ]),
    ("3. Dados para faturamento", [
        "Fornecedor de livros: CNPJ 12.345.678/0001-00. Contato do financeiro: CPF 123.456.789-00, "
        "telefone (16) 3456-7890. Portal do fornecedor: https://fornecedor.pinheiroalto.example/pedidos.",
    ]),
]
TABLE = [("Requisito", "Prioridade", "Dono"),
         ("Limite de 3 empréstimos", "Alta", "Mariana Teixeira"),
         ("Aviso de devolução", "Média", "Rafael Lins")]


def build_md() -> None:
    lines = [f"# {TITLE}", "", INTRO, ""]
    for heading, paras in SECTIONS:
        lines += [f"## {heading}", ""]
        for p in paras:
            lines += [p, ""]
    lines += ["## 4. Resumo", ""] + [f"- {r[0]}: {r[1]}, {r[2]}" for r in TABLE[1:]]
    (HERE / "requisitos.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_docx() -> None:
    from docx import Document

    doc = Document()
    doc.core_properties.author = "Exemplo"
    doc.add_heading(TITLE, level=1)
    doc.add_paragraph(INTRO)
    for heading, paras in SECTIONS:
        doc.add_heading(heading, level=2)
        for p in paras:
            doc.add_paragraph(p)
    doc.add_heading("4. Resumo", level=2)
    table = doc.add_table(rows=0, cols=3)
    for row in TABLE:
        cells = table.add_row().cells
        for c, v in zip(cells, row):
            c.text = v
    doc.save(str(HERE / "requisitos.docx"))


def build_pdf() -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

    styles = getSampleStyleSheet()
    story = [Paragraph(TITLE, styles["Title"]), Paragraph(INTRO, styles["BodyText"]), Spacer(1, 12)]
    for heading, paras in SECTIONS:
        story.append(Paragraph(heading, styles["Heading2"]))
        for p in paras:
            story += [Paragraph(p, styles["BodyText"]), Spacer(1, 6)]
    story += [Paragraph("4. Resumo", styles["Heading2"]), Table([list(r) for r in TABLE])]
    doc = SimpleDocTemplate(str(HERE / "requisitos.pdf"), pagesize=A4, author="Exemplo", title="Exemplo")
    doc.build(story)


def build_scanned_pdf() -> None:
    """requisitos.pdf rendered to images and saved back as a pdf with no text layer."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(HERE / "requisitos.pdf"))
    pages = [pdf[i].render(scale=200 / 72).to_pil().convert("L") for i in range(len(pdf))]
    pdf.close()
    pages[0].save(str(HERE / "requisitos-escaneado.pdf"), save_all=True, append_images=pages[1:], resolution=200)


def build_xlsx() -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Requisitos Pinheiro Alto"
    ws.append(["Id", "Requisito", "Prioridade", "Solicitante", "Contato"])
    ws.append(["R1", SECTIONS[0][1][0], "Alta", "Mariana Teixeira", "mariana.teixeira@pinheiroalto.example"])
    ws.append(["R2", SECTIONS[0][1][1], "Média", "Mariana Teixeira", "(16) 99876-5432"])
    ws.append(["R3", SECTIONS[1][1][0], "Alta", "Rafael Lins", "rafael.lins@pinheiroalto.example"])
    ws.append(["R4", SECTIONS[2][1][0], "Baixa", "Financeiro", "CPF 123.456.789-00"])
    wb.properties.creator = "Exemplo"
    wb.save(str(HERE / "requisitos.xlsx"))


if __name__ == "__main__":
    build_md()
    build_docx()
    build_pdf()
    build_scanned_pdf()
    build_xlsx()
    print("Built requisitos.md, .docx, .pdf, .xlsx and requisitos-escaneado.pdf")
