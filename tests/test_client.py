"""scripts/client.py: client folders outside git, and the G3 authorisation gate."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import client  # noqa: E402
from delivery.contracts import errors  # noqa: E402


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "LOCAL_CONFIG", tmp_path / "delivery.local.json")
    folder = tmp_path / "Área de Trabalho" / "clientes"
    folder.mkdir(parents=True)
    assert client.main(["init", str(folder)]) == 0
    return folder


def filled_auth(folder: Path) -> None:
    (folder / "autorizacao.md").write_text(
        "---\nia_permitida: true\ncontrato: \"C-1\"\nautorizado_por: \"Fulano\"\ndata: 2026-12-29\n"
        "plano_api: \"Team\"\nretencao_registrada: true\n---\n", encoding="utf-8")


def test_new_creates_the_folder_layout(ws):
    assert client.main(["new", "acme"]) == 0
    folder = ws / "acme"
    for sub in client.FOLDERS:
        assert (folder / sub).is_dir()
    state = json.loads((folder / "run-state.json").read_text(encoding="utf-8"))
    assert errors(state, "run-state.schema.json") == []
    assert state["stage"] == "authorization"


def test_new_never_overwrites(ws):
    assert client.main(["new", "acme"]) == 0
    (ws / "acme" / "requisitos" / "keep.txt").write_text("x")
    assert client.main(["new", "acme"]) == 1
    assert (ws / "acme" / "requisitos" / "keep.txt").exists()


@pytest.mark.parametrize("name", ["Acme", "a", "acme corp", "../x", "acme_ltda", "x" * 41])
def test_client_names_are_code_names(ws, name):
    assert client.main(["new", name]) == 1


def test_workspace_inside_git_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "LOCAL_CONFIG", tmp_path / "delivery.local.json")
    repo = tmp_path / "some-repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "clientes").mkdir()
    assert client.main(["init", str(repo / "clientes")]) == 1


def test_workspace_inside_this_repository_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "LOCAL_CONFIG", tmp_path / "delivery.local.json")
    monkeypatch.setattr(client, "inside_git", lambda p: None)
    assert client.main(["init", str(ROOT / "docs")]) == 1


def test_template_is_not_authorised(ws, capsys):
    client.main(["new", "acme"])
    assert client.main(["check-auth", "acme"]) == 1
    out = capsys.readouterr().out
    assert "NOT authorised" in out and "ia_permitida" in out and "retencao_registrada" in out


def test_filled_authorisation_passes(ws):
    client.main(["new", "acme"])
    filled_auth(ws / "acme")
    assert client.main(["check-auth", "acme"]) == 0


@pytest.mark.parametrize("field,value", [("ia_permitida", "false"), ("contrato", '""'), ("data", "ontem"),
                                         ("retencao_registrada", '"sim"')])
def test_each_authorisation_field_matters(ws, field, value):
    client.main(["new", "acme"])
    filled_auth(ws / "acme")
    path = ws / "acme" / "autorizacao.md"
    lines = [f"{field}: {value}" if line.startswith(field + ":") else line
             for line in path.read_text(encoding="utf-8").splitlines()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert client.main(["check-auth", "acme"]) == 1


def test_use_sets_the_active_client(ws):
    assert client.main(["use", "acme"]) == 1  # no folder yet
    client.main(["new", "acme"])
    assert client.main(["use", "acme"]) == 0
    assert client.read_config()["activeClient"] == "acme"
    assert client.main(["check-auth"]) == 1  # template, active client by default


def test_status_without_setup(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(client, "LOCAL_CONFIG", tmp_path / "none.json")
    assert client.main(["status"]) == 0
    assert "not set" in capsys.readouterr().out
