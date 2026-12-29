"""run-state.json of a client: stage, decisions and cost, always valid against its schema."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from delivery.contracts import ContractError, errors


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load(client_dir: Path) -> dict:
    return json.loads((Path(client_dir) / "run-state.json").read_text(encoding="utf-8-sig"))


def save(client_dir: Path, state: dict) -> None:
    state["updated_at"] = now()
    problems = errors(state, "run-state.schema.json")
    if problems:
        raise ContractError(f"run-state.json would be invalid: {problems}")
    (Path(client_dir) / "run-state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n",
                                                     encoding="utf-8")


def record(client_dir: Path, stage: str, agent: str, seconds: float, model: str = "none",
           input_tokens: int = 0, output_tokens: int = 0) -> None:
    state = load(client_dir)
    state["stage"] = stage
    state["cost"].append({"stage": stage, "agent": agent, "model": model, "input_tokens": input_tokens,
                          "output_tokens": output_tokens, "seconds": round(seconds, 3)})
    save(client_dir, state)


def set_stage(client_dir: Path, stage: str) -> None:
    state = load(client_dir)
    state["stage"] = stage
    save(client_dir, state)
