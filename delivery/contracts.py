"""Contracts between the engines: schema validation and traceability.

Every engine talks to the next through one file with a schema (schemas/v1).
`validate` checks one file against its schema; `trace` checks that the files
of one client's requisitos/ (and avaliacao/gaps.json) point at each other:
every requirement comes from a chunk, every design item from a requirement,
every Org Assessment rule from a requirement, and every gap from a rule.
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas" / "v1"

# Contract file name -> schema file name.
CONTRACTS = {
    "chunks.json": "chunks.schema.json",
    "functional-requirements.json": "functional-requirements.schema.json",
    "solution-design.json": "solution-design.schema.json",
    "requirements.yaml": "requirements.schema.json",
    "gaps.json": "gaps.schema.json",
    "run-state.json": "run-state.schema.json",
}

# Files inside one engine (requirements: extractor batches), validated the same way.
INTERNAL = {
    "extraction/batch-NN.json": "batch.schema.json",
    "extraction/batch-NN.result.json": "extracted-batch.schema.json",
    "design/arch-NN.result.json": "design-result.schema.json",
    "design/decide.result.json": "decide-result.schema.json",
    "design/review-NN.result.json": "review-result.schema.json",
    "catalog/features.yaml": "catalog.schema.json",
}


class ContractError(Exception):
    """A contract file is missing, unreadable or invalid."""


def load_schema(schema_name: str) -> dict:
    return json.loads((SCHEMA_DIR / schema_name).read_text(encoding="utf-8"))


def _dates_to_text(value: object) -> object:
    """YAML reads `approved_on: 2026-12-29` as a date; the contracts carry dates as text."""
    if isinstance(value, dict):
        return {k: _dates_to_text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_dates_to_text(v) for v in value]
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


def load_file(path: Path) -> object:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix in (".yaml", ".yml"):
        return _dates_to_text(yaml.safe_load(text))
    return json.loads(text)


BATCH = re.compile(r"^batch-\d{2}\.json$")
BATCH_RESULT = re.compile(r"^batch-\d{2}\.result\.json$")
PATTERNS = [
    (re.compile(r"^arch-\d{2}\.result\.json$"), "design-result.schema.json"),
    (re.compile(r"^decide\.result\.json$"), "decide-result.schema.json"),
    (re.compile(r"^review-\d{2}\.result\.json$"), "review-result.schema.json"),
    (re.compile(r"^features\.yaml$"), "catalog.schema.json"),
]


def schema_for(path: Path) -> str:
    name = Path(path).name
    if BATCH.match(name):
        return "batch.schema.json"
    if BATCH_RESULT.match(name):
        return "extracted-batch.schema.json"
    for rx, schema in PATTERNS:
        if rx.match(name):
            return schema
    if name not in CONTRACTS:
        raise ContractError(f"{name}: not a contract file ({', '.join(CONTRACTS)}).")
    return CONTRACTS[name]


def errors(data: object, schema_name: str) -> list[str]:
    validator = Draft202012Validator(load_schema(schema_name))
    out = []
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(root)"
        out.append(f"{where}: {err.message}")
    return out


def validate(path: Path) -> list[str]:
    path = Path(path)
    try:
        data = load_file(path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"cannot read: {exc}"]
    try:
        problems = errors(data, schema_for(path))
    except ContractError as exc:
        return [str(exc)]
    if not problems:
        problems = rules(path.name, data)
    return problems


def rules(name: str, data: dict) -> list[str]:
    """Checks a schema cannot express inside one file."""
    out = []
    if name == "solution-design.json":
        if data["status"] == "approved" and not (data["approved_by"] and data["approved_on"]):
            out.append("approved, but approved_by or approved_on is empty")
        for item in data["items"]:
            rid = item["requirement_id"]
            features = [o["feature"] for o in item["options"]]
            if item["choice"] is not None and item["choice"] not in features:
                out.append(f"{rid}: choice {item['choice']} is not one of its options")
            if item["choice"] is None and not item["needs_human_decision"]:
                out.append(f"{rid}: no choice, so needs_human_decision must be true")
            if data["status"] == "approved" and item["choice"] is None:
                out.append(f"{rid}: an approved design has a choice for every item")
            if data["status"] == "approved" and item["review"]["status"] != "approved":
                out.append(f"{rid}: an approved design has every item approved by the reviewer")
    if name == "requirements.yaml":
        if data["status"] == "approved" and not (data["approved_by"] and data["approved_on"]):
            out.append("approved, but approved_by or approved_on is empty")
        seen = set()
        for rule in data["rules"]:
            for check in rule["checks"]:
                if not check["id"].startswith(rule["id"] + "."):
                    out.append(f"{check['id']}: check ids start with their rule id ({rule['id']}.)")
                if check["id"] in seen:
                    out.append(f"{check['id']}: repeated check id")
                seen.add(check["id"])
    if name == "functional-requirements.json":
        ids = [r["id"] for r in data["requirements"]]
        if len(ids) != len(set(ids)):
            out.append("repeated requirement id")
    if name == "chunks.json":
        review = data.get("anonymization")
        if review and review["status"] == "approved":
            if not (review["by"] and review["on"]):
                out.append("anonymization approved, but by or on is empty")
            if review["candidates"]:
                out.append("anonymization approved with candidates left; each goes to termos.txt or ignorar.txt")
            if review.get("ocr_low_confidence") and not review.get("ocr_reviewed"):
                out.append("anonymization approved without reviewing the low-confidence OCR chunks")
        ids = [c["id"] for c in data["chunks"]]
        if len(ids) != len(set(ids)):
            out.append("repeated chunk id")
    return out


STAGES = ("chunks", "fr", "design", "yaml", "gaps")


def trace(client_dir: Path, upto: str = "gaps") -> list[str]:
    """Check the chain chunk -> requirement -> design -> rule -> gap in one client folder.

    `upto` stops the chain at one file: the extraction checks only chunks and requirements
    ("fr"), because a design written before new requirements is simply out of date, and
    /design replaces it."""
    client_dir = Path(client_dir)
    req = client_dir / "requisitos"
    files = {
        "chunks": req / "chunks.json",
        "fr": req / "functional-requirements.json",
        "design": req / "solution-design.json",
        "yaml": req / "requirements.yaml",
        "gaps": client_dir / "avaliacao" / "gaps.json",
    }
    files = {k: v for k, v in files.items() if STAGES.index(k) <= STAGES.index(upto)}
    out: list[str] = []
    present = {k: p for k, p in files.items() if p.exists()}
    for p in present.values():
        out += [f"{p.name}: {e}" for e in validate(p)]
    if out:
        return out
    data = {k: load_file(p) for k, p in present.items()}

    chunk_ids = {c["id"] for c in data["chunks"]["chunks"]} if "chunks" in data else None
    fr_ids = set()
    if "fr" in data:
        fr = data["fr"]
        fr_ids = {r["id"] for r in fr["requirements"]}
        if "chunks" in data and fr["document_id"] != data["chunks"]["document"]["id"]:
            out.append("functional-requirements.json: document_id differs from chunks.json")
        for r in fr["requirements"]:
            for c in r["sources"]:
                if chunk_ids is not None and c not in chunk_ids:
                    out.append(f"{r['id']}: source {c} is not in chunks.json")
        for cf in fr["conflicts"]:
            for rid in cf["requirements"]:
                if rid not in fr_ids:
                    out.append(f"{cf['id']}: {rid} is not a requirement")
        for q in fr["questions"]:
            for ref in q["about"]:
                known = fr_ids if ref.startswith("FR-") else (chunk_ids or set())
                if ref not in known and (ref.startswith("FR-") or chunk_ids is not None):
                    out.append(f"{q['id']}: {ref} is not known")
    if "design" in data:
        if "fr" not in data:
            out.append("solution-design.json exists without functional-requirements.json")
        design_ids = [i["requirement_id"] for i in data["design"]["items"]]
        for rid in design_ids:
            if rid not in fr_ids:
                out.append(f"solution-design.json: {rid} is not a requirement")
        for rid in sorted(fr_ids - set(design_ids)):
            out.append(f"solution-design.json: {rid} has no design item")
    rule_ids = set()
    if "yaml" in data:
        if "design" not in data or data["design"]["status"] != "approved":
            out.append("requirements.yaml is generated only from an approved design")
        for rule in data["yaml"]["rules"]:
            rule_ids.add(rule["id"])
            for rid in rule["origin"]:
                if rid not in fr_ids:
                    out.append(f"{rule['id']}: origin {rid} is not a requirement")
    if "gaps" in data:
        check_ids = {c["id"] for r in data.get("yaml", {"rules": []})["rules"] for c in r["checks"]}
        for gap in data["gaps"]["gaps"]:
            if gap["business_rule_id"] not in rule_ids:
                out.append(f"gaps.json: {gap['check_id']} points at unknown rule {gap['business_rule_id']}")
            elif gap["check_id"] not in check_ids:
                out.append(f"gaps.json: {gap['check_id']} is not a check of requirements.yaml")
    return out


def origin_of_gap(client_dir: Path, check_id: str) -> list[str]:
    """The chunk ids (sentences of the client's document) behind one gap."""
    req = Path(client_dir) / "requisitos"
    rules_ = load_file(req / "requirements.yaml")["rules"]
    frs = {r["id"]: r for r in load_file(req / "functional-requirements.json")["requirements"]}
    for rule in rules_:
        if any(c["id"] == check_id for c in rule["checks"]):
            return sorted({c for rid in rule["origin"] for c in frs[rid]["sources"]})
    raise ContractError(f"{check_id}: not a check of requirements.yaml")
