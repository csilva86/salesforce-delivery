"""M3.1: the consultant's answers reach the requirements (reconsolidation) and the design."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import design  # noqa: E402
import extract  # noqa: E402
from test_extract import acme, fake_consolidator, run_extractors  # noqa: E402,F401


def fr_path(folder: Path) -> Path:
    return folder / "requisitos" / "functional-requirements.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def with_questions(fr: dict) -> None:
    fr["questions"] = [
        {"id": "Q-01", "about": ["FR-002"], "question": "Qual é o prazo do empréstimo?", "answer": None},
        {"id": "Q-02", "about": ["C-0004"], "question": "A administração de acessos pela TI é requisito?",
         "answer": None},
    ]


@pytest.fixture()
def final(acme):  # noqa: F811
    assert extract.main(["plan"]) == 0
    run_extractors(acme)
    assert extract.main(["check"]) == 0
    fake_consolidator(acme, with_questions)
    assert extract.main(["finalize"]) == 0
    return acme


def answer(folder: Path, **answers: str) -> None:
    fr = load(fr_path(folder))
    for q in fr["questions"]:
        if q["id"].replace("-", "") in answers:
            q["answer"] = answers[q["id"].replace("-", "")]
    dump(fr_path(folder), fr)


def fake_reconsolidator(folder: Path, change=None) -> None:
    fr = load(fr_path(folder))
    chunks = load(folder / "requisitos" / "chunks.json")["chunks"]
    c4 = next(c["id"] for c in chunks if "equipe da biblioteca cria" in c["text"])
    fr2 = next(r for r in fr["requirements"] if "aviso" in r["statement"])
    fr2["acceptance"] = ["O aviso sai um dia antes do fim do prazo de 10 dias úteis."]
    fr2["from_answers"] = ["Q-01"]
    new_id = f"FR-{len(fr['requirements']) + 1:03d}"
    fr["requirements"].append({"id": new_id, "statement": "A TI concede e retira o acesso de edição dos livros.",
                               "actor": "TI", "category": "security", "priority": "must", "sources": [c4],
                               "acceptance": [], "from_answers": ["Q-02"]})
    for q in fr["questions"]:
        q["applied_to"] = {"Q-01": [fr2["id"]], "Q-02": [new_id]}[q["id"]]
    if change:
        change(fr)
    dump(fr_path(folder), fr)


def test_answers_flow_into_the_requirements_and_the_design(final, capsys):
    answer(final, Q01="10 dias úteis.", Q02="Sim: a TI concede e retira o acesso de edição.")
    capsys.readouterr()
    assert extract.main(["status"]) == 0
    assert "Answered questions not applied yet: Q-01, Q-02" in capsys.readouterr().out
    assert extract.main(["finalize"]) == 1
    assert design.main(["plan"]) == 1, "the design waits until the answers reach the requirements"

    assert extract.main(["reconsolidate"]) == 0
    assert (final / "requisitos" / "extraction" / "functional-requirements.previous.json").exists()
    fake_reconsolidator(final)
    capsys.readouterr()
    assert extract.main(["finalize"]) == 0
    out = capsys.readouterr().out
    assert "from the consultant's answers" in out and "FR-006" in out

    assert design.main(["plan"]) == 0
    batch = load(final / "requisitos" / "design" / "arch-01.json")
    answered = {q["id"]: q["answer"] for q in batch["answered_questions"]}
    assert answered == {"Q-01": "10 dias úteis.", "Q-02": "Sim: a TI concede e retira o acesso de edição."}
    assert "FR-006" in [r["id"] for r in batch["requirements"]]


@pytest.mark.parametrize("text", ["Falar com mariana.teixeira@pinheiroalto.example.",
                                  "Quem decide é Mariana Teixeira.", "Ligar para (16) 99876-5432."])
def test_answers_with_client_data_are_refused(final, capsys, text):
    answer(final, Q01=text)
    capsys.readouterr()
    assert extract.main(["reconsolidate"]) == 1
    err = capsys.readouterr().err
    assert "G2: the answer to Q-01" in err
    assert "Mariana" not in err and "99876" not in err, "the finding never repeats the client's data"


def test_answers_with_placeholders_are_accepted(final):
    answer(final, Q01="Quem decide é [PESSOA_1]; prazo de 10 dias úteis.")
    assert extract.main(["reconsolidate"]) == 0


def test_nothing_to_reconsolidate(final, capsys):
    assert extract.main(["reconsolidate"]) == 1
    assert "Nothing to reconsolidate" in capsys.readouterr().err


@pytest.fixture()
def reconsolidating(final):
    answer(final, Q01="10 dias úteis.", Q02="Sim.")
    assert extract.main(["reconsolidate"]) == 0
    return final


def change_answer(fr):
    fr["questions"][0]["answer"] = "15 dias."


def drop_requirement(fr):
    fr["requirements"] = [r for r in fr["requirements"] if r["id"] != "FR-001"]


def unanswered_source(fr):
    fr["requirements"][-1]["from_answers"] = ["Q-09"]


def wrong_sources(fr):
    fr["requirements"][-1]["sources"] = ["C-0001"]


def unknown_target(fr):
    fr["questions"][1]["applied_to"] = ["FR-099"]


def not_applied(fr):
    del fr["questions"][1]["applied_to"]


def nowhere(fr):
    del fr["requirements"][-1]["from_answers"]


@pytest.mark.parametrize("change,message", [
    (change_answer, "the consultant's answer was changed"),
    (drop_requirement, "FR-001 disappeared"),
    (unanswered_source, "Q-09 is not an answered question"),
    (wrong_sources, "are not what Q-02 was about"),
    (unknown_target, "applied_to FR-099 is not a requirement"),
    (not_applied, "Q-02 was answered but not applied yet"),
    (nowhere, "comes from no extractor item"),
])
def test_finalize_catches_a_faulty_reconsolidation(reconsolidating, capsys, change, message):
    fake_reconsolidator(reconsolidating, change)
    capsys.readouterr()
    assert extract.main(["finalize"]) == 1
    assert message in capsys.readouterr().out


def test_status_walks_the_steps(acme, capsys):  # noqa: F811
    assert extract.main(["status"]) == 0
    assert "Next: extraction" in capsys.readouterr().out
    assert extract.main(["plan"]) == 0
    assert extract.main(["status"]) == 0
    assert "Next: extractors for batches 01" in capsys.readouterr().out
    run_extractors(acme)
    fake_consolidator(acme)
    assert extract.main(["status"]) == 0
    assert "Requirements are final." in capsys.readouterr().out


def test_a_design_written_before_new_requirements_does_not_block_the_extraction(reconsolidating, capsys):
    """The first real M3.1 run: /design had run before the answers created a new requirement."""
    import test_design

    before = load(reconsolidating / "requisitos" / "extraction" / "functional-requirements.previous.json")
    # A draft design for the requirements as they were, as the earlier /design left it.
    old = {"schema_version": 1, "document_id": "DOC-01", "catalog_version": "x", "status": "draft",
           "approved_by": None, "approved_on": None,
           "items": [{**test_design.item_for(r), "review": {"status": "pending", "findings": []}}
                     for r in before["requirements"]]}
    dump(reconsolidating / "requisitos" / "solution-design.json", old)

    fake_reconsolidator(reconsolidating)
    capsys.readouterr()
    assert extract.main(["finalize"]) == 0, capsys.readouterr().out

    capsys.readouterr()
    assert design.main(["approve", "--by", "Consultor"]) == 1
    err = capsys.readouterr().err
    assert "The design is out of date" in err and "no item for FR-006" in err
    assert not (reconsolidating / "requisitos" / "requirements.yaml").exists()
    assert design.main(["plan", "--force"]) == 0
