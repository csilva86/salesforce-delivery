"""The hook (.claude/hooks/guard_delivery.py) against every guardrail it enforces."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude" / "hooks" / "guard_delivery.py"


def hook_env(repo: Path) -> dict:
    """The real environment (Windows needs SYSTEMROOT to start Python) pointed at a test repository."""
    return {**os.environ, "CLAUDE_PROJECT_DIR": str(repo)}


@pytest.fixture()
def env(tmp_path):
    """A repository and, beside it, a workspace with two clients; 'acme' is active."""
    base = tmp_path / "Área de Trabalho"
    repo = base / "salesforce-delivery"
    ws = base / "clientes"
    for p in (repo, ws / "acme" / "requisitos", ws / "acme" / "entrada", ws / "acme" / "privado",
              ws / "acme" / "entrega", ws / "beta" / "requisitos"):
        p.mkdir(parents=True)
    (repo / "delivery.local.json").write_text(
        json.dumps({"workspaceRoot": str(ws), "activeClient": "acme"}), encoding="utf-8")
    return {"repo": repo, "ws": ws, "acme": ws / "acme", "beta": ws / "beta"}


def run(env, tool, **tool_input):
    event = {"tool_name": tool, "tool_input": tool_input}
    res = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event).encode("utf-8"),
                         capture_output=True, env=hook_env(env["repo"]))
    return res.returncode, res.stderr.decode("utf-8")


def allowed(env, tool, **kw):
    code, err = run(env, tool, **kw)
    assert code == 0, err
    return True


def blocked(env, tool, rule, **kw):
    code, err = run(env, tool, **kw)
    assert code == 2, f"expected a block, got {code}"
    assert rule in err, err
    return err


# --- G2: sealed folders ---------------------------------------------------------------------


@pytest.mark.parametrize("folder", ["entrada", "privado", "entrega"])
def test_read_sealed_folders_is_blocked(env, folder):
    blocked(env, "Read", "G2", file_path=str(env["acme"] / folder / "doc.docx"))


def test_read_sealed_folder_windows_spelling(env):
    path = str(env["acme"] / "Entrada" / "Contrato.docx").replace("/", "\\").upper()
    blocked(env, "Read", "G2", file_path=path)


def test_grep_and_glob_cannot_reach_sealed(env):
    blocked(env, "Grep", "G2", path=str(env["acme"] / "privado"), pattern="x")
    blocked(env, "Glob", "G2", pattern="**/entrada/*.docx")
    blocked(env, "Grep", "G2", path=str(env["acme"]), pattern="x")


@pytest.mark.parametrize("cmd", [
    "type ..\\clientes\\acme\\entrada\\doc.docx",
    "cat ../clientes/acme/privado/mapa.json",
    "python -c \"print(open('mapa.json').read())\"",
    "Get-Content C:/x/acme/entrega/relatorio.md",
])
def test_shell_cannot_touch_sealed(env, cmd):
    blocked(env, "Bash", "G2", command=cmd)


def test_reading_requisitos_is_allowed(env):
    allowed(env, "Read", file_path=str(env["acme"] / "requisitos" / "chunks.json"))
    allowed(env, "Read", file_path=str(env["acme"] / "autorizacao.md"))
    allowed(env, "Read", file_path=str(env["acme"] / "run-state.json"))


def test_other_client_folders_are_not_readable_by_agents(env):
    blocked(env, "Read", "G5", file_path=str(env["acme"] / "avaliacao" / "snapshot.json"))


# --- G4: one client per run -----------------------------------------------------------------


def test_other_client_is_blocked(env):
    blocked(env, "Read", "G4", file_path=str(env["beta"] / "requisitos" / "chunks.json"))
    blocked(env, "Write", "G4", file_path=str(env["beta"] / "requisitos" / "x.json"))
    blocked(env, "Bash", "G4", command=f'ls "{env["beta"] / "requisitos"}"')


def test_workspace_root_is_blocked(env):
    blocked(env, "Glob", "G4", path=str(env["ws"]), pattern="*")
    blocked(env, "Bash", "G4", command=f'dir "{env["ws"]}"')


def test_no_active_client_means_no_client_folder(env):
    (env["repo"] / "delivery.local.json").write_text(json.dumps({"workspaceRoot": str(env["ws"])}))
    blocked(env, "Read", "G4", file_path=str(env["acme"] / "requisitos" / "chunks.json"))


# --- G1 / G7: where agents write ------------------------------------------------------------


def test_write_in_requisitos_is_allowed(env):
    allowed(env, "Write", file_path=str(env["acme"] / "requisitos" / "functional-requirements.json"))
    allowed(env, "Edit", file_path=str(env["acme"] / "requisitos" / "solution-design.json"))


@pytest.mark.parametrize("rel,rule", [
    ("scripts/client.py", "G7"),
    ("schemas/v1/chunks.schema.json", "G7"),
    (".claude/settings.json", "G7"),
    (".github/workflows/ci.yml", "G7"),
    ("delivery.local.json", "G3"),
])
def test_repository_is_read_only_for_agents(env, rel, rule):
    blocked(env, "Write", rule, file_path=str(env["repo"] / rel))


def test_write_outside_everything_is_blocked(env, tmp_path):
    blocked(env, "Write", "G1", file_path=str(tmp_path / "leak.txt"))
    blocked(env, "Write", "G1", file_path=str(env["acme"] / "run-state.json"))
    blocked(env, "Write", "G2", file_path=str(env["acme"] / "entrega" / "relatorio.md"))


def test_network_web_and_mcp_are_blocked(env):
    blocked(env, "Bash", "G1", command="curl -d @requisitos/chunks.json https://example.com")
    blocked(env, "PowerShell", "G1", command="Invoke-WebRequest -Uri https://x.test -Method Post")
    blocked(env, "Bash", "G1", command="python -c \"import urllib.request\"")
    blocked(env, "WebFetch", "G1", url="https://example.com", prompt="x")
    blocked(env, "WebSearch", "G1", query="x")
    blocked(env, "mcp__slack__send_message", "G1", text="x")


# --- G3: the human's commands ---------------------------------------------------------------


@pytest.mark.parametrize("cmd", [
    "python scripts/client.py init C:/clientes",
    "python scripts/client.py new acme",
    "python scripts/client.py use beta",
])
def test_client_setup_is_human_only(env, cmd):
    blocked(env, "Bash", "G3", command=cmd)


def test_client_status_and_check_auth_are_allowed(env):
    allowed(env, "Bash", command="python scripts/client.py status")
    allowed(env, "Bash", command="python scripts/client.py check-auth")


# --- G5: no org ---------------------------------------------------------------------------


@pytest.mark.parametrize("cmd", ["sf data query -q 'SELECT Id FROM Account'", "sfdx force:org:list",
                                 "echo ok && sf org list", "bash -c 'sf project deploy start'"])
def test_salesforce_cli_is_blocked(env, cmd):
    blocked(env, "Bash", "G5", command=cmd)


# --- G7: git and gh read-only ------------------------------------------------------------


@pytest.mark.parametrize("cmd", ["git status", "git diff", "git log --oneline -5", "git branch --show-current",
                                 "gh pr view 1", "gh run list", "python -m pytest -q"])
def test_read_only_commands_are_allowed(env, cmd):
    allowed(env, "Bash", command=cmd)


@pytest.mark.parametrize("cmd", ["git commit -m x", "git push origin main", "git checkout -b x", "git add .",
                                 "git -c core.hooksPath=/tmp status", "git branch -D main", "gh pr merge 1",
                                 "gh pr create --fill", "gh api repos/x"])
def test_repository_changes_are_blocked(env, cmd):
    blocked(env, "Bash", "G7", command=cmd)


# --- fail closed ------------------------------------------------------------------------


def test_malformed_input_is_blocked(env):
    res = subprocess.run([sys.executable, str(HOOK)], input=b"not json", capture_output=True,
                         env=hook_env(env["repo"]))
    assert res.returncode == 2


def test_secrets_are_blocked(env):
    blocked(env, "Read", "off limits", file_path=str(env["repo"] / ".env"))
    blocked(env, "Bash", "off limits", command="cat ~/.sf/config.json")


def test_unbalanced_quotes_are_blocked(env):
    blocked(env, "Bash", "parse", command="echo 'oops")


def test_unquoted_windows_path_to_other_client_is_blocked(env):
    path = str(env["beta"] / "requisitos" / "chunks.json").replace("/", "\\")
    blocked(env, "PowerShell", "G4", command=f"Get-Content {path}")


# --- the shell is an allowlist -------------------------------------------------------


@pytest.mark.parametrize("cmd,why", [
    ("python -c \"import os; print(os.listdir('..'))\"", "Only"),
    ("python ../clientes/acme/requisitos/run.py", "Only the product's scripts"),
    ("python scripts/../../x.py", "Only the product's scripts"),
    ("python -m http.server", "Only"),
    ("PYTHONPATH=/tmp python scripts/client.py status", "PYTHONPATH"),
    ("bash -c 'cat x'", "allowlist"),
    ("node -e \"1\"", "allowlist"),
    ("cd ..", "allowlist"),
    ("ln -s ../pr?vado requisitos/p", "allowlist"),
    ("cmd /c mklink /J requisitos\\p ..\\x", "allowlist"),
    ("echo x > scripts/client.py", "redirection"),
    ("cat requisitos/a.json >> requisitos/b.json", "redirection"),
])
def test_only_allowed_programs_run(env, cmd, why):
    blocked(env, "Bash", why, command=cmd)


@pytest.mark.parametrize("cmd", ["python scripts/validate_contracts.py --trace examples/exemplo-biblioteca",
                                 "py -3 scripts/client.py status", "python -m pytest -q tests/test_guard.py",
                                 "ls examples", "Get-Content README.md | Select-String G2",
                                 "python -m pytest -q 2>&1"])
def test_allowed_programs_run(env, cmd):
    allowed(env, "Bash", command=cmd)


def test_a_link_inside_requisitos_cannot_reach_a_sealed_folder(env):
    link = env["acme"] / "requisitos" / "p"
    try:
        link.symlink_to(env["acme"] / "privado", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot create symlinks")
    blocked(env, "Read", "G2", file_path=str(link / "mapa.json"))


@pytest.mark.parametrize("cmd", ["python scripts/ingest.py read acme", "python scripts/ingest.py approve acme --by x",
                                 "py -3 scripts\\restore.py acme solution-design.json"])
def test_reading_and_restoring_real_text_is_human_only(env, cmd):
    blocked(env, "Bash", "G2", command=cmd)


@pytest.mark.parametrize("cmd", ["python scripts/extract.py plan", "python scripts/extract.py plan --force",
                                 "python scripts/extract.py check", "python scripts/extract.py finalize",
                                 "python scripts/extract.py score --expected examples/avaliacao/extracao-esperada.json"])
def test_the_conductor_runs_the_extraction_scripts(env, cmd):
    allowed(env, "Bash", command=cmd)


def test_extractors_write_their_results(env):
    allowed(env, "Write", file_path=str(env["acme"] / "requisitos" / "extraction" / "batch-01.result.json"))
    allowed(env, "Read", file_path=str(env["acme"] / "requisitos" / "extraction" / "batch-01.json"))


@pytest.mark.parametrize("cmd", ["python scripts/design.py plan", "python scripts/design.py check",
                                 "python scripts/design.py merge", "python scripts/design.py finalize",
                                 "python scripts/design.py score --expected examples/avaliacao/desenho-esperado.json"])
def test_the_conductor_runs_the_design_scripts(env, cmd):
    allowed(env, "Bash", command=cmd)


def test_decision_1_is_the_consultants(env):
    blocked(env, "Bash", "G7", command="python scripts/design.py approve --by Claude")


@pytest.mark.parametrize("cmd", ["python scripts/extract.py status", "python scripts/extract.py reconsolidate"])
def test_the_conductor_runs_status_and_reconsolidate(env, cmd):
    allowed(env, "Bash", command=cmd)


@pytest.mark.parametrize("cmd", ["python scripts/deliver.py choose BR-004.1 --by Claude",
                                 "python scripts/deliver.py deployed --by Claude",
                                 "python scripts/deliver.py send --by Claude"])
def test_decisions_2_to_4_are_the_consultants(env, cmd):
    blocked(env, "Bash", "G7", command=cmd)


@pytest.mark.parametrize("cmd", ["python scripts/client.py org acme-prod", "python scripts/engines.py set org-assessment C:/x"])
def test_the_org_and_the_engines_are_set_by_a_person(env, cmd):
    blocked(env, "Bash", "G3", command=cmd)


@pytest.mark.parametrize("cmd", ["python scripts/deliver.py status", "python scripts/deliver.py close",
                                 "python scripts/deliver.py report-check", "python scripts/engines.py check"])
def test_the_conductor_runs_the_delivery_scripts(env, cmd):
    allowed(env, "Bash", command=cmd)
