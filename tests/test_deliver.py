"""M4.3: one client from the approved design to the delivered report (scripts/deliver.py, scripts/engines.py).

The engines run elsewhere; these tests write what they write (Org Assessment's gaps.json, the
pipeline's construction repository) and walk the four decision points.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import client  # noqa: E402
import deliver  # noqa: E402
import design  # noqa: E402
import engines  # noqa: E402
import restore as restore_script  # noqa: E402
from delivery.contracts import errors, trace  # noqa: E402
from test_design import finalized, run_architects, run_decider, run_reviewers  # noqa: E402,F401
from test_extract import acme  # noqa: E402,F401


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def stage(folder: Path) -> str:
    return load(folder / "run-state.json")["stage"]


@pytest.fixture()
def approved(finalized):  # noqa: F811
    assert design.main(["plan"]) == 0
    run_architects(finalized)
    assert design.main(["check"]) == 0
    run_decider(finalized)
    assert design.main(["merge"]) == 0
    run_reviewers(finalized)
    assert design.main(["finalize"]) == 0
    assert design.main(["approve", "--by", "Consultor"]) == 0
    return finalized


def assessment(folder: Path, ts: str, failing: set[str], when: str) -> Path:
    """A gaps.json as Org Assessment v1.0.0 writes it, for the checks in `failing`."""
    rules = yaml.safe_load((folder / "requisitos" / "requirements.yaml").read_text(encoding="utf-8"))["rules"]
    gaps = [{"check_id": c["id"], "business_rule_id": r["id"], "business_rule": r["business_rule"],
             "area": c["area"], "severity": c["severity"], "status": "not_met", "what": c["what"],
             "rule": c.get("rule"), "summary": "Library_Team does not exist.", "recommendation": "Create it.",
             "evidence": []}
            for r in rules for c in r["checks"] if c["id"] in failing]
    out = folder / "avaliacao" / "reports" / "acme-uat" / ts / "gaps.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    data = {"project": folder.name, "snapshot": f"avaliacao/snapshots/acme-uat/{ts}", "requirements":
            "requisitos/requirements.yaml", "generated_at": when, "not_assessed": [], "gaps": gaps}
    assert errors(data, "gaps.schema.json") == []
    out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return out


def construction(folder: Path, tag: str = "v1.0.0") -> None:
    c = folder / "construcao"
    for rel in ("scripts/check_org.py", ".claude/hooks/guard_client.py", "contracts/gaps.schema.json"):
        (c / rel).parent.mkdir(parents=True, exist_ok=True)
        (c / rel).write_text("x", encoding="utf-8")
    (c / "pipeline.config.json").write_text(json.dumps({"devOrgAlias": "acme-uat", "extraOrgAliases": [], "engine": {
        "repo": "https://github.com/csilva86/salesforce-dev-pipeline", "tag": tag, "commit": "abc1234"}}),
        encoding="utf-8")


def reporter(folder: Path) -> None:
    data = load(folder / "requisitos" / "report-input.json")
    rows = "\n".join(f"| {r['id']} | {r['statement']} | {'entregue' if r['closed_in_this_delivery'] else 'desenhado'} |"
                     for r in data["requirements"])
    gaps = "\n".join(f"| {g['check_id']} | {g['before']} → {g['after']} |" for g in data["gaps"])
    text = ("# Relatório de entrega\n\nA [EMPRESA_1] recebeu a solução desenhada para a biblioteca. "
            "A org foi avaliada antes e depois da construção, por código e sem nenhuma alteração, e cada "
            "resultado tem evidência nos relatórios de avaliação guardados pelo consultor. "
            "Este relatório resume o que foi pedido, como o Salesforce atende e o que foi comprovado.\n\n"
            f"| Requisito | Necessidade | Estado |\n| --- | --- | --- |\n{rows}\n\n"
            f"| Lacuna | Antes → depois |\n| --- | --- |\n{gaps}\n\nNada mais em aberto.\n")
    (folder / "requisitos" / "relatorio-cliente.md").write_text(text, encoding="utf-8")


def status(capsys) -> str:
    capsys.readouterr()
    assert deliver.main(["status"]) == 0
    return capsys.readouterr().out


def test_the_whole_delivery_walks_the_four_decision_points(approved, capsys):
    f = approved
    assert "Stage: org" in status(capsys)
    assert client.main(["org", "acme-uat"]) == 0
    out = status(capsys)
    assert "Stage: assessment" in out and "/run-assessment" in out and "acme-uat" in out

    assessment(f, "2026-12-31_1000", {"BR-004.1", "BR-001.1"}, "2026-12-31T10:00:00-03:00")
    out = status(capsys)
    assert "Stage: decision 2" in out and "BR-004.1 (high, not_met)" in out

    assert deliver.main(["choose", "BR-099.1", "--by", "Consultor"]) == 1
    assert deliver.main(["choose", "BR-004.1", "--by", "Consultor"]) == 0
    assert stage(f) == "build" and (f / "avaliacao" / "gaps.json").exists() and trace(f) == []
    assert load(f / "run-state.json")["decisions"]["gaps"]["selected"] == ["BR-004.1"]
    assert "Stage: construction repository" in status(capsys)

    construction(f)
    out = status(capsys)
    assert "Stage: construction" in out and "/develop" in out
    assert deliver.main(["deployed", "--by", "Consultor"]) == 0
    assert stage(f) == "close"

    assert deliver.main(["close"]) == 1  # no assessment after the deploy yet
    assessment(f, "2026-12-31_1500", {"BR-001.1"}, "2026-12-31T15:00:00-03:00")
    capsys.readouterr()
    assert deliver.main(["close"]) == 0
    assert "OK  BR-004.1: not_met -> met" in capsys.readouterr().out
    closure = load(f / "requisitos" / "closure.json")
    assert closure["all_closed"] and closure["other_gaps"] == ["BR-001.1"]
    report_input = load(f / "requisitos" / "report-input.json")
    assert [r["id"] for r in report_input["requirements"] if r["closed_in_this_delivery"]] == ["FR-004"]
    assert stage(f) == "decision-closure"

    assert "Stage: client report" in status(capsys)
    assert deliver.main(["report-check"]) == 1
    reporter(f)
    assert deliver.main(["report-check"]) == 0
    assert "Stage: decision 4" in status(capsys)
    assert deliver.main(["send", "--by", "Consultor"]) == 1  # names not restored yet
    assert restore_script.main(["acme", "relatorio-cliente.md"]) == 0
    restored = (f / "entrega" / "relatorio-cliente.md").read_text(encoding="utf-8")
    assert "[EMPRESA_1]" not in restored
    assert deliver.main(["send", "--by", "Consultor"]) == 0
    assert stage(f) == "done" and "Stage: done" in status(capsys)


@pytest.fixture()
def building(approved):
    client.main(["org", "acme-uat"])
    assessment(approved, "2026-12-31_1000", {"BR-004.1"}, "2026-12-31T10:00:00-03:00")
    assert deliver.main(["choose", "BR-004.1", "--by", "Consultor"]) == 0
    construction(approved)
    assert deliver.main(["deployed", "--by", "Consultor"]) == 0
    return approved


def test_a_gap_still_open_stops_the_closing(building, capsys):
    assessment(building, "2026-12-31_1500", {"BR-004.1"}, "2026-12-31T15:00:00-03:00")
    capsys.readouterr()
    assert deliver.main(["close"]) == 1
    out = capsys.readouterr().out
    assert "OPEN  BR-004.1: not_met -> still open" in out
    assert stage(building) == "close" and not (building / "requisitos" / "report-input.json").exists()


def test_an_older_assessment_never_counts_as_the_proof(building, capsys):
    assessment(building, "2026-12-30_0900", set(), "2026-12-30T09:00:00-03:00")
    assert deliver.main(["close"]) == 1


def test_a_report_with_an_invented_name_or_a_missing_requirement_is_refused(building, capsys):
    assessment(building, "2026-12-31_1500", set(), "2026-12-31T15:00:00-03:00")
    assert deliver.main(["close"]) == 0
    reporter(building)
    path = building / "requisitos" / "relatorio-cliente.md"
    path.write_text(path.read_text(encoding="utf-8").replace("| FR-003 |", "| — |") + "\n[PESSOA_9] aprovou.\n",
                    encoding="utf-8")
    capsys.readouterr()
    assert deliver.main(["report-check"]) == 1
    out = capsys.readouterr().out
    assert "FR-003 is not in the report" in out and "placeholder [PESSOA_9]" in out


def test_decisions_follow_their_order(approved, capsys):
    client.main(["org", "acme-uat"])
    assert deliver.main(["deployed", "--by", "Consultor"]) == 1
    assert deliver.main(["choose", "BR-004.1", "--by", "Consultor"]) == 1  # no assessment yet
    capsys.readouterr()
    assert deliver.main(["send", "--by", "Consultor"]) == 1
    assert "not at decision-closure" in capsys.readouterr().err


def test_a_gaps_file_off_the_contract_is_refused(approved, capsys):
    client.main(["org", "acme-uat"])
    bad = approved / "avaliacao" / "reports" / "acme-uat" / "x" / "gaps.json"
    bad.parent.mkdir(parents=True)
    bad.write_text(json.dumps({"gaps": []}), encoding="utf-8")
    capsys.readouterr()
    assert deliver.main(["status"]) == 1
    assert "does not follow the gaps contract" in capsys.readouterr().err


# --- engines pinned by tag -------------------------------------------------------------------


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture()
def oa_checkout(tmp_path):
    root = tmp_path / "Motores" / "org-assessment"
    root.mkdir(parents=True)
    for rel in ("collect/gate.py", ".claude/hooks/guard_client.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x", encoding="utf-8")
    (root / "contracts").mkdir()
    (root / "contracts" / "gaps.schema.json").write_bytes(
        (ROOT / "schemas" / "v1" / "gaps.schema.json").read_bytes().replace(b"\n", b"\r\n"))  # Windows checkout
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    git(root, "config", "core.autocrlf", "false")
    git(root, "remote", "add", "origin", "https://github.com/csilva86/org-assessment.git")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "v1")
    git(root, "tag", "v1.0.0")
    return root


def test_engines_at_their_tags(approved, oa_checkout, capsys):
    capsys.readouterr()
    assert engines.main(["check"]) == 1
    assert "no checkout set" in capsys.readouterr().out
    assert engines.main(["set", "org-assessment", str(oa_checkout)]) == 0
    capsys.readouterr()
    assert engines.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "org-assessment v1.0.0: OK" in out and "not created yet" in out

    construction(approved, tag="v0.9.0")
    capsys.readouterr()
    assert engines.main(["check"]) == 1
    assert "made from the pipeline v0.9.0" in capsys.readouterr().out
    construction(approved)
    assert engines.main(["check"]) == 0


@pytest.mark.parametrize("change,message", [
    (lambda r: git(r, "commit", "-q", "--allow-empty", "-m", "after"), "is not at v1.0.0"),
    (lambda r: (r / "collect" / "gate.py").write_text("changed", encoding="utf-8"), "local changes"),
    (lambda r: git(r, "remote", "set-url", "origin", "https://github.com/someone/fork"), "expected"),
])
def test_engine_checks_catch_drift(approved, oa_checkout, capsys, change, message):
    engines.main(["set", "org-assessment", str(oa_checkout)])
    change(oa_checkout)
    capsys.readouterr()
    assert engines.main(["check"]) == 1
    assert message in capsys.readouterr().out


def test_a_different_gaps_contract_is_caught(approved, oa_checkout, capsys):
    (oa_checkout / "contracts" / "gaps.schema.json").write_text("{}", encoding="utf-8")
    git(oa_checkout, "commit", "-q", "-am", "drift")
    git(oa_checkout, "tag", "-f", "v1.0.0")
    engines.main(["set", "org-assessment", str(oa_checkout)])
    capsys.readouterr()
    assert engines.main(["check"]) == 1
    assert "differs from the product's" in capsys.readouterr().out
