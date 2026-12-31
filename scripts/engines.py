#!/usr/bin/env python3
"""The engines, pinned by tag (M4): Org Assessment and the Salesforce Dev Pipeline.

    python scripts/engines.py set org-assessment <folder>     # human only: where its checkout is
    python scripts/engines.py check                           # every engine at its tag

Each engine runs in its own repository, with its own agents and hooks (G5): a package would
not carry them. delivery.config.json declares the tag of each engine; this script checks:

org-assessment
    The folder set with `set` is a git checkout of the declared repository, at exactly the
    declared tag, with no local changes, with the files the product relies on, and with a
    gaps contract identical to the product's (schemas/v1/gaps.schema.json).
salesforce-dev-pipeline
    The active client's construction repository (<client>/construcao, made with the pipeline's
    `client_repo.py init`) says in its pipeline.config.json that it came from the declared tag,
    and has the files the product relies on. Before decision 2 it may not exist yet.

Exit codes: 0 ok, 1 something is off (listed), 2 setup error.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402

CONFIG = ROOT / "delivery.config.json"
PRODUCT_GAPS_SCHEMA = ROOT / "schemas" / "v1" / "gaps.schema.json"
NAMES = ("org-assessment", "salesforce-dev-pipeline")


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))["engines"]


def git(folder: Path, *args: str) -> tuple[int, str]:
    res = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    return res.returncode, (res.stdout or res.stderr).strip()


def same_text(a: Path, b: Path) -> bool:
    """Byte for byte, except line endings (git on Windows checks files out with CRLF)."""
    return a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def check_assessment(folder: Path | None, spec: dict) -> list[str]:
    if folder is None:
        return ["no checkout set: clone it at its tag and run "
                f"`python scripts/engines.py set org-assessment <folder>` (git clone --branch {spec['tag']} {spec['repo']})"]
    if not (folder / ".git").exists():
        return [f"{folder} is not a git checkout"]
    out = []
    code, url = git(folder, "remote", "get-url", "origin")
    if code != 0 or url.rstrip("/").removesuffix(".git").casefold() != spec["repo"].casefold():
        out.append(f"origin is {url or 'missing'}, expected {spec['repo']}")
    code, tag = git(folder, "describe", "--exact-match", "--tags", "HEAD")
    if code != 0 or tag != spec["tag"]:
        out.append(f"HEAD is not at {spec['tag']} ({tag if code == 0 else 'no tag'}): "
                   f"run `git fetch --tags` and `git checkout {spec['tag']}` there")
    code, dirty = git(folder, "status", "--porcelain")
    if code == 0 and dirty:
        out.append("the checkout has local changes; an engine runs exactly as tagged")
    for rel in spec.get("needs", []):
        if not (folder / rel).exists():
            out.append(f"missing {rel} (older than the product expects?)")
    theirs = folder / "contracts" / "gaps.schema.json"
    if theirs.exists() and not same_text(theirs, PRODUCT_GAPS_SCHEMA):
        out.append("contracts/gaps.schema.json differs from the product's schemas/v1/gaps.schema.json")
    return out


def check_pipeline(construction: Path | None, spec: dict) -> tuple[list[str], str]:
    if construction is None or not (construction / "pipeline.config.json").exists():
        return [], "not created yet (made at decision 2 with the pipeline's client_repo.py init)"
    cfg = json.loads((construction / "pipeline.config.json").read_text(encoding="utf-8"))
    engine = cfg.get("engine") or {}
    out = []
    if engine.get("repo", "").casefold() != spec["repo"].casefold():
        out.append(f"pipeline.config.json says the engine is {engine.get('repo') or 'unknown'}")
    if engine.get("tag") != spec["tag"]:
        out.append(f"made from the pipeline {engine.get('tag') or '(no tag)'}, the product expects {spec['tag']}")
    for rel in spec.get("needs", []):
        if not (construction / rel).exists():
            out.append(f"missing {rel}")
    return out, f"{construction} (from {engine.get('tag')}, org {cfg.get('devOrgAlias')})"


def assessment_folder() -> Path | None:
    value = (client.read_config().get("engines") or {}).get("org-assessment")
    return Path(value) if value else None


def construction_folder() -> Path | None:
    cfg = client.read_config()
    if not (cfg.get("workspaceRoot") and cfg.get("activeClient")):
        return None
    return Path(cfg["workspaceRoot"]) / cfg["activeClient"] / "construcao"


def cmd_check() -> tuple[bool, str]:
    specs = config()
    lines, ok = [], True
    oa = assessment_folder()
    problems = check_assessment(oa, specs["org-assessment"])
    lines.append(f"org-assessment {specs['org-assessment']['tag']}: " + ("OK" if not problems else "NOT READY")
                 + (f" ({oa})" if oa else ""))
    lines += [f"  - {p}" for p in problems]
    ok &= not problems
    problems, where = check_pipeline(construction_folder(), specs["salesforce-dev-pipeline"])
    lines.append(f"salesforce-dev-pipeline {specs['salesforce-dev-pipeline']['tag']}: "
                 + ("OK" if not problems else "NOT READY") + f" — {where}")
    lines += [f"  - {p}" for p in problems]
    ok &= not problems
    return ok, "\n".join(lines)


def cmd_set(name: str, folder: str) -> str:
    if name != "org-assessment":
        raise client.ClientError("only org-assessment has a checkout to set; the pipeline lives in each client's "
                                 "construction repository")
    path = Path(folder).expanduser().resolve()
    if not path.is_dir():
        raise client.ClientError(f"{path} is not a folder")
    cfg = client.read_config()
    cfg.setdefault("engines", {})[name] = str(path)
    client.write_config(cfg)
    problems = check_assessment(path, config()[name])
    return f"org-assessment: {path}" + ("" if not problems else "\n  - " + "\n  - ".join(problems))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set")
    s.add_argument("name", choices=NAMES)
    s.add_argument("folder")
    sub.add_parser("check")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "set":
            print(cmd_set(args.name, args.folder))
            return 0
        ok, msg = cmd_check()
        print(msg)
        return 0 if ok else 1
    except client.ClientError as exc:
        print(f"[engines] {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"[engines] setup error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
