#!/usr/bin/env python3
"""Client workspaces: one folder per client, outside every repository.

    python scripts/client.py init <folder>      # human only: where client folders live
    python scripts/client.py new <client>       # human only: create a client folder
    python scripts/client.py use <client>       # human only: the client of the next run
    python scripts/client.py org <alias>        # human only: the active client's org (a sandbox)
    python scripts/client.py status             # workspace, active client, authorisation
    python scripts/client.py check-auth [<client>]   # G3 gate: exit 0 only when authorised

`init`, `new`, `use` and `org` are blocked for agents by the hook (G3): a person
decides where client data lives and which client a run works on. The
location and the active client are kept in delivery.local.json, which is
git-ignored.

<client> is a short code name (lowercase letters, digits and dashes), never
the client's real name: it shows up in paths, logs and run-state.json.

Exit codes: 0 ok, 1 refused or not authorised, 2 usage or setup error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from delivery.contracts import errors  # noqa: E402

LOCAL_CONFIG = ROOT / "delivery.local.json"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
FOLDERS = ("entrada", "privado", "requisitos", "avaliacao", "construcao", "entrega")
DEFAULT_STAGE_BUDGET = 200_000  # conservative per-stage token cap until M5 measures it

AUTH_TEMPLATE = """---
# G3 - client authorisation. Filled in by the consultant, never by an agent.
# The run does not start until every field below is filled and ia_permitida is true.
ia_permitida: false          # does the contract allow processing by AI? true | false
contrato: ""                 # contract or clause that allows it (reference, not the text)
autorizado_por: ""           # who at the client authorised it
data: ""                     # YYYY-MM-DD
plano_api: ""                # Anthropic plan / API used for this client
retencao_registrada: false   # the plan's data-retention terms were recorded for this client
---

Notas do consultor (opcional).
"""

AUTH_REQUIRED = {
    "ia_permitida": "the contract allows AI processing (true)",
    "contrato": "the contract or clause reference",
    "autorizado_por": "who authorised it",
    "data": "the date (YYYY-MM-DD)",
    "plano_api": "the API plan used",
    "retencao_registrada": "the data-retention terms were recorded (true)",
}


class ClientError(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_config() -> dict:
    if not LOCAL_CONFIG.exists():
        return {}
    return json.loads(LOCAL_CONFIG.read_text(encoding="utf-8-sig"))


def write_config(cfg: dict) -> None:
    LOCAL_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def inside_git(path: Path) -> Path | None:
    for p in [path, *path.parents]:
        if (p / ".git").exists():
            return p
    return None


def workspace_root() -> Path:
    root = read_config().get("workspaceRoot")
    if not root:
        raise ClientError("No workspace yet. Run `python scripts/client.py init <folder>` first.")
    root = Path(root)
    if not root.is_dir():
        raise ClientError(f"Workspace folder not found: {root}")
    return root


def client_dir(name: str) -> Path:
    if not SLUG.match(name or ""):
        raise ClientError(f"'{name}': use a short code name (a-z, 0-9, dashes, 2-40 chars), never the real name.")
    return workspace_root() / name


def initial_state(name: str) -> dict:
    pending = {"status": "pending", "by": None, "on": None}
    return {
        "schema_version": 1,
        "client": name,
        "stage": "authorization",
        "decisions": {"design": dict(pending), "gaps": {**pending, "selected": []},
                      "code": dict(pending), "closure": dict(pending)},
        "budget": {"per_stage_tokens": DEFAULT_STAGE_BUDGET},
        "cost": [],
        "updated_at": now(),
    }


# --- commands --------------------------------------------------------------------


def cmd_init(folder: str) -> str:
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ClientError(f"Folder not found: {root}. Create it first.")
    repo = inside_git(root)
    if repo is not None:
        raise ClientError(f"G1: {root} is inside a git repository ({repo}). Client data lives outside every repository.")
    try:
        root.relative_to(ROOT)
        raise ClientError("G1: the workspace cannot be inside this repository.")
    except ValueError:
        pass
    cfg = read_config()
    cfg["workspaceRoot"] = str(root)
    write_config(cfg)
    return f"Workspace: {root}"


def cmd_new(name: str) -> str:
    folder = client_dir(name)
    repo = inside_git(folder.parent)
    if repo is not None:
        raise ClientError(f"G1: the workspace is inside a git repository ({repo}).")
    if folder.exists():
        raise ClientError(f"{folder} already exists; nothing was changed.")
    folder.mkdir()
    for sub in FOLDERS:
        (folder / sub).mkdir()
    (folder / "autorizacao.md").write_text(AUTH_TEMPLATE, encoding="utf-8")
    state = initial_state(name)
    problems = errors(state, "run-state.schema.json")
    if problems:  # a bug here must never leave a half-made folder unnoticed
        raise ClientError(f"run-state.json would be invalid: {problems}")
    (folder / "run-state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return (f"Created {folder}\n"
            f"Next: fill in autorizacao.md (G3), put the document in entrada/, then "
            f"`python scripts/client.py use {name}`.")


def cmd_use(name: str) -> str:
    folder = client_dir(name)
    if not folder.is_dir():
        raise ClientError(f"No client folder {folder}. Create it with `python scripts/client.py new {name}`.")
    cfg = read_config()
    cfg["activeClient"] = name
    write_config(cfg)
    return f"Active client: {name}"


def auth_problems(folder: Path) -> list[str]:
    path = folder / "autorizacao.md"
    if not path.exists():
        return ["autorizacao.md is missing"]
    text = path.read_text(encoding="utf-8-sig")
    parts = text.split("---")
    if not text.lstrip().startswith("---") or len(parts) < 3:
        return ["autorizacao.md has no front matter between --- lines"]
    try:
        data = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as exc:
        return [f"autorizacao.md front matter is not valid YAML ({exc})"]
    out = []
    for key, what in AUTH_REQUIRED.items():
        value = data.get(key)
        if key in ("ia_permitida", "retencao_registrada"):
            if value is not True:
                out.append(f"{key}: must be true ({what})")
        elif key == "data":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value or "")):
                out.append(f"{key}: missing or not YYYY-MM-DD ({what})")
        elif not str(value or "").strip():
            out.append(f"{key}: empty ({what})")
    return out


ORG_ALIAS = re.compile(r"^[A-Za-z0-9_.-]+$")


def org_alias(folder: Path) -> str | None:
    path = folder / "config.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("org_alias")


def cmd_org(alias: str) -> str:
    if not ORG_ALIAS.match(alias or ""):
        raise ClientError(f"'{alias}' is not a plain org alias (as in `sf org login web --alias <alias>`).")
    folder = client_dir(active_client())
    path = folder / "config.json"
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg["org_alias"] = alias
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return (f"{folder.name}: org {alias}. The engines check it is not production before reading "
            "(Org Assessment) or validating (pipeline).")


def active_client() -> str:
    name = read_config().get("activeClient")
    if not name:
        raise ClientError("No active client. Run `python scripts/client.py use <client>`.")
    return name


def cmd_check_auth(name: str | None) -> tuple[bool, str]:
    name = name or active_client()
    problems = auth_problems(client_dir(name))
    if problems:
        return False, f"G3: {name} is NOT authorised; the run cannot start.\n  - " + "\n  - ".join(problems)
    return True, f"G3: {name} is authorised."


def cmd_status() -> str:
    cfg = read_config()
    lines = [f"Workspace: {cfg.get('workspaceRoot') or '(not set: run init)'}",
             f"Active client: {cfg.get('activeClient') or '(none: run use)'}"]
    if cfg.get("workspaceRoot") and cfg.get("activeClient"):
        ok, msg = cmd_check_auth(cfg["activeClient"])
        lines.append(msg.splitlines()[0])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Client workspaces (see module docstring).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").add_argument("folder")
    sub.add_parser("new").add_argument("client")
    sub.add_parser("use").add_argument("client")
    sub.add_parser("org").add_argument("alias")
    sub.add_parser("status")
    sub.add_parser("check-auth").add_argument("client", nargs="?")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "init":
            print(cmd_init(args.folder))
        elif args.cmd == "new":
            print(cmd_new(args.client))
        elif args.cmd == "use":
            print(cmd_use(args.client))
        elif args.cmd == "org":
            print(cmd_org(args.alias))
        elif args.cmd == "status":
            print(cmd_status())
        elif args.cmd == "check-auth":
            ok, msg = cmd_check_auth(args.client)
            print(msg)
            return 0 if ok else 1
    except ClientError as exc:
        print(f"[client] {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"[client] setup error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
