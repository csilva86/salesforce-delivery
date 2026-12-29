"""scripts/check_no_client_data.py: the CI net for G1."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_no_client_data as cnd  # noqa: E402


# Built at run time so this file does not hold a valid CPF, CNPJ or real-looking e-mail itself.
VALID_CPF = "529.982.247-" + "25"
VALID_CNPJ = "11.222.333/0001-" + "81"
REAL_EMAIL = "joao" + "@" + "empresa.com.br"


@pytest.mark.parametrize("text", ["CPF " + VALID_CPF, "cpf " + VALID_CPF.replace(".", "").replace("-", ""),
                                  "CNPJ " + VALID_CNPJ, "fale com " + REAL_EMAIL])
def test_finds_personal_data(text):
    assert cnd.scan_text(text)


@pytest.mark.parametrize("text", ["529.982.247-26", "111.111.111-11", "Order 123.456.789-00",
                                  "ana@example.com", "dev@exemplo.test", "x@users.noreply.github.com",
                                  "version 2.162.7", "2026-12-29T12:00:00Z"])
def test_ignores_safe_text(text):
    assert cnd.scan_text(text) == []


def test_found_values_are_not_printed_in_full():
    found = " ".join(cnd.scan_text(VALID_CPF + " " + REAL_EMAIL))
    assert "982.247" not in found and "joao" not in found


@pytest.mark.parametrize("rel", ["clientes/acme/requisitos/chunks.json", "delivery.local.json",
                                 "docs/requisitos-cliente.docx", "scripts/contrato.pdf"])
def test_forbidden_paths(tmp_path, rel):
    assert cnd.scan_file(rel, tmp_path / "missing")


def test_example_documents_are_allowed(tmp_path):
    assert cnd.scan_file("examples/exemplo-biblioteca/entrada/doc.docx", tmp_path / "missing") == []


def test_this_repository_is_clean():
    if not (ROOT / ".git").exists():
        files = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
                 if p.is_file() and not any(x in p.parts for x in (".git", "__pycache__", ".pytest_cache"))]
    else:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        files += subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=ROOT,
                                capture_output=True, text=True).stdout.split()
    assert cnd.main(files) == 0
