"""Repository invariants: what keeps the guardrails wired and the docs honest."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude" / "hooks" / "guard_delivery.py"


def hook_env(repo: Path) -> dict:
    """The real environment (Windows needs SYSTEMROOT to start Python) pointed at a test repository."""
    return {**os.environ, "CLAUDE_PROJECT_DIR": str(repo)}


def test_gitignore_keeps_client_data_out():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for needed in ("clientes/", "delivery.local.json", ".env", ".sf/", ".sfdx/"):
        assert needed in lines


def test_hook_is_wired_for_every_tool_that_reads_writes_or_leaves():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    entry = settings["hooks"]["PreToolUse"][0]
    for tool in ("Bash", "PowerShell", "Write", "Edit", "Read", "Grep", "Glob", "WebFetch", "WebSearch", "mcp__"):
        assert tool in entry["matcher"]
    assert entry["hooks"][0]["args"] == ["${CLAUDE_PROJECT_DIR}/.claude/hooks/guard_delivery.py"]
    assert entry["hooks"][0]["onFailure"] == "block"


def test_deny_list_backs_the_hook():
    deny = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
    for rule in ("Bash(sf:*)", "Bash(git push:*)", "Bash(gh pr merge:*)", "WebFetch", "WebSearch",
                 "Write(.claude/**)", "Write(delivery.local.json)", "Bash(python scripts/client.py use:*)",
                 "Bash(python scripts/ingest.py:*)", "Bash(python scripts/restore.py:*)",
                 "Bash(python scripts/design.py approve:*)", "Bash(python scripts/deliver.py choose:*)",
                 "Bash(python scripts/deliver.py deployed:*)", "Bash(python scripts/deliver.py send:*)",
                 "Bash(python scripts/client.py org:*)", "Bash(python scripts/engines.py set:*)"):
        assert rule in deny


def test_claude_md_lists_every_guardrail():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for n in range(1, 10):
        assert f"**G{n}**" in text


def test_readme_lists_every_guardrail_and_milestone():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for n in range(1, 10):
        assert f"| G{n} |" in text
    for m in range(0, 7):
        assert re.search(rf"^- \[[ x]\] M{m} · ", text, re.M), f"M{m} missing from the roadmap"


def test_readme_console_block_is_what_the_hook_says(tmp_path):
    """Replays every command of 'Guardrails in action' through the hook."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"## Guardrails in action.*?```console\n(.*?)```", text, re.S).group(1)
    pairs = re.findall(r"^\$ (.+)\n(.+)$", block, re.M)
    assert len(pairs) >= 5
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "delivery.local.json").write_text(
        json.dumps({"workspaceRoot": "C:/Users/you/Clientes", "activeClient": "acme"}), encoding="utf-8")
    for command, expected in pairs:
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}).encode("utf-8")
        res = subprocess.run([sys.executable, str(HOOK)], input=event, capture_output=True,
                             env=hook_env(repo))
        got = res.stderr.decode("utf-8").strip() or "(allowed)"
        assert got == expected, command


def test_ci_runs_tests_client_data_net_and_gitleaks():
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    names = {job["name"] for job in ci["jobs"].values()}
    assert names == {"Guardrails (pytest)", "No client data (G1)", "Secret scan (gitleaks)"}
    assert ci["permissions"] == {"contents": "read"}
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "check_no_client_data.py" in text
    assert "secrets." in text and "SF_" not in text  # no Salesforce credential in CI


def test_config_models_follow_the_design():
    cfg = json.loads((ROOT / "delivery.config.json").read_text(encoding="utf-8"))
    assert cfg["models"]["req-extractor"] == "haiku"
    assert cfg["models"]["solution-decider"] == "opus"
    assert set(cfg["engines"]) == {"org-assessment", "salesforce-dev-pipeline"}
    assert cfg["budget"]["perStageTokens"] > 0


def test_python_files_have_no_network_imports():
    """The product's own code never opens a connection (G1); model calls arrive through Claude Code."""
    for path in list((ROOT / "delivery").rglob("*.py")) + list((ROOT / "scripts").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|from)\s+(urllib|requests|httpx|socket|http\.client|smtplib)", text, re.M), path


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---")[1])


def test_agents_use_the_model_in_the_config_and_only_read_and_write():
    cfg = json.loads((ROOT / "delivery.config.json").read_text(encoding="utf-8"))["models"]
    agents = sorted((ROOT / ".claude" / "agents").glob("*.md"))
    assert {p.stem for p in agents} == {"req-extractor", "req-consolidator", "solution-architect",
                                        "solution-decider", "solution-reviewer", "client-reporter"}
    for path in agents:
        meta = frontmatter(path)
        assert meta["name"] == path.stem
        assert meta["model"] == cfg[path.stem], path.name
        assert set(t.strip() for t in meta["tools"].split(",")) <= {"Read", "Write"}, path.name
        body = path.read_text(encoding="utf-8")
        skill = {"req-extractor": "extract-requirements", "req-consolidator": "consolidate-requirements",
                 "solution-architect": "map-to-salesforce", "solution-decider": "decide-tradeoffs",
                 "solution-reviewer": "review-solution", "client-reporter": "write-client-report"}[path.stem]
        assert f".claude/skills/{skill}/SKILL.md" in body
        assert (ROOT / ".claude" / "skills" / skill / "SKILL.md").exists()


def test_extract_skill_runs_the_extractors_in_parallel_and_checks_with_scripts():
    text = (ROOT / ".claude" / "skills" / "extract" / "SKILL.md").read_text(encoding="utf-8")
    for needed in ("python scripts/extract.py plan", "python scripts/extract.py check",
                   "python scripts/extract.py finalize", "In **one message**", "**Once.**"):
        assert needed in text


def test_design_skill_calls_the_decider_only_for_hard_items_and_leaves_decision_1_to_a_person():
    text = (ROOT / ".claude" / "skills" / "design" / "SKILL.md").read_text(encoding="utf-8")
    for needed in ("python scripts/design.py plan", "python scripts/design.py check", "python scripts/design.py merge",
                   "python scripts/design.py finalize", "If `check` wrote `decide.json`", "**Once.**",
                   "In **one message**"):
        assert needed in text
    never = text.split("## What you never do")[1].split("## 1.")[0]
    assert "Run `design.py approve`" in never


def test_conductors_never_read_or_offer_to_write_requirements():
    for skill in ("extract", "design"):
        text = (ROOT / ".claude" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "## What you never do" in text
        assert "**Write, or offer to write,**" in text
        assert "functional-requirements.json" in text.split("## 1.")[0]
    extract_skill = (ROOT / ".claude" / "skills" / "extract" / "SKILL.md").read_text(encoding="utf-8")
    assert "python scripts/extract.py reconsolidate" in extract_skill and "Mode: reconsolidate" in extract_skill
    consolidator = (ROOT / ".claude" / "skills" / "consolidate-requirements" / "SKILL.md").read_text(encoding="utf-8")
    assert "## Reconsolidation" in consolidator and "never edit an answer" in consolidator


def test_the_delivery_skill_hands_engines_over_and_leaves_every_decision_to_a_person():
    text = (ROOT / ".claude" / "skills" / "delivery" / "SKILL.md").read_text(encoding="utf-8")
    never = text.split("## What you never do")[1].split("## 1.")[0]
    for decision in ("`design.py approve` (1)", "`deliver.py choose` (2)", "`deliver.py deployed` (3)",
                     "`deliver.py send` (4)", "Run Org Assessment or the pipeline from here"):
        assert decision in never
    for needed in ("python scripts/deliver.py status", "python scripts/engines.py check",
                   "python scripts/deliver.py close", "python scripts/deliver.py report-check"):
        assert needed in text


def test_engines_are_pinned_at_tags():
    cfg = json.loads((ROOT / "delivery.config.json").read_text(encoding="utf-8"))["engines"]
    for name in ("org-assessment", "salesforce-dev-pipeline"):
        assert re.fullmatch(r"v\d+\.\d+\.\d+", cfg[name]["tag"]), name
        assert "contracts/gaps.schema.json" in cfg[name]["needs"]
