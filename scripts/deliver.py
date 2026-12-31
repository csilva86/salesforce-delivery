#!/usr/bin/env python3
"""One client from the document to the closed gap (M4): where it stands, and the decision points 2 to 4.

Always on the ACTIVE client (scripts/client.py use).

    python scripts/deliver.py status                       # the stage, and the next step with its command
    python scripts/deliver.py choose <CHECK_ID>... --by "<name>"   # human only: decision 2, the gaps to build
    python scripts/deliver.py deployed --by "<name>"               # human only: decision 3, merged and deployed
    python scripts/deliver.py close                        # after Org Assessment ran again: did the gaps close?
    python scripts/deliver.py report-check                 # the client report written by client-reporter
    python scripts/deliver.py send --by "<name>"                # human only: decision 4, the report goes out

Decision 1 is `design.py approve`. Each engine runs in its own repository, with its own hooks
(G5): `status` says which repository to open and what to run there.

Files (in the client folder):
    avaliacao/reports/<alias>/<ts>/gaps.json   written by Org Assessment, one per run
    avaliacao/gaps.json                        the gaps of decision 2 (a copy of the run it was taken on)
    construcao/                                the client's private construction repository (pipeline)
    requisitos/closure.json                    before and after, per chosen gap (`close`)
    requisitos/report-input.json               what client-reporter writes from (anonymised)
    requisitos/relatorio-cliente.md            the client report, anonymised (client-reporter)
    entrega/relatorio-cliente.md               the same with the real names (`restore.py`, human)

Exit codes: 0 ok, 1 refused or not there yet (listed), 2 setup error.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
import engines  # noqa: E402
import extract  # noqa: E402
from delivery import state  # noqa: E402
from delivery.anonymize import PLACEHOLDER  # noqa: E402
from delivery.contracts import errors, load_file, trace  # noqa: E402

REPORT = "relatorio-cliente.md"


class DeliveryError(Exception):
    pass


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def when(gaps: dict) -> datetime:
    return datetime.fromisoformat(gaps["generated_at"].replace("Z", "+00:00"))


def assessments(folder: Path) -> list[tuple[Path, dict]]:
    """Every gaps.json Org Assessment wrote into the client folder, oldest first, each valid."""
    runs = []
    for p in (folder / "avaliacao" / "reports").glob("*/*/gaps.json"):
        data = load(p)
        problems = errors(data, "gaps.schema.json")
        if problems:
            raise DeliveryError(f"{p.relative_to(folder)} does not follow the gaps contract: {problems[:2]}")
        runs.append((p, data))
    return sorted(runs, key=lambda r: when(r[1]))


def require_stage(folder: Path, *stages: str) -> dict:
    st = state.load(folder)
    if st["stage"] not in stages:
        raise DeliveryError(f"the run is at '{st['stage']}', not at {' or '.join(stages)}. "
                            "`python scripts/deliver.py status` says what comes next.")
    return st


# --- status -----------------------------------------------------------------------------------------


def next_step(folder: Path) -> tuple[str, list[str]]:
    """(the stage in words, the lines of what comes next)."""
    name = folder.name
    ok, msg = client.cmd_check_auth(name)
    if not ok:
        return "authorisation (G3)", [msg]
    st = state.load(folder)
    req = folder / "requisitos"
    if not (req / "chunks.json").exists() or \
            (load(req / "chunks.json").get("anonymization") or {}).get("status") != "approved":
        return "reading", ["The consultant reads and anonymises the document, in their terminal:",
                           f"  python scripts/ingest.py read {name}",
                           f"  python scripts/ingest.py approve {name} --by \"<name>\""]
    try:
        final, _ = extract.cmd_finalize(record=False) if (req / "functional-requirements.json").exists() else (False, "")
    except extract.ExtractError:
        final = False
    if not final:
        return "requirements", ["/extract (in this repository's Claude Code)."]
    design = req / "solution-design.json"
    if not design.exists() or load(design)["status"] != "approved" or not (req / "requirements.yaml").exists():
        return "design", ["/design (in this repository), then decision 1 in the consultant's terminal:",
                          "  python scripts/design.py approve --by \"<name>\""]
    alias = client.org_alias(folder)
    if not alias:
        return "org", ["The consultant names the client's org (a sandbox), in their terminal:",
                       "  python scripts/client.py org <alias>"]
    runs = assessments(folder)
    gaps_path = folder / "avaliacao" / "gaps.json"
    oa = engines.assessment_folder()
    assess = [f"Open Claude Code in the Org Assessment checkout ({oa or 'not set: engines.py set'}) and run:",
              f"  /run-assessment \"{req / 'requirements.yaml'}\" {alias}",
              "It gates the org (never production) and writes into avaliacao/. Check the engine first:",
              "  python scripts/engines.py check"]
    if st["decisions"]["gaps"]["status"] != "approved":
        if not runs:
            return "assessment", assess
        latest = runs[-1][1]
        lines = [f"Decision 2: {len(latest['gaps'])} gaps in the assessment of {latest['generated_at']}:"]
        lines += [f"  {g['check_id']} ({g['severity']}, {g['status']}): {g['summary']}" for g in latest["gaps"]]
        lines += ["The consultant chooses the gaps to build, in their terminal:",
                  "  python scripts/deliver.py choose <CHECK_ID> ... --by \"<name>\""]
        return "decision 2", lines
    construction = folder / "construcao"
    if st["decisions"]["code"]["status"] != "approved":
        if not (construction / "pipeline.config.json").exists():
            return "construction repository", [
                "The consultant creates the client's private construction repository, in their terminal, in the "
                "pipeline repository checked out at its tag:",
                f"  python scripts/client_repo.py init \"{construction}\" --alias {alias}",
                "  (then git init, commit and `gh repo create ... --private` in that folder; see the pipeline's "
                "docs/client-mode.md)"]
        chosen = st["decisions"]["gaps"].get("selected", [])
        return "construction", [
            f"Open Claude Code in {construction} and build each chosen gap ({', '.join(chosen)}):",
            f"  /develop \"{gaps_path}\"",
            "The pipeline gates the org, validates check-only and opens a pull request. Decision 3 is the "
            "consultant's: review, merge and deploy, then in their terminal:",
            "  python scripts/deliver.py deployed --by \"<name>\""]
    if st["decisions"]["closure"]["status"] == "approved":
        return "done", ["Delivered."]
    closure = req / "closure.json"
    if not closure.exists() or not load(closure)["all_closed"]:
        return "closing", ["Assess the org again (same command as before):", *assess[:2],
                           "Then: python scripts/deliver.py close"]
    if not (req / REPORT).exists():
        return "client report", ["client-reporter writes requisitos/relatorio-cliente.md from "
                                 "requisitos/report-input.json (the /delivery skill starts it), then:",
                                 "  python scripts/deliver.py report-check"]
    if not (folder / "entrega" / REPORT).exists():
        return "decision 4", ["The consultant reviews the report, puts the real names back and delivers, "
                              "in their terminal:",
                              f"  python scripts/restore.py {name} {REPORT}",
                              "  python scripts/deliver.py send --by \"<name>\""]
    return "decision 4", ["  python scripts/deliver.py send --by \"<name>\""]


def cmd_status() -> str:
    folder = extract.active_folder()
    where, lines = next_step(folder)
    return "\n".join([f"Client: {folder.name}", f"Stage: {where}", *lines])


# --- decision 2 ---------------------------------------------------------------------------------


def cmd_choose(ids: list[str], by: str) -> str:
    folder = extract.active_folder()
    if not by.strip():
        raise DeliveryError("--by needs your name.")
    runs = assessments(folder)
    if not runs:
        raise DeliveryError("no assessment yet: run Org Assessment first (`deliver.py status`).")
    path, latest = runs[-1]
    known = {g["check_id"]: g for g in latest["gaps"]}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise DeliveryError(f"not gaps of the latest assessment: {', '.join(unknown)} "
                            f"(gaps: {', '.join(known) or 'none'})")
    if not ids:
        raise DeliveryError("choose at least one gap.")
    target = folder / "avaliacao" / "gaps.json"
    shutil.copyfile(path, target)
    problems = trace(folder)
    if problems:
        target.unlink()
        raise DeliveryError("the gaps do not trace back to the requirements:\n  - " + "\n  - ".join(problems))
    st = state.load(folder)
    st["decisions"]["gaps"] = {"status": "approved", "by": by.strip(), "on": date.today().isoformat(),
                               "selected": sorted(set(ids))}
    st["stage"] = "build"
    state.save(folder, st)
    return (f"Decision 2 by {by.strip()}: build {', '.join(sorted(set(ids)))} "
            f"(of {len(known)} gaps, assessment of {latest['generated_at']}).")


# --- decision 3 ---------------------------------------------------------------------------------


def cmd_deployed(by: str) -> str:
    folder = extract.active_folder()
    if not by.strip():
        raise DeliveryError("--by needs your name.")
    st = require_stage(folder, "build", "decision-code")
    if not (folder / "construcao" / "pipeline.config.json").exists():
        raise DeliveryError("no construction repository: nothing was built.")
    st["decisions"]["code"] = {"status": "approved", "by": by.strip(), "on": date.today().isoformat()}
    st["stage"] = "close"
    state.save(folder, st)
    return f"Decision 3 by {by.strip()}: merged and deployed. Now assess the org again, then `deliver.py close`."


# --- closing ------------------------------------------------------------------------------------


def cmd_close() -> tuple[bool, str]:
    folder = extract.active_folder()
    st = require_stage(folder, "close", "decision-closure")
    baseline = load(folder / "avaliacao" / "gaps.json")
    after = [(p, g) for p, g in assessments(folder) if when(g) > when(baseline)]
    if not after:
        return False, "No assessment after the deploy yet: run Org Assessment again, then `deliver.py close`."
    path, latest = after[-1]
    selected = st["decisions"]["gaps"].get("selected", [])
    still = {g["check_id"] for g in latest["gaps"]}
    rows = []
    for cid in selected:
        if cid in latest["not_assessed"]:
            status = "not assessed"
        elif cid in still:
            status = "still open"
        else:
            status = "closed"
        before = next(g for g in baseline["gaps"] if g["check_id"] == cid)
        rows.append({"check_id": cid, "business_rule_id": before["business_rule_id"], "before": before["status"],
                     "after": "met" if status == "closed" else status, "summary_before": before["summary"]})
    all_closed = all(r["after"] == "met" for r in rows)
    closure = {"baseline": baseline["generated_at"], "after": latest["generated_at"],
               "assessment": str(path.relative_to(folder)), "gaps": rows, "all_closed": all_closed,
               "other_gaps": sorted(still - set(selected))}
    write(folder / "requisitos" / "closure.json", closure)
    lines = [f"{'OK' if r['after'] == 'met' else 'OPEN'}  {r['check_id']}: {r['before']} -> {r['after']}" for r in rows]
    if not all_closed:
        return False, "\n".join(lines + ["Not every chosen gap closed: build again (/develop) or decide with the "
                                         "client; then assess and `close` again."])
    write_report_input(folder, closure)
    st["stage"] = "decision-closure"
    state.save(folder, st)
    return True, "\n".join(lines + ["Every chosen gap closed. Next: client-reporter writes the client report."])


def write_report_input(folder: Path, closure: dict) -> None:
    req = folder / "requisitos"
    fr = load(req / "functional-requirements.json")
    design = load(req / "solution-design.json")
    yaml_rules = load_file(req / "requirements.yaml")["rules"]
    origin = {r["id"]: r["origin"] for r in yaml_rules}
    items = {i["requirement_id"]: i for i in design["items"]}
    closed_frs = {fid for g in closure["gaps"] if g["after"] == "met" for fid in origin.get(g["business_rule_id"], [])}
    write(req / "report-input.json", {
        "schema_version": 1, "client": folder.name, "language": fr["language"],
        "requirements": [{"id": r["id"], "statement": r["statement"], "priority": r["priority"],
                          "choice": items[r["id"]]["choice"], "technical_requirement": items[r["id"]]["technical_requirement"],
                          "rationale": items[r["id"]]["rationale"], "closed_in_this_delivery": r["id"] in closed_frs}
                         for r in fr["requirements"]],
        "gaps": closure["gaps"], "other_gaps": closure["other_gaps"],
        "assessments": {"before": closure["baseline"], "after": closure["after"]},
        "open_questions": [q for q in fr["questions"] if not q["answer"]],
    })


def cmd_report_check() -> tuple[bool, str]:
    folder = extract.active_folder()
    req = folder / "requisitos"
    path = req / REPORT
    if not path.exists():
        return False, f"No {REPORT} yet: client-reporter writes it from report-input.json."
    text = path.read_text(encoding="utf-8")
    data = load(req / "report-input.json")
    problems = []
    for r in data["requirements"]:
        if r["id"] not in text:
            problems.append(f"{r['id']} is not in the report")
    for g in data["gaps"]:
        if g["check_id"] not in text:
            problems.append(f"gap {g['check_id']} is not in the report")
    chunks = load(req / "chunks.json")["chunks"]
    known = {m.group(0) for c in chunks for m in PLACEHOLDER.finditer(c["text"] + " " + c["section"])}
    for m in sorted({m.group(0) for m in PLACEHOLDER.finditer(text)} - known):
        problems.append(f"placeholder {m} is not in the document")
    if len(text.split()) < 80:
        problems.append("the report is shorter than 80 words")
    if problems:
        return False, f"{REPORT}: FAIL\n" + "\n".join(f"  - {p}" for p in problems)
    return True, (f"{REPORT}: OK. The consultant reviews it, puts the real names back "
                  f"(`python scripts/restore.py {folder.name} {REPORT}`) and runs `deliver.py send --by <name>`.")


# --- decision 4 ---------------------------------------------------------------------------------


def cmd_send(by: str) -> str:
    folder = extract.active_folder()
    if not by.strip():
        raise DeliveryError("--by needs your name.")
    st = require_stage(folder, "decision-closure")
    ok, msg = cmd_report_check()
    if not ok:
        raise DeliveryError(msg)
    if not (folder / "entrega" / REPORT).exists():
        raise DeliveryError(f"entrega/{REPORT} is missing: run `python scripts/restore.py {folder.name} {REPORT}` first.")
    st["decisions"]["closure"] = {"status": "approved", "by": by.strip(), "on": date.today().isoformat()}
    st["stage"] = "done"
    state.save(folder, st)
    return f"Decision 4 by {by.strip()}: delivered. The report with the real names is entrega/{REPORT}."


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    c = sub.add_parser("choose")
    c.add_argument("ids", nargs="+")
    c.add_argument("--by", required=True)
    sub.add_parser("deployed").add_argument("--by", required=True)
    sub.add_parser("close")
    sub.add_parser("report-check")
    sub.add_parser("send").add_argument("--by", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "status":
            print(cmd_status())
            return 0
        if args.cmd == "choose":
            print(cmd_choose(args.ids, args.by))
            return 0
        if args.cmd == "deployed":
            print(cmd_deployed(args.by))
            return 0
        if args.cmd == "send":
            print(cmd_send(args.by))
            return 0
        ok, msg = cmd_close() if args.cmd == "close" else cmd_report_check()
        print(msg)
        return 0 if ok else 1
    except (DeliveryError, extract.ExtractError, client.ClientError) as exc:
        print(f"[delivery] {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"[delivery] setup error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
