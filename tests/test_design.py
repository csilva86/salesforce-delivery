"""M3: catalog, Org Assessment rules and the exact parts around the design agents (scripts/design.py).

Stand-in agents write what a correct or a faulty architect, decider or reviewer
would write; the script must accept the first and catch the second.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import design  # noqa: E402
import extract  # noqa: E402
from delivery import catalog, oa_rules  # noqa: E402
from delivery.contracts import trace, validate  # noqa: E402
from test_extract import acme, fake_consolidator, run_extractors  # noqa: E402,F401

EXPECTED = ROOT / "examples" / "avaliacao" / "desenho-esperado.json"


@pytest.fixture()
def finalized(acme):  # noqa: F811
    assert extract.main(["plan"]) == 0
    run_extractors(acme)
    assert extract.main(["check"]) == 0
    fake_consolidator(acme)
    assert extract.main(["finalize"]) == 0
    return acme


def d(folder: Path) -> Path:
    return folder / "requisitos" / "design"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def stage(folder: Path) -> str:
    return load(folder / "run-state.json")["stage"]


# --- stand-in agents ---------------------------------------------------------------------------


def item_for(req: dict) -> dict:
    s = req["statement"].lower()
    base = {"requirement_id": req["id"], "licenses": [], "limits": [], "needs_human_decision": False,
            "decided_by": "architect", "rationale": "Atende ao requisito com o recurso do catálogo."}
    if "máximo 3" in s:
        return {**base, "technical_requirement": "Antes de inserir um empréstimo, contar os ativos e recusar acima de 3.",
                "options": [{"feature": "platform.apex.trigger", "fit": "good", "pros": ["Em lote"], "cons": ["Código"]},
                            {"feature": "platform.flow.record-triggered", "fit": "partial", "pros": ["Sem código"],
                             "cons": ["Contagem frágil"]}],
                "choice": "platform.apex.trigger",
                "checks": [{"area": "objects-config", "what": "O objeto de empréstimo existe.", "how": "code",
                            "severity": "high", "rule": {"type": "objects_exist", "objects": ["Library_Loan__c"]},
                            "notes": "Nome de API proposto."}]}
    if "aviso" in s:
        return {**base, "technical_requirement": "Todo dia, enviar e-mail a quem devolve amanhã.",
                "options": [{"feature": "platform.flow.scheduled", "fit": "good", "pros": ["Sem código"], "cons": []},
                            {"feature": "platform.apex.async", "fit": "good", "pros": ["Volume"], "cons": ["Código"]}],
                "choice": None, "hard": {"reason": "tie", "note": "Volume desconhecido."},
                "checks": [{"area": "automations", "what": "Há um fluxo agendado de aviso.", "how": "judgement",
                            "severity": "medium"}]}
    if "painel" in s:
        return {**base, "technical_requirement": "Relatório de atrasos e painel para a coordenação.",
                "options": [{"feature": "platform.reports.dashboard", "fit": "good", "pros": ["Nativo"], "cons": []}],
                "choice": "platform.reports.dashboard", "checks": []}
    return {**base, "technical_requirement": "Permission set da equipe com criar e editar; demais só leitura.",
            "options": [{"feature": "platform.security.permission-set", "fit": "good", "pros": ["Por função"],
                         "cons": []}],
            "choice": "platform.security.permission-set",
            "checks": [{"area": "permissions", "what": "Library_Team dá Read, Create e Edit em livros.", "how": "code",
                        "severity": "high", "rule": {"type": "object_access", "permission_sets": ["Library_Team"],
                                                     "object": "Library_Book__c", "access": ["read", "create", "edit"]}}]}


def run_architects(folder: Path, change=None) -> None:
    for p in sorted(d(folder).glob("arch-[0-9][0-9].json")):
        batch = load(p)
        result = {"schema_version": 1, "batch": batch["batch"], "items": [item_for(r) for r in batch["requirements"]]}
        if change:
            change(batch, result)
            dump(p, batch)  # a change may widen the batch (a requirement that also concerns the UI)
        dump(p.with_name(f"arch-{batch['batch']}.result.json"), result)


def run_decider(folder: Path, change=None) -> None:
    data = load(d(folder) / "decide.json")
    result = {"schema_version": 1, "decisions": [
        {"requirement_id": i["requirement_id"], "choice": i["options"][0]["feature"],
         "rationale": "Volume diário pequeno: o fluxo agendado basta.", "needs_human_decision": False}
        for i in data["items"]]}
    if change:
        change(result)
    dump(d(folder) / "decide.result.json", result)


def run_reviewers(folder: Path, findings: set[str] = frozenset()) -> None:
    for p in sorted(d(folder).glob("review-[0-9][0-9].json")):
        batch = load(p)
        dump(p.with_name(f"review-{batch['batch']}.result.json"), {
            "schema_version": 1, "batch": batch["batch"], "reviews": [
                {"requirement_id": i["requirement_id"],
                 "status": "findings" if i["requirement_id"] in findings else "approved",
                 "findings": ["Falta o check de acesso só leitura."] if i["requirement_id"] in findings else []}
                for i in batch["items"]]})


# --- the happy path is the M3 gate ---------------------------------------------------------------


def test_the_whole_design_reaches_requirements_yaml(finalized, capsys):
    f = finalized
    assert design.main(["plan", "--max-requirements", "2"]) == 0
    assert len(list(d(f).glob("arch-[0-9][0-9].json"))) >= 2
    run_architects(f)
    for p in d(f).glob("arch-*.result.json"):
        assert validate(p) == []
    assert design.main(["check"]) == 0
    hard = load(d(f) / "decide.json")
    assert [i["requirement_id"] for i in hard["items"]] == ["FR-002"]
    assert {x["id"] for x in hard["catalog"]} == {"platform.flow.scheduled", "platform.apex.async"}
    run_decider(f)
    assert design.main(["merge"]) == 0
    sd = load(f / "requisitos" / "solution-design.json")
    assert sd["status"] == "draft" and sd["catalog_version"] == catalog.version()
    assert next(i for i in sd["items"] if i["requirement_id"] == "FR-002")["decided_by"] == "decider"
    run_reviewers(f)
    capsys.readouterr()
    assert design.main(["finalize"]) == 0
    out = capsys.readouterr().out
    assert "never reviewed" in out  # every catalog entry is unreviewed until Carlos checks its source
    assert stage(f) == "decision-design"

    assert design.main(["approve", "--by", "Consultor"]) == 0
    assert stage(f) == "assess"
    assert validate(f / "requisitos" / "solution-design.json") == []
    req = yaml.safe_load((f / "requisitos" / "requirements.yaml").read_text(encoding="utf-8"))
    assert validate(f / "requisitos" / "requirements.yaml") == []
    assert req["status"] == "approved" and req["approved_by"] == "Consultor"
    assert [r["id"] for r in req["rules"]] == ["BR-001", "BR-002", "BR-004", "BR-005"]
    access = next(r for r in req["rules"] if r["id"] == "BR-004")
    assert access["origin"] == ["FR-004"] and access["checks"][0]["id"] == "BR-004.1"
    assert trace(f) == []
    capsys.readouterr()
    assert design.main(["score", "--expected", str(EXPECTED)]) == 0
    assert "Choices: 4/4 accepted." in capsys.readouterr().out


def test_no_hard_items_means_no_decider(finalized):
    assert design.main(["plan"]) == 0

    def settle(batch, result):
        for i in result["items"]:
            if i.get("hard"):
                del i["hard"]
                i["choice"] = "platform.flow.scheduled"
    run_architects(finalized, settle)
    assert design.main(["check"]) == 0
    assert not (d(finalized) / "decide.json").exists()
    assert design.main(["merge"]) == 0


# --- check catches a faulty architect ---------------------------------------------------------------


def faulty(kind):
    def change(batch, result):
        item = result["items"][0]
        if kind == "not-in-catalog":
            item["options"].append({"feature": "platform.magic.wand", "fit": "good", "pros": [], "cons": []})
        elif kind == "not-offered":
            item["options"].append({"feature": "commerce.b2b-store", "fit": "poor", "pros": [], "cons": []})
        elif kind == "choice-outside":
            item["choice"] = "platform.flow.screen"
        elif kind == "legacy":
            batch["catalog"].append(catalog.by_id()["platform.legacy.visualforce"])
            item["options"] = [{"feature": "platform.legacy.visualforce", "fit": "partial", "pros": [], "cons": []}]
            item["choice"] = "platform.legacy.visualforce"
            for i in result["items"]:
                i["checks"] = []
        elif kind == "missing-item":
            result["items"].pop()
        elif kind == "bad-rule":
            item["checks"] = [{"area": "objects-config", "what": "x", "how": "code", "severity": "high",
                               "rule": {"type": "objects_exist_please", "objects": ["X"]}}]
        elif kind == "invented-placeholder":
            item["rationale"] = "Conforme [PESSOA_8]."
    return change


@pytest.mark.parametrize("kind,message", [
    ("not-in-catalog", "G8: platform.magic.wand is not in the catalog"),
    ("not-offered", "was not offered for this batch"),
    ("choice-outside", "is not one of its options"),
    ("legacy", "is legacy; a person decides"),
    ("missing-item", "no design item"),
    ("bad-rule", "unknown rule type"),
    ("invented-placeholder", "placeholder [PESSOA_8]"),
])
def test_check_catches_a_faulty_architect(finalized, capsys, kind, message):
    assert design.main(["plan"]) == 0
    run_architects(finalized, faulty(kind))
    capsys.readouterr()
    assert design.main(["check"]) == 1
    out = capsys.readouterr().out
    assert message in out and "Redo batches: 01" in out


def test_conflicts_and_open_questions_must_reach_a_decider_or_a_person(finalized, capsys):
    path = finalized / "requisitos" / "functional-requirements.json"
    fr = load(path)
    fr["conflicts"] = [{"id": "CF-01", "requirements": ["FR-001", "FR-004"], "description": "x"}]
    fr["questions"] = [{"id": "Q-01", "about": ["FR-003"], "question": "Qual período?", "answer": None}]
    dump(path, fr)
    assert design.main(["plan"]) == 0
    run_architects(finalized)
    capsys.readouterr()
    assert design.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "FR-001: it is in a conflict" in out and "FR-003: it has an open question" in out

    def flag(batch, result):
        for i in result["items"]:
            if i["requirement_id"] in ("FR-001", "FR-004"):
                i["hard"] = {"reason": "conflict"}
            if i["requirement_id"] == "FR-003":
                i["needs_human_decision"] = True
    run_architects(finalized, flag)
    assert design.main(["check"]) == 0
    assert {i["requirement_id"] for i in load(d(finalized) / "decide.json")["items"]} == {"FR-001", "FR-002", "FR-004"}


# --- merge catches a faulty decider ------------------------------------------------------------------


@pytest.fixture()
def checked(finalized):
    assert design.main(["plan"]) == 0
    run_architects(finalized)
    assert design.main(["check"]) == 0
    return finalized


def test_merge_waits_for_the_decider(checked, capsys):
    assert design.main(["merge"]) == 1
    assert "decide.result.json is missing" in capsys.readouterr().out


@pytest.mark.parametrize("change,message", [
    (lambda r: r["decisions"][0].update(choice="platform.flow.screen"), "not one of the options"),
    (lambda r: r["decisions"][0].update(choice=None), "needs_human_decision must be true"),
    (lambda r: r["decisions"].append({"requirement_id": "FR-001", "choice": None, "rationale": "x",
                                      "needs_human_decision": True}), "it was not flagged as hard"),
    (lambda r: r["decisions"].clear(), "minItems"),
])
def test_merge_catches_a_faulty_decider(checked, capsys, change, message):
    run_decider(checked, change)
    capsys.readouterr()
    assert design.main(["merge"]) == 1
    out = capsys.readouterr().out
    assert message in out or "should be non-empty" in out


def test_decider_may_leave_it_to_the_consultant(checked):
    run_decider(checked, lambda r: r["decisions"][0].update(choice=None, needs_human_decision=True))
    assert design.main(["merge"]) == 0
    run_reviewers(checked)
    assert design.main(["finalize"]) == 0
    assert design.main(["approve", "--by", "Consultor"]) == 1  # FR-002 has no choice yet
    sd_path = checked / "requisitos" / "solution-design.json"
    sd = load(sd_path)
    item = next(i for i in sd["items"] if i["requirement_id"] == "FR-002")
    item.update(choice="platform.flow.scheduled", decided_by="consultant")
    dump(sd_path, sd)
    assert design.main(["approve", "--by", "Consultor"]) == 0
    sd = load(sd_path)
    item = next(i for i in sd["items"] if i["requirement_id"] == "FR-002")
    assert item["needs_human_decision"] is False and sd["status"] == "approved"


# --- finalize and approve: the reviewer and decision 1 ----------------------------------------------


@pytest.fixture()
def merged(checked):
    run_decider(checked)
    assert design.main(["merge"]) == 0
    return checked


def test_findings_go_to_the_consultant(merged, capsys):
    run_reviewers(merged, findings={"FR-004"})
    capsys.readouterr()
    assert design.main(["finalize"]) == 1
    out = capsys.readouterr().out
    assert "1 with findings" in out and "FR-004: Falta o check" in out
    assert design.main(["approve", "--by", "Consultor"]) == 1
    sd_path = merged / "requisitos" / "solution-design.json"
    sd = load(sd_path)
    next(i for i in sd["items"] if i["requirement_id"] == "FR-004")["decided_by"] = "consultant"
    dump(sd_path, sd)
    assert design.main(["approve", "--by", "Consultor"]) == 0
    item = next(i for i in load(sd_path)["items"] if i["requirement_id"] == "FR-004")
    assert item["review"]["status"] == "approved"
    assert item["review"]["findings"][0].startswith("Decided by the consultant over:")


def test_a_missing_review_is_reported(merged, capsys):
    run_reviewers(merged)
    next(d(merged).glob("review-*.result.json")).unlink()
    capsys.readouterr()
    assert design.main(["finalize"]) == 1
    assert "missing result" in capsys.readouterr().out


def test_plan_needs_final_requirements(acme, capsys):  # noqa: F811
    assert design.main(["plan"]) == 1
    assert "not final" in capsys.readouterr().err


def test_plan_does_not_overwrite_without_force(merged):
    assert design.main(["plan"]) == 1
    assert design.main(["plan", "--force"]) == 0
    assert not list(d(merged).glob("*.result.json"))


# --- catalog and Org Assessment rules ---------------------------------------------------------------


def test_catalog_is_valid_and_covers_the_initial_scope():
    data = catalog.load()
    assert validate(ROOT / "catalog" / "features.yaml") == []
    clouds = {f["cloud"] for f in data["features"]}
    assert clouds == {"platform", "sales", "service", "experience", "commerce", "agentforce"}
    legacy = {f["id"] for f in data["features"] if f["legacy"]}
    assert legacy == {"platform.legacy.visualforce", "platform.legacy.aura"}
    for f in data["features"]:
        assert f["source"].startswith(("https://help.salesforce.com/", "https://developer.salesforce.com/"))


def test_example_design_uses_only_catalog_features():
    sd = load(ROOT / "examples" / "exemplo-biblioteca" / "requisitos" / "solution-design.json")
    used = {o["feature"] for i in sd["items"] for o in i["options"]}
    assert used <= set(catalog.by_id())


def test_stale_catalog_entries():
    assert catalog.stale({"platform.apex.trigger"}) == ["platform.apex.trigger"]  # never reviewed
    entry = catalog.by_id()["platform.apex.trigger"]
    entry["reviewed_on"] = "2026-06-01"
    try:
        assert catalog.stale({"platform.apex.trigger"}, today=date(2026, 12, 29)) == []
        assert catalog.stale({"platform.apex.trigger"}, today=date(2027, 7, 1)) == ["platform.apex.trigger"]
    finally:
        entry["reviewed_on"] = None


@pytest.mark.parametrize("rule,problem", [
    ({"type": "objects_exist", "objects": ["Case"]}, None),
    ({"type": "object_access", "permission_sets": ["X"], "object": "Case", "access": ["read"]}, None),
    ({"type": "objects_exist"}, "missing objects"),
    ({"type": "objects_exist", "objects": "Case"}, "non-empty list"),
    ({"type": "object_access", "permission_sets": ["X"], "object": "Case", "access": ["fly"]}, "access"),
    ({"type": "licenses_available", "licenses": ["Salesforce"], "min_available": 0}, "positive"),
    ({"type": "limit_usage_below", "limit": "DailyApiRequests", "max_percent": 170}, "between 0 and 100"),
    ({"type": "objects_exist", "objects": ["Case"], "extra": 1}, "unknown parameter extra"),
    ({"type": "magic"}, "unknown rule type"),
    ("objects_exist", "needs a type"),
])
def test_org_assessment_rules(rule, problem):
    found = oa_rules.problems(rule)
    if problem is None:
        assert found == []
    else:
        assert any(problem in p for p in found), found


def test_first_real_run_lessons_are_in_the_catalog_and_the_evaluation_set():
    """M3.3: a reminder can be a scheduled path of a record-triggered flow; working days with holidays need Apex."""
    flow = catalog.by_id()["platform.flow.record-triggered"]
    assert "scheduled paths" in flow["solves"] and "holidays" in flow["not_for"]
    hours = catalog.by_id()["platform.data.business-hours"]
    assert "BusinessHours" in hours["solves"] and "automation" in hours["serves"]
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    d2 = next(r for r in expected["requirements"] if r["id"] == "D2")
    assert "platform.flow.record-triggered" in d2["accepted_choices"]
