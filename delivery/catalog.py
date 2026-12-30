"""The Salesforce feature catalog (catalog/features.yaml): load, slice, age (G8)."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from delivery.contracts import ContractError, errors

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog" / "features.yaml"
STALE_DAYS = 365


@lru_cache(maxsize=2)
def load(path: str = str(CATALOG)) -> dict:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for f in data.get("features", []):
        if isinstance(f.get("reviewed_on"), date):
            f["reviewed_on"] = f["reviewed_on"].isoformat()
    problems = errors(data, "catalog.schema.json")
    if problems:
        raise ContractError(f"catalog/features.yaml is invalid: {problems[:3]}")
    ids = [f["id"] for f in data["features"]]
    if len(ids) != len(set(ids)):
        raise ContractError("catalog/features.yaml has repeated ids")
    return data


def by_id() -> dict[str, dict]:
    return {f["id"]: f for f in load()["features"]}


def version() -> str:
    return load()["catalog_version"]


def for_categories(categories: set[str]) -> list[dict]:
    """The slice of the catalog an architect needs for these requirement categories."""
    return [f for f in load()["features"] if set(f["serves"]) & categories]


def stale(ids: set[str], today: date | None = None) -> list[str]:
    """Features never reviewed, or reviewed more than a year ago."""
    today = today or date.today()
    out = []
    for fid in sorted(ids):
        f = by_id().get(fid)
        if f is None:
            continue
        reviewed = f["reviewed_on"]
        if reviewed is None or (today - date.fromisoformat(reviewed)).days > STALE_DAYS:
            out.append(fid)
    return out
