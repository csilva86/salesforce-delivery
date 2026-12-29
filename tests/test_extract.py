"""M2: the exact parts around the agents (scripts/extract.py), with stand-in agents.

The real agents run in Claude Code on the consultant's machine (/extract); these
tests write what a correct or a faulty agent would write and check that the
script accepts the first and catches the second.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "examples" / "documentos"
EXPECTED = ROOT / "examples" / "avaliacao" / "extracao-esperada.json"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
import extract  # noqa: E402
import ingest  # noqa: E402
from delivery.anonymize import fold  # noqa: E402
from delivery.contracts import validate  # noqa: E402

AUTH = ("---\nia_permitida: true\ncontrato: \"C-1\"\nautorizado_por: \"Fulano\"\ndata: 2026-12-29\n"
        "plano_api: \"Team\"\nretencao_registrada: true\n---\n")

# What a correct extractor finds, keyed by a phrase of the chunk.
FINDINGS = {
    "no máximo 3 livros": [("Um colaborador tem no máximo 3 livros emprestados; o quarto é recusado.", "automation", "must")],
    "faltar um dia": [("O colaborador recebe um aviso por e-mail um dia antes da devolução.", "automation", "should"),
                      ("A coordenação vê os atrasos num painel.", "reporting", "should")],
    "equipe da biblioteca cria e edita": [("Só a equipe da biblioteca cria e edita livros.", "security", "must"),
                                          ("Os demais colaboradores apenas consultam os livros.", "security", "must")],
    "Limite de 3": [("Um colaborador tem no máximo 3 livros emprestados.", "automation", "must")],
}


@pytest.fixture()
def acme(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "LOCAL_CONFIG", tmp_path / "delivery.local.json")
    ws = tmp_path / "clientes"
    ws.mkdir()
    client.main(["init", str(ws)])
    client.main(["new", "acme"])
    folder = ws / "acme"
    (folder / "autorizacao.md").write_text(AUTH, encoding="utf-8")
    shutil.copy(DOCS / "termos.txt", folder / "privado" / "termos.txt")
    shutil.copy(DOCS / "requisitos.docx", folder / "entrada" / "requisitos.docx")
    assert ingest.main(["read", "acme"]) == 0
    assert ingest.main(["approve", "acme", "--by", "Consultor"]) == 0
    assert client.main(["use", "acme"]) == 0
    return folder


def ext_dir(folder: Path) -> Path:
    return folder / "requisitos" / "extraction"


def batches(folder: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(ext_dir(folder).glob("batch-[0-9][0-9].json"))]


def fake_extractor(batch: dict) -> dict:
    nn, reqs, skipped = batch["batch"], [], []
    for c in batch["chunks"]:
        found = [f for key, fs in FINDINGS.items() if fold(key) in fold(c["text"]) for f in fs]
        if not found:
            skipped.append({"chunk": c["id"], "reason": "context"})
        for statement, category, priority in found:
            reqs.append({"id": f"B{nn}-{len(reqs) + 1:03d}", "statement": statement, "actor": None,
                         "category": category, "priority": priority, "sources": [c["id"]], "acceptance": []})
    return {"schema_version": 1, "batch": nn, "requirements": reqs, "skipped": skipped, "questions": []}


def run_extractors(folder: Path, change=None) -> None:
    for b in batches(folder):
        result = fake_extractor(b)
        if change:
            change(b, result)
        path = ext_dir(folder) / f"batch-{b['batch']}.result.json"
        path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def fake_consolidator(folder: Path, change=None) -> None:
    local = [r for p in sorted(ext_dir(folder).glob("*.result.json"))
             for r in json.loads(p.read_text(encoding="utf-8"))["requirements"]]
    reqs = []
    # The table row "Limite de 3" repeats the loan limit: a correct consolidator merges it.
    limit = [r for r in local if "no máximo 3" in r["statement"]]
    for r in local:
        if r in limit[1:]:
            continue
        merged = [x["id"] for x in limit] if r is limit[0] else [r["id"]]
        sources = sorted({s for x in local if x["id"] in merged for s in x["sources"]})
        reqs.append({"id": f"FR-{len(reqs) + 1:03d}", "statement": r["statement"], "actor": r["actor"],
                     "category": r["category"], "priority": r["priority"], "sources": sources,
                     "acceptance": [], "merged_from": merged})
    chunks = json.loads((folder / "requisitos" / "chunks.json").read_text(encoding="utf-8"))
    fr = {"schema_version": 1, "document_id": chunks["document"]["id"], "language": chunks["document"]["language"],
          "requirements": reqs, "conflicts": [], "questions": [], "dropped": []}
    if change:
        change(fr)
    (folder / "requisitos" / "functional-requirements.json").write_text(json.dumps(fr, ensure_ascii=False),
                                                                        encoding="utf-8")


def stage(folder: Path) -> str:
    return json.loads((folder / "run-state.json").read_text(encoding="utf-8"))["stage"]


# --- the happy path is the M2 gate ----------------------------------------------------------


def test_the_whole_extraction_finds_every_expected_requirement_with_its_origin(acme, capsys):
    assert extract.main(["plan", "--max-chunks", "3"]) == 0
    assert len(batches(acme)) >= 2, "small batches, so the parallel path is exercised"
    for b in batches(acme):
        assert validate(ext_dir(acme) / f"batch-{b['batch']}.json") == []
    run_extractors(acme)
    assert extract.main(["check"]) == 0
    assert stage(acme) == "consolidate"
    fake_consolidator(acme)
    assert extract.main(["finalize"]) == 0
    assert stage(acme) == "design"
    assert validate(acme / "requisitos" / "functional-requirements.json") == []
    capsys.readouterr()
    assert extract.main(["score", "--expected", str(EXPECTED)]) == 0
    out = capsys.readouterr().out
    assert "Recall: 5/5" in out and "NOT FOUND" not in out


def test_batches_follow_the_limits(acme):
    assert extract.main(["plan", "--max-chunks", "2"]) == 0
    sizes = [len(b["chunks"]) for b in batches(acme)]
    assert max(sizes) <= 2
    ids = [c["id"] for b in batches(acme) for c in b["chunks"]]
    chunks = json.loads((acme / "requisitos" / "chunks.json").read_text(encoding="utf-8"))
    assert ids == [c["id"] for c in chunks["chunks"]], "every chunk once, in order"


# --- gates ---------------------------------------------------------------------------------


def test_plan_waits_for_the_anonymisation_review(acme, capsys):
    data = json.loads((acme / "requisitos" / "chunks.json").read_text(encoding="utf-8"))
    data["anonymization"].update(status="pending-review", by=None, on=None)
    (acme / "requisitos" / "chunks.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert extract.main(["plan"]) == 1
    assert "G2" in capsys.readouterr().err


def test_plan_does_not_overwrite_without_force(acme):
    assert extract.main(["plan"]) == 0
    run_extractors(acme)
    assert extract.main(["plan"]) == 1
    assert extract.main(["plan", "--force"]) == 0
    assert not list(ext_dir(acme).glob("*.result.json"))


def test_only_the_active_client_is_used(acme, tmp_path):
    client.main(["new", "beta"])
    client.main(["use", "beta"])
    assert extract.main(["plan"]) == 1  # beta is not authorised; acme is untouched
    assert not ext_dir(acme).exists()


# --- check catches a faulty extractor --------------------------------------------------------


def faulty(kind):
    def change(batch, result):
        if batch["batch"] != "01":
            return
        if kind == "foreign-source":
            result["requirements"].append({"id": "B01-099", "statement": "x", "actor": None, "category": "other",
                                           "priority": "unknown", "sources": ["C-0099"], "acceptance": []})
        elif kind == "dropped-chunk":
            result["skipped"] = result["skipped"][1:]
        elif kind == "invented-placeholder":
            result["requirements"].append({"id": "B01-098", "statement": "[PESSOA_9] aprova.", "actor": None,
                                           "category": "process", "priority": "unknown",
                                           "sources": [batch["chunks"][0]["id"]], "acceptance": []})
        elif kind == "wrong-prefix":
            result["requirements"].append({"id": "B07-001", "statement": "x", "actor": None, "category": "other",
                                           "priority": "unknown", "sources": [batch["chunks"][0]["id"]],
                                           "acceptance": []})
        elif kind == "bad-schema":
            result["requirements"].append({"id": "B01-097", "statement": "x"})
    return change


@pytest.mark.parametrize("kind,message", [
    ("foreign-source", "is not in this batch"),
    ("dropped-chunk", "neither a source nor skipped"),
    ("invented-placeholder", "placeholder [PESSOA_9]"),
    ("wrong-prefix", "start with B01-"),
    ("bad-schema", "required property"),
])
def test_check_catches_a_faulty_batch(acme, capsys, kind, message):
    assert extract.main(["plan", "--max-chunks", "3"]) == 0
    run_extractors(acme, faulty(kind))
    capsys.readouterr()
    assert extract.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "batch 01: FAIL" in out and message in out and "Redo batches: 01" in out


def test_check_reports_a_missing_result(acme, capsys):
    assert extract.main(["plan", "--max-chunks", "3"]) == 0
    run_extractors(acme)
    (ext_dir(acme) / "batch-02.result.json").unlink()
    capsys.readouterr()
    assert extract.main(["check"]) == 1
    assert "batch 02: FAIL" in capsys.readouterr().out


# --- finalize catches a faulty consolidator --------------------------------------------------


@pytest.fixture()
def extracted_ok(acme):
    assert extract.main(["plan", "--max-chunks", "3"]) == 0
    run_extractors(acme)
    assert extract.main(["check"]) == 0
    return acme


def lose_a_source(fr):
    fr["requirements"][0]["sources"] = fr["requirements"][0]["sources"][:1]


def forget_one(fr):
    fr["requirements"].pop()


def merge_twice(fr):
    fr["requirements"][1]["merged_from"].append(fr["requirements"][0]["merged_from"][0])


def invent_placeholder(fr):
    fr["requirements"][0]["statement"] += " [EMPRESA_7]"


def drop_unknown(fr):
    fr["dropped"].append({"id": "B09-001", "reason": "out-of-scope"})


@pytest.mark.parametrize("change,message", [
    (lose_a_source, "lost the sources"),
    (forget_one, "neither merged into a requirement nor dropped"),
    (merge_twice, "merged into"),
    (invent_placeholder, "placeholder [EMPRESA_7]"),
    (drop_unknown, "is not an extractor requirement"),
])
def test_finalize_catches_a_faulty_consolidation(extracted_ok, capsys, change, message):
    fake_consolidator(extracted_ok, change)
    capsys.readouterr()
    assert extract.main(["finalize"]) == 1
    assert message in capsys.readouterr().out
    assert stage(extracted_ok) == "consolidate"


def test_dropping_with_a_reason_is_accepted(extracted_ok):
    def drop_last(fr):
        last = fr["requirements"].pop()
        fr["dropped"].append({"id": last["merged_from"][0], "reason": "not-a-requirement", "note": "contexto"})
    fake_consolidator(extracted_ok, drop_last)
    assert extract.main(["finalize"]) == 0


def test_score_reports_what_is_missing(extracted_ok, capsys):
    fake_consolidator(extracted_ok, lambda fr: fr["requirements"].__setitem__(
        slice(None), [r for r in fr["requirements"] if "painel" not in r["statement"]]))
    capsys.readouterr()
    assert extract.main(["score", "--expected", str(EXPECTED)]) == 1
    out = capsys.readouterr().out
    assert "E3: not found" in out and "Recall: 4/5" in out
