#!/usr/bin/env python3
"""PreToolUse guardrail for salesforce-delivery (requirements engine).

Claude Code runs this hook before every Bash, PowerShell, file, web and MCP
tool call. Exit code 0 lets the call through; exit code 2 blocks it and the
text on stderr is shown to the agent as the reason.

The hook fails closed: anything it cannot parse or does not recognise in a
place that matters is blocked. It enforces the product guardrails (CLAUDE.md):

  G1  Client data stays on the machine. Agents write only the active client's
      requisitos/ folder; no network tools, no web fetch/search, no MCP tools.
  G2  The model sees only anonymised text. The original document (entrada/),
      the anonymisation map (privado/) and the final report with real names
      restored (entrega/) cannot be read, listed or searched by an agent.
      `scripts/ingest.py` (reads the document, writes the map) and
      `scripts/restore.py` (puts real names back) are human-only.
  G3  The client's authorisation and the active client are the human's:
      `scripts/client.py init|new|use` are human-only, and the local config
      cannot be edited by an agent.
  G4  One client per run. Only the active client's folder is reachable; any
      other client folder, or the workspace root itself, is blocked.
  G5  Least privilege. The requirements engine never touches an org: every
      `sf`/`sfdx` call is blocked.
  G7  A person decides. git and gh are read-only for agents; the human
      commits, pushes and merges.

The shell is an allowlist (read-only file commands, read-only git and gh,
`python scripts/<name>.py`, `python -m pytest`): any other program could run
code that opens a sealed folder by a name this hook never sees. Paths are
resolved through symlinks and junctions before they are classified.

The workspace lives outside every repository. Its location and the active
client come from delivery.local.json (git-ignored), written by the human with
`python scripts/client.py init <folder>` and `python scripts/client.py use <client>`.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

LOCAL_CONFIG = "delivery.local.json"

# Folders of a client workspace and who may touch them.
AGENT_WRITABLE = ("requisitos",)
AGENT_READABLE = ("requisitos", "autorizacao.md", "run-state.json")
SEALED = ("entrada", "privado", "entrega")  # G2: never read by an agent

PROTECTED_DIRS = (".claude", ".github", ".git")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "Grep", "Glob", "NotebookRead", "LS"}
WEB_TOOLS = {"WebFetch", "WebSearch"}

SF_MENTION = re.compile(r"(?<![\w./\\-])sf(?:dx)?(?:\.cmd|\.exe)?(?=\s|$|[;&|)'\"`])", re.I)
NETWORK_TOOL = re.compile(
    r"(?<![\w.-])(curl|wget|Invoke-RestMethod|Invoke-WebRequest|irm|iwr|httpie|nc|ncat|netcat|ssh|scp|sftp|"
    r"ftp|rsync|Send-MailMessage|Start-BitsTransfer)(?![\w-])",
    re.I,
)
PY_NETWORK = re.compile(r"\b(urllib|requests|httpx|http\.client|socket|smtplib|aiohttp)\b")
SEALED_WORD = re.compile(r"(?<![\w-])(entrada|privado|entrega|mapa\.json)(?![\w-])", re.I)
HUMAN_ONLY = re.compile(r"client(?:\.py)?\b[^\n;&|]*?\b(init|new|use|org)\b"
                        r"|engines(?:\.py)?\b[^\n;&|]*?\bset\b", re.I)
# ingest.py opens entrada/ and privado/; restore.py writes real names into entrega/ (G2).
HUMAN_ONLY_SCRIPTS = re.compile(r"(?<![\w-])(ingest|restore)(?:\.py)?(?![\w-])", re.I)
# The four decision points are the consultant's (G7): decision 1 is `design.py approve`.
HUMAN_DECISIONS = re.compile(r"design(?:\.py)?\b[^\n;&|]*?\bapprove\b"
                             r"|deliver(?:\.py)?\b[^\n;&|]*?\b(choose|deployed|send)\b", re.I)
SECRET_PATH = re.compile(
    r"(?:^|[\s/\\\"'=])(?:\.sfdx?|\.sf|\.ssh|\.aws)(?:[/\\]|$|\s)"
    r"|(?:^|[\s/\\\"'=])\.env(?:\.[\w.-]+)?(?:$|\s|[\"'])"
    r"|\.(?:key|pem|p12|pfx)(?:$|\s|[\"'])"
    r"|(?:^|[\s/\\\"'=])(?:id_rsa|id_ed25519)(?:$|\s)",
    re.I,
)
ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# The shell is an allowlist: agents here read files and run the product's own scripts, nothing else.
# Any other program (interpreters with -c, other shells, cd, file writers, link makers) is blocked,
# because arbitrary code could open a sealed folder by a name the hook never sees.
READ_PROGRAMS = {"ls", "dir", "cat", "type", "head", "tail", "wc", "echo", "pwd", "sort", "diff", "fc",
                 "grep", "findstr", "get-content", "gc", "get-childitem", "gci", "select-string", "sls",
                 "measure-object", "format-list", "format-table", "select-object", "convertfrom-json"}
PYTHON_PROGRAMS = {"python", "python3", "python.exe", "python3.exe", "py", "py.exe"}

GIT_READ = {"status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "grep", "describe",
            "merge-base", "shortlog", "cat-file", "show-ref", "for-each-ref"}
GH_READ = {("pr", "view"), ("pr", "checks"), ("pr", "status"), ("pr", "list"), ("pr", "diff"),
           ("run", "list"), ("run", "view"), ("auth", "status"), ("repo", "view")}


class Blocked(Exception):
    pass


def block(reason: str) -> None:
    raise Blocked(reason)


# --- config and paths -----------------------------------------------------------


def project_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])


def local_config() -> dict:
    path = project_dir() / LOCAL_CONFIG
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        block(f"{LOCAL_CONFIG} is unreadable; the human fixes it with `python scripts/client.py init`.")
    return data if isinstance(data, dict) else {}


def norm(text: str) -> str:
    """Compare paths the way Windows does: NFC, forward slashes, case-insensitive."""
    text = unicodedata.normalize("NFC", text).replace("\\", "/")
    return text.casefold()


def resolve(path_str: str) -> Path:
    p = Path(os.path.expanduser(path_str.replace("\\", "/")))
    if not p.is_absolute() and not re.match(r"^[A-Za-z]:/", path_str.replace("\\", "/")):
        p = project_dir() / p
    # realpath follows symlinks and junctions: a link inside requisitos/ cannot reach a sealed folder.
    return Path(os.path.realpath(str(p)))


def rel_parts(target: Path, root: Path) -> tuple[str, ...] | None:
    """Parts of target under root, compared NFC + case-insensitive; None when outside."""
    t, r = norm(str(target)).rstrip("/"), norm(str(root)).rstrip("/")
    if t == r:
        return ()
    if not t.startswith(r + "/"):
        return None
    return tuple(p for p in t[len(r) + 1:].split("/") if p)


def workspace() -> tuple[Path | None, str]:
    cfg = local_config()
    root = cfg.get("workspaceRoot")
    active = cfg.get("activeClient") or ""
    return (Path(os.path.normpath(root)) if isinstance(root, str) and root else None,
            active if isinstance(active, str) else "")


def classify(path_str: str) -> tuple[str, tuple[str, ...]]:
    """('repo'|'client'|'workspace'|'other-client'|'outside', parts below that place)."""
    target = resolve(path_str)
    root, active = workspace()
    if root is not None:
        parts = rel_parts(target, root)
        if parts is not None:
            if not parts:
                return "workspace", ()
            if active and parts[0] == norm(active):
                return "client", parts[1:]
            return "other-client", parts
    parts = rel_parts(target, project_dir())
    if parts is not None:
        return "repo", parts
    return "outside", ()


# --- file tools ---------------------------------------------------------------------


def check_read_path(path_str: str, tool: str) -> None:
    if not path_str:
        return  # Grep/Glob without a path search the repository
    if SECRET_PATH.search(" " + path_str.replace("\\", "/")):
        block(f"{tool}: CLI auth files, keys and .env files are off limits.")
    place, parts = classify(path_str)
    if place == "repo":
        if parts and parts[0] == norm(LOCAL_CONFIG):
            return  # reading the local config is harmless; editing it is not
        return
    if place == "client":
        if not parts:
            block(f"G2: {tool} of the whole client folder would reach entrada/, privado/ and entrega/. "
                  f"Name a file or folder under requisitos/.")
        if parts[0] in SEALED:
            block(f"G2: {parts[0]}/ holds real client data and is sealed for agents. "
                  "Work from the anonymised files in requisitos/.")
        if parts[0] not in AGENT_READABLE:
            block(f"G5: agents read only {', '.join(AGENT_READABLE)} in the client folder.")
        return
    if place == "workspace":
        block(f"G4: {tool} of the workspace root would show every client. Stay in the active client's folder.")
    if place == "other-client":
        block("G4: one client per run. That folder belongs to a client that is not active.")
    block(f"G1: {tool} outside the repository and the active client's folder is not allowed ({path_str}).")


def check_write_path(path_str: str, tool: str) -> None:
    if not path_str:
        block(f"{tool}: missing file path.")
    if SECRET_PATH.search(" " + path_str.replace("\\", "/")):
        block(f"{tool}: key and .env files are off limits.")
    place, parts = classify(path_str)
    if place == "client" and parts and parts[0] in AGENT_WRITABLE and len(parts) > 1:
        return
    if place == "client" and parts and parts[0] in SEALED:
        block(f"G2: {parts[0]}/ is sealed for agents.")
    if place == "repo":
        if parts and parts[0] in PROTECTED_DIRS:
            block(f"G7: {parts[0]}/ is protected; the human changes it through a PR.")
        if parts and parts[0] == norm(LOCAL_CONFIG):
            block("G3: delivery.local.json names the workspace and the active client; only the human changes it.")
        block("G7: agents do not change the repository; code, schemas and docs change through the human's PRs. "
              "Agents write only requisitos/ of the active client.")
    if place in ("workspace", "other-client"):
        block("G4: one client per run; write only in the active client's requisitos/.")
    block("G1: agents write only requisitos/ of the active client.")


# --- shell --------------------------------------------------------------------------


def split_segments(command: str) -> list[str]:
    """Split on &&, ||, ;, |, & and newlines outside quotes."""
    segments, buf, quote, i = [], [], None, 0
    while i < len(command):
        c = command[i]
        if quote:
            if c == quote:
                quote = None
            buf.append(c)
        elif c in "'\"":
            quote = c
            buf.append(c)
        elif command.startswith(("&&", "||"), i):
            segments.append("".join(buf))
            buf = []
            i += 2
            continue
        elif c in ";|&\n":
            segments.append("".join(buf))
            buf = []
        else:
            buf.append(c)
        i += 1
    segments.append("".join(buf))
    return segments


def split_words(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        block("Could not parse the command (unbalanced quotes). Run it in a simpler form.")
    return []


def program(word: str) -> str:
    return PureWindowsPath(PurePosixPath(word).name).name.lower()


def git_subcommand(args: list[str]) -> str:
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-c", "-C") or a.startswith(("--git-dir", "--work-tree")):
            block("G7: git options that change the repository, hooks or config are not allowed.")
        if a.startswith("-"):
            i += 1
            continue
        return a.lower()
    return ""


def check_git(args: list[str]) -> None:
    sub = git_subcommand(args)
    if sub in GIT_READ or (sub == "branch" and all(a in ("-a", "-r", "--list", "-v", "-vv", "--show-current")
                                                   for a in args[1:])) or (sub == "remote" and
                                                                           args[1:] in ([], ["-v"])):
        return
    block(f"G7: `git {sub}` changes the repository; the human commits, pushes and merges.")


def check_gh(args: list[str]) -> None:
    pos = [a for a in args if not a.startswith("-")]
    key = tuple(a.lower() for a in pos[:2])
    if key not in GH_READ:
        block(f"G7: `gh {' '.join(key)}` is not allowed; agents only read pull requests and runs.")


def check_words(words: list[str]) -> None:
    i = 0
    while i < len(words) and ENV_ASSIGN.match(words[i]):
        i += 1
    rest = words[i:]
    if not rest:
        return
    for w in words[:i]:
        if w.split("=", 1)[0].upper().startswith(("PYTHON", "GIT_", "PATH")):
            block(f"Setting {w.split('=', 1)[0]} can change what runs; not allowed.")
    prog = program(rest[0])
    if prog in ("git", "git.exe"):
        check_git(rest[1:])
    elif prog in ("gh", "gh.exe"):
        check_gh(rest[1:])
    elif prog in PYTHON_PROGRAMS:
        check_python(rest[1:])
    elif prog not in READ_PROGRAMS:
        block(f"`{rest[0]}` is not on this repository's shell allowlist. Agents read files with the file tools "
              "and run only the product's scripts (`python scripts/<name>.py`) and `python -m pytest`.")
    root, _ = workspace()
    for w in rest[1:]:
        if w.startswith("-"):
            w = w.split("=", 1)[1] if "=" in w else ""
        if not w or not (("/" in w) or ("\\" in w) or (root is not None and norm(str(root)) in norm(w))):
            continue
        place, parts = classify(w)
        if place in ("workspace", "other-client"):
            block("G4: one client per run; that path is outside the active client's folder.")
        if place == "client" and parts and parts[0] in SEALED:
            block(f"G2: {parts[0]}/ is sealed for agents.")


def check_python(args: list[str]) -> None:
    if args[:1] == ["-3"]:  # py -3
        args = args[1:]
    if args[:2] == ["-m", "pytest"]:
        return
    if not args or args[0].startswith("-"):
        block("Only `python scripts/<name>.py` and `python -m pytest` run here (no -c, no other modules).")
    script = resolve(args[0])
    parts = rel_parts(script, project_dir())
    if parts is None or len(parts) != 2 or parts[0] != "scripts" or not parts[1].endswith(".py"):
        block(f"Only the product's scripts run: `python scripts/<name>.py` (got {args[0]}).")


def check_shell(command: object) -> None:
    if not isinstance(command, str) or not command.strip():
        block("Shell command is missing.")
    if SECRET_PATH.search(command):
        block("CLI auth files, keys and .env files are off limits.")
    if HUMAN_ONLY.search(command):
        block("G3: only a person runs `scripts/client.py init|new|use|org` and `scripts/engines.py set` (workspace, "
              "client, active client, its org, the engines). Ask the human to run it in their own terminal.")
    if HUMAN_ONLY_SCRIPTS.search(command):
        block("G2: `scripts/ingest.py` and `scripts/restore.py` open the original document, the anonymisation map "
              "and the real names. Only a person runs them, in their own terminal.")
    if HUMAN_DECISIONS.search(command):
        block("G7: the four decision points are the consultant's: `design.py approve` (1), `deliver.py choose` (2), "
              "`deliver.py deployed` (3) and `deliver.py send` (4). Only the consultant runs them, in their own "
              "terminal.")
    if SF_MENTION.search(command):
        block("G5: the requirements engine never touches an org. Org reads are Org Assessment's job.")
    if NETWORK_TOOL.search(command) or PY_NETWORK.search(command):
        block("G1: no network tools. Client text never leaves the machine except through the product's model calls.")
    if SEALED_WORD.search(command):
        block("G2: entrada/, privado/, entrega/ and the anonymisation map are sealed for agents. "
              "The product's scripts read them; run those scripts by client name, not by path.")
    command = re.sub(r"\d?>&\d|2>\s*\$null|2>\s*/dev/null", " ", command)  # harmless stream merges
    if ">" in command:
        block("No shell redirection: agents write files only with the Write and Edit tools, in requisitos/.")
    check_workspace_mentions(command)
    for segment in split_segments(command):
        segment = segment.strip()
        if segment:
            check_words(split_words(segment))


def check_workspace_mentions(command: str) -> None:
    """G4 on the raw text too: unquoted Windows paths lose their backslashes when split."""
    root, active = workspace()
    if root is None:
        return
    text, needle = norm(command), norm(str(root)).rstrip("/")
    start = text.find(needle)
    while start != -1:
        rest = text[start + len(needle):]
        nxt = re.match(r"/([^/\s\"'`;&|]+)", rest)
        if not nxt or not active or nxt.group(1) != norm(active):
            block("G4: one client per run; that path is outside the active client's folder.")
        start = text.find(needle, start + 1)


# --- entry point --------------------------------------------------------------------


def evaluate(event: dict) -> None:
    tool = event.get("tool_name")
    data = event.get("tool_input") or {}
    if not isinstance(tool, str) or not isinstance(data, dict):
        block("Malformed hook input.")
    if tool in ("Bash", "PowerShell"):
        check_shell(data.get("command"))
    elif tool in WRITE_TOOLS:
        check_write_path(data.get("file_path") or data.get("notebook_path") or "", tool)
    elif tool in READ_TOOLS:
        target = data.get("file_path") or data.get("path") or data.get("notebook_path") or ""
        check_read_path(str(target), tool)
        pattern = str(data.get("pattern") or data.get("glob") or "")
        if SEALED_WORD.search(pattern) or SECRET_PATH.search(" " + pattern):
            block(f"G2: {tool} pattern reaches a sealed folder.")
    elif tool in WEB_TOOLS:
        block("G1: no web access from the requirements engine. The feature catalog is curated by the human.")
    elif tool.startswith("mcp__"):
        block("G1: MCP tools are off in this repository; client text stays on the machine.")


def read_event() -> dict:
    """Claude Code sends UTF-8 JSON. Read bytes: on Windows the default stdin encoding is the
    ANSI code page, which corrupts paths such as 'Área de Trabalho'."""
    raw = sys.stdin.buffer.read()
    return json.loads(raw.decode("utf-8-sig") or "{}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        event = read_event()
        if not isinstance(event, dict):
            block("Malformed hook input.")
        evaluate(event)
    except Blocked as exc:
        print(f"[guard_delivery] BLOCKED: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # fail closed on any bug
        print(f"[guard_delivery] BLOCKED: guard error ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
