"""Schemas v1, the fictitious example, and the traceability chain."""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from delivery.contracts import CONTRACTS, INTERNAL, SCHEMA_DIR, errors, origin_of_gap, rules, trace, validate  # noqa: E402

EXAMPLE = ROOT / "examples" / "exemplo-biblioteca"


def example_files():
    return sorted(p for p in EXAMPLE.rglob("*") if p.name in CONTRACTS)


def test_every_contract_has_a_valid_schema():
    names = {p.name for p in SCHEMA_DIR.glob("*.schema.json")}
    assert names == set(CONTRACTS.values()) | set(INTERNAL.values())
    for name in names:
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$id"].endswith("/schemas/v1/" + name)


def test_the_example_covers_every_contract():
    assert {p.name for p in example_files()} == set(CONTRACTS)


@pytest.mark.parametrize("path", example_files(), ids=lambda p: p.name)
def test_example_files_are_valid(path):
    assert validate(path) == []


def test_example_chain_is_traceable():
    assert trace(EXAMPLE) == []


def test_a_gap_points_back_to_the_clients_sentence():
    assert origin_of_gap(EXAMPLE, "BR-01.2") == ["C-0004"]
    chunks = json.loads((EXAMPLE / "requisitos" / "chunks.json").read_text(encoding="utf-8"))
    sentence = next(c["text"] for c in chunks["chunks"] if c["id"] == "C-0004")
    assert "equipe da biblioteca" in sentence


@pytest.fixture()
def copy_example(tmp_path):
    dst = tmp_path / "client"
    shutil.copytree(EXAMPLE, dst)
    return dst


def edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_requirement_without_known_chunk_breaks_the_chain(copy_example):
    edit_json(copy_example / "requisitos" / "functional-requirements.json",
              lambda d: d["requirements"][0].update(sources=["C-9999"]))
    assert any("C-9999" in p for p in trace(copy_example))


def test_requirement_without_design_item_breaks_the_chain(copy_example):
    edit_json(copy_example / "requisitos" / "solution-design.json", lambda d: d["items"].pop())
    assert any("FR-004 has no design item" in p for p in trace(copy_example))


def test_rule_with_unknown_origin_breaks_the_chain(copy_example):
    path = copy_example / "requisitos" / "requirements.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["rules"][0]["origin"] = ["FR-404"]
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    assert any("FR-404" in p for p in trace(copy_example))


def test_gap_with_unknown_rule_breaks_the_chain(copy_example):
    edit_json(copy_example / "avaliacao" / "gaps.json", lambda d: d["gaps"][0].update(business_rule_id="BR-77"))
    assert any("BR-77" in p for p in trace(copy_example))


def test_yaml_needs_an_approved_design(copy_example):
    edit_json(copy_example / "requisitos" / "solution-design.json",
              lambda d: d.update(status="draft", approved_by=None, approved_on=None))
    assert any("approved design" in p for p in trace(copy_example))


def design():
    return json.loads((EXAMPLE / "requisitos" / "solution-design.json").read_text(encoding="utf-8"))


def test_choice_must_be_one_of_the_options():
    d = design()
    d["items"][0]["choice"] = "platform.magic.feature"
    assert any("not one of its options" in p for p in rules("solution-design.json", d))


def test_open_item_needs_a_person():
    d = design()
    d["status"] = "draft"
    d["items"][0]["choice"] = None
    d["items"][0]["needs_human_decision"] = False
    assert any("needs_human_decision" in p for p in rules("solution-design.json", d))


def test_approved_design_needs_approver_and_reviewed_items():
    d = design()
    d["approved_by"] = None
    d["items"][1]["review"] = {"status": "findings", "findings": ["x"]}
    found = rules("solution-design.json", d)
    assert any("approved_by" in p for p in found)
    assert any("approved by the reviewer" in p for p in found)


def test_chunks_must_be_anonymised():
    data = json.loads((EXAMPLE / "requisitos" / "chunks.json").read_text(encoding="utf-8"))
    bad = copy.deepcopy(data)
    bad["anonymized"] = False
    assert errors(bad, "chunks.schema.json")


def test_unknown_fields_are_refused():
    data = json.loads((EXAMPLE / "run-state.json").read_text(encoding="utf-8"))
    data["notes"] = "free text could carry client data"
    assert errors(data, "run-state.schema.json")


def test_code_checks_need_a_rule():
    data = yaml.safe_load((EXAMPLE / "requisitos" / "requirements.yaml").read_text(encoding="utf-8"))
    data["approved_on"] = str(data["approved_on"])
    del data["rules"][0]["checks"][0]["rule"]
    assert errors(data, "requirements.schema.json")


def test_unquoted_yaml_dates_are_accepted(copy_example):
    path = copy_example / "requisitos" / "requirements.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace('"2026-12-29"', "2026-12-29"), encoding="utf-8")
    assert validate(path) == []


def test_gaps_schema_matches_org_assessment_output_shape():
    """Keys written by Org Assessment's checks/report.py gaps() (pinned here until M4 tests it there)."""
    schema = json.loads((SCHEMA_DIR / "gaps.schema.json").read_text(encoding="utf-8"))
    assert set(schema["properties"]) == {"project", "snapshot", "requirements", "generated_at", "not_assessed", "gaps"}
    item = schema["properties"]["gaps"]["items"]["properties"]
    assert set(item) == {"check_id", "business_rule_id", "business_rule", "area", "severity", "status", "what",
                         "rule", "summary", "recommendation", "evidence"}
