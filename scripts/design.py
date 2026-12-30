#!/usr/bin/env python3
"""Solution design (M3): the exact parts around solution-architect, solution-decider and solution-reviewer.

Always on the ACTIVE client (scripts/client.py use), so an agent cannot point it
at another client (G4). Files live in requisitos/design/.

    python scripts/design.py plan [--max-requirements 6] [--force]
    python scripts/design.py check
    python scripts/design.py merge
    python scripts/design.py finalize
    python scripts/design.py approve --by "<name>"        # human only (decision point 1)
    python scripts/design.py score --expected examples/avaliacao/desenho-esperado.json

plan      Splits the finalized functional requirements into batches (arch-NN.json), each with
          only the slice of the catalog that serves its categories, its conflicts and open questions.
check     Validates every arch-NN.result.json: one item per requirement, options and choice from
          the catalog slice (G8), legacy or conflicting items left to a person, Org Assessment rules
          it can run. Writes decide.json with the items flagged as hard, for the decider.
merge     Applies the decider's decisions (decide.result.json) and writes solution-design.json
          (draft) and the review batches (review-NN.json).
finalize  Applies the reviewer's results (review-NN.result.json). Lists items with findings and
          catalog entries that were never reviewed or are older than a year. Moves the run to
          decision 1 (the consultant).
approve   The consultant's decision 1: every item has a choice (the consultant's own where the
          design left it to a person); writes requirements.yaml for Org Assessment from the
          approved design. Human only: the hook blocks it for agents.
score     Compares the choices with the evaluation set.

Exit codes: 0 ok, 1 something to fix (listed), 2 setup error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
import extract  # noqa: E402
from delivery import catalog, oa_rules, state  # noqa: E402
from delivery.anonymize import PLACEHOLDER, fold  # noqa: E402
from delivery.contracts import errors, trace  # noqa: E402

MAX_REQUIREMENTS = 6


class DesignError(Exception):
    pass


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def folder() -> Path:
    return extract.active_folder()


def design_dir(f: Path) -> Path:
    return f / "requisitos" / "design"


def requirements(f: Path) -> dict:
    path = f / "requisitos" / "functional-requirements.json"
    if not path.exists():
        raise DesignError("No functional-requirements.json. Run /extract first.")
    return load(path)


def placeholders(text: str) -> set[str]:
    return {m.group(0) for m in PLACEHOLDER.finditer(text)}


def item_text(item: dict) -> str:
    parts = [item.get("technical_requirement", ""), item.get("rationale", ""), *item.get("licenses", []),
             *item.get("limits", [])]
    for o in item.get("options", []):
        parts += [*o.get("pros", []), *o.get("cons", [])]
    for c in item.get("checks", []):
        parts += [c.get("what", ""), c.get("notes", ""), json.dumps(c.get("rule", {}), ensure_ascii=False)]
    return " ".join(parts)


# --- plan -------------------------------------------------------------------------------------


def cmd_plan(max_requirements: int, force: bool) -> str:
    f = folder()
    ok, msg = client.cmd_check_auth(f.name)
    if not ok:
        raise DesignError(msg)
    try:
        ok, msg = extract.cmd_finalize()
    except extract.ExtractError as exc:
        ok, msg = False, str(exc)
    if not ok:
        raise DesignError("The requirements are not final yet:\n" + msg)
    fr = requirements(f)
    out = design_dir(f)
    out.mkdir(exist_ok=True)
    old = sorted(out.glob("*.json"))
    if old and not force:
        raise DesignError(f"design/ already has {len(old)} files; rerun with --force to plan again "
                          "(earlier results are removed).")
    for p in old:
        p.unlink()
    reqs = fr["requirements"]
    batches = [reqs[i:i + max_requirements] for i in range(0, len(reqs), max_requirements)]
    for n, batch in enumerate(batches, start=1):
        ids = {r["id"] for r in batch}
        conflicts = [c for c in fr["conflicts"] if ids & set(c["requirements"])]
        related = {rid for c in conflicts for rid in c["requirements"]} - ids
        doc = {
            "schema_version": 1, "batch": f"{n:02d}", "document_id": fr["document_id"], "language": fr["language"],
            "catalog_version": catalog.version(),
            "requirements": batch,
            "related_requirements": [r for r in reqs if r["id"] in related],
            "conflicts": conflicts,
            "open_questions": [q for q in fr["questions"] if not q["answer"] and ids & set(q["about"])],
            # The consultant's answers are facts for the design (M3.1): a deadline, a volume, a yes.
            "answered_questions": [q for q in fr["questions"] if q["answer"]
                                   and (ids & set(q["about"]) or ids & set(q.get("applied_to", [])))],
            "catalog": catalog.for_categories({r["category"] for r in batch}),
        }
        write(out / f"arch-{n:02d}.json", doc)
    state.set_stage(f, "design")
    return (f"{len(reqs)} requirements in {len(batches)} batches.\nFolder: {out}\n"
            "Next: one solution-architect per batch, in parallel; each writes arch-NN.result.json.")


# --- check ------------------------------------------------------------------------------------


def check_arch(batch_path: Path) -> tuple[list[str], list[dict]]:
    batch = load(batch_path)
    nn = batch["batch"]
    result_path = batch_path.with_name(f"arch-{nn}.result.json")
    if not result_path.exists():
        return ["missing result"], []
    try:
        result = load(result_path)
    except ValueError as exc:
        return [f"not valid JSON ({exc})"], []
    problems = errors(result, "design-result.schema.json")
    if problems:
        return problems[:5], []
    out: list[str] = []
    if result["batch"] != nn:
        out.append(f"batch is {result['batch']}, expected {nn}")
    offered = {f["id"]: f for f in batch["catalog"]}
    reqs = {r["id"]: r for r in batch["requirements"]}
    in_conflict = {rid for c in batch["conflicts"] for rid in c["requirements"]}
    with_question = {ref for q in batch["open_questions"] for ref in q["about"]}
    known_ph = set().union(*(placeholders(json.dumps(r, ensure_ascii=False)) for r in batch["requirements"]))
    seen = []
    for item in result["items"]:
        rid = item["requirement_id"]
        seen.append(rid)
        if rid not in reqs:
            out.append(f"{rid}: not a requirement of this batch")
            continue
        features = [o["feature"] for o in item["options"]]
        for fid in features:
            if fid not in catalog.by_id():
                out.append(f"{rid}: G8: {fid} is not in the catalog")
            elif fid not in offered:
                out.append(f"{rid}: {fid} was not offered for this batch (it does not serve its categories)")
        if len(features) != len(set(features)):
            out.append(f"{rid}: an option is repeated")
        choice = item["choice"]
        if choice is not None and choice not in features:
            out.append(f"{rid}: choice {choice} is not one of its options")
        if choice is None and not (item["needs_human_decision"] or item.get("hard")):
            out.append(f"{rid}: no choice, so it is hard (for the decider) or needs a human decision")
        if choice in offered and offered[choice]["legacy"] and not item["needs_human_decision"]:
            out.append(f"{rid}: {choice} is legacy; a person decides (needs_human_decision: true)")
        if rid in in_conflict and not (item.get("hard") or item["needs_human_decision"]):
            out.append(f"{rid}: it is in a conflict; flag it as hard (conflict) or leave it to a person")
        if rid in with_question and not (item.get("hard") or item["needs_human_decision"]):
            out.append(f"{rid}: it has an open question; flag it as hard (open-question) or leave it to a person")
        for k, chk in enumerate(item["checks"], start=1):
            if chk["how"] == "code":
                out += [f"{rid}: check {k}: {p}" for p in oa_rules.problems(chk.get("rule"))]
        for ph in placeholders(item_text(item)) - known_ph:
            out.append(f"{rid}: placeholder {ph} is not in its requirement")
    for rid in sorted(set(reqs) - set(seen)):
        out.append(f"{rid}: no design item")
    for rid in sorted({r for r in seen if seen.count(r) > 1}):
        out.append(f"{rid}: more than one design item")
    hard = [i for i in result["items"] if i.get("hard")] if not out else []
    return out, hard


def cmd_check() -> tuple[bool, str]:
    f = folder()
    batches = sorted(design_dir(f).glob("arch-[0-9][0-9].json"))
    if not batches:
        raise DesignError("No batches. Run `python scripts/design.py plan` first.")
    fr = requirements(f)
    reqs = {r["id"]: r for r in fr["requirements"]}
    lines, redo, hard = [], [], []
    for b in batches:
        nn = b.stem.split("-")[1]
        problems, flagged = check_arch(b)
        if problems:
            redo.append(nn)
            lines.append(f"batch {nn}: FAIL")
            lines += [f"  - {p}" for p in problems]
        else:
            lines.append(f"batch {nn}: OK ({len(load(b.with_name(f'arch-{nn}.result.json'))['items'])} items, "
                         f"{len(flagged)} hard)")
            hard += flagged
    if redo:
        lines.append(f"Redo batches: {', '.join(redo)} (each at most once more; then stop and tell the consultant).")
        return False, "\n".join(lines)
    decide = design_dir(f) / "decide.json"
    if hard:
        ids = {i["requirement_id"] for i in hard}
        features = {o["feature"] for i in hard for o in i["options"]}
        write(decide, {
            "schema_version": 1, "catalog_version": catalog.version(),
            "items": hard,
            "requirements": [reqs[i] for i in sorted(ids)],
            "conflicts": [c for c in fr["conflicts"] if ids & set(c["requirements"])],
            "open_questions": [q for q in fr["questions"] if not q["answer"] and ids & set(q["about"])],
            "answered_questions": [q for q in fr["questions"] if q["answer"]
                                   and (ids & set(q["about"]) or ids & set(q.get("applied_to", [])))],
            "catalog": [catalog.by_id()[x] for x in sorted(features)],
        })
        lines.append(f"{len(hard)} hard items for solution-decider (decide.json): "
                     f"{', '.join(sorted(ids))}. Then: python scripts/design.py merge")
    else:
        if decide.exists():
            decide.unlink()
        lines.append("No hard items: no decider needed. Next: python scripts/design.py merge")
    return True, "\n".join(lines)


# --- merge ------------------------------------------------------------------------------------


def cmd_merge(max_requirements: int = MAX_REQUIREMENTS) -> tuple[bool, str]:
    f = folder()
    ok, msg = cmd_check()
    if not ok:
        return False, msg
    d = design_dir(f)
    items = [i for p in sorted(d.glob("arch-[0-9][0-9].result.json")) for i in load(p)["items"]]
    by_req = {i["requirement_id"]: i for i in items}
    problems: list[str] = []
    decided = 0
    if (d / "decide.json").exists():
        hard = {i["requirement_id"]: i for i in load(d / "decide.json")["items"]}
        result_path = d / "decide.result.json"
        if not result_path.exists():
            return False, "decide.result.json is missing: solution-decider decides the hard items first."
        result = load(result_path)
        problems = errors(result, "decide-result.schema.json")
        if not problems:
            got = [x["requirement_id"] for x in result["decisions"]]
            for rid in sorted(set(hard) - set(got)):
                problems.append(f"{rid}: hard item without a decision")
            for rid in sorted(set(got) - set(hard)):
                problems.append(f"{rid}: decided, but it was not flagged as hard")
            for x in result["decisions"]:
                rid = x["requirement_id"]
                if rid not in hard:
                    continue
                options = [o["feature"] for o in hard[rid]["options"]]
                if x["choice"] is not None and x["choice"] not in options:
                    problems.append(f"{rid}: the decider chose {x['choice']}, which is not one of the options")
                if x["choice"] is None and not x["needs_human_decision"]:
                    problems.append(f"{rid}: no choice, so needs_human_decision must be true")
                if x["choice"] and catalog.by_id()[x["choice"]]["legacy"] and not x["needs_human_decision"]:
                    problems.append(f"{rid}: {x['choice']} is legacy; a person decides")
                known = placeholders(json.dumps(hard[rid], ensure_ascii=False))
                for ph in placeholders(x["rationale"]) - known:
                    problems.append(f"{rid}: placeholder {ph} is not in the item")
        if problems:
            return False, "decide.result.json: FAIL\n" + "\n".join(f"  - {p}" for p in problems)
        for x in result["decisions"]:
            item = by_req[x["requirement_id"]]
            item.update(choice=x["choice"], rationale=x["rationale"], needs_human_decision=x["needs_human_decision"],
                        decided_by="decider")
            for key in ("licenses", "limits"):
                if key in x:
                    item[key] = x[key]
            decided += 1
    fr = requirements(f)
    order = [r["id"] for r in fr["requirements"]]
    design = {
        "schema_version": 1, "document_id": fr["document_id"], "catalog_version": catalog.version(),
        "status": "draft", "approved_by": None, "approved_on": None,
        "items": [{**by_req[rid], "review": {"status": "pending", "findings": []}} for rid in order],
    }
    problems = errors(design, "solution-design.schema.json")
    if problems:
        return False, f"solution-design.json would be invalid: {problems[:3]}"
    write(f / "requisitos" / "solution-design.json", design)
    for p in d.glob("review-*.json"):
        p.unlink()
    reqs = {r["id"]: r for r in fr["requirements"]}
    chunks = design["items"]
    batches = [chunks[i:i + max_requirements] for i in range(0, len(chunks), max_requirements)]
    for n, batch in enumerate(batches, start=1):
        features = {o["feature"] for i in batch for o in i["options"]}
        write(d / f"review-{n:02d}.json", {
            "schema_version": 1, "batch": f"{n:02d}", "catalog_version": catalog.version(),
            "items": [{k: v for k, v in i.items() if k != "review"} for i in batch],
            "requirements": [reqs[i["requirement_id"]] for i in batch],
            "catalog": [catalog.by_id()[x] for x in sorted(features)],
        })
    return True, (f"solution-design.json (draft): {len(design['items'])} items, {decided} decided by the decider.\n"
                  f"{len(batches)} review batches. Next: one solution-reviewer per review-NN.json, in parallel.")


# --- finalize ---------------------------------------------------------------------------------


def cmd_finalize() -> tuple[bool, str]:
    f = folder()
    d = design_dir(f)
    path = f / "requisitos" / "solution-design.json"
    if not path.exists():
        raise DesignError("No solution-design.json. Run `python scripts/design.py merge` first.")
    design = load(path)
    batches = sorted(d.glob("review-[0-9][0-9].json"))
    reviewed: dict[str, dict] = {}
    problems: list[str] = []
    for b in batches:
        nn = b.stem.split("-")[1]
        expected = {i["requirement_id"] for i in load(b)["items"]}
        rp = b.with_name(f"review-{nn}.result.json")
        if not rp.exists():
            problems.append(f"review {nn}: missing result")
            continue
        result = load(rp)
        errs = errors(result, "review-result.schema.json")
        if errs:
            problems += [f"review {nn}: {e}" for e in errs[:3]]
            continue
        got = [r["requirement_id"] for r in result["reviews"]]
        for rid in sorted(expected - set(got)):
            problems.append(f"review {nn}: {rid} was not reviewed")
        for rid in sorted(set(got) - expected):
            problems.append(f"review {nn}: {rid} is not in this review batch")
        for r in result["reviews"]:
            if r["status"] == "findings" and not r["findings"]:
                problems.append(f"review {nn}: {r['requirement_id']} has status findings but no finding")
            if r["requirement_id"] in expected:
                reviewed[r["requirement_id"]] = r
    if problems:
        return False, "Reviews: FAIL\n" + "\n".join(f"  - {p}" for p in problems)
    for item in design["items"]:
        r = reviewed[item["requirement_id"]]
        item["review"] = {"status": r["status"], "findings": r["findings"]}
    write(path, design)
    findings = [i for i in design["items"] if i["review"]["status"] == "findings"]
    open_items = [i for i in design["items"] if i["needs_human_decision"] or i["choice"] is None]
    used = {o["feature"] for i in design["items"] for o in i["options"]}
    old = catalog.stale(used)
    lines = [f"solution-design.json: {len(design['items'])} items "
             f"({sum(i['decided_by'] == 'architect' for i in design['items'])} by the architect, "
             f"{sum(i['decided_by'] == 'decider' for i in design['items'])} by the decider).",
             f"Reviewer: {len(design['items']) - len(findings)} approved, {len(findings)} with findings."]
    if findings:
        lines.append("Findings: " + "; ".join(f"{i['requirement_id']}: {' / '.join(i['review']['findings'])}"
                                              for i in findings))
    lines.append(f"Waiting for a person: {', '.join(i['requirement_id'] for i in open_items) or 'none'}.")
    if old:
        lines.append(f"Catalog entries used that were never reviewed or are over a year old: {', '.join(old)}.")
    state.set_stage(f, "decision-design")
    lines.append("Decision 1 is the consultant's: review the design, settle the open items and the findings "
                 "(choice + decided_by: consultant), then run `python scripts/design.py approve --by <name>`.")
    return not findings, "\n".join(lines)


# --- approve (human) ----------------------------------------------------------------------


def to_yaml(f: Path, design: dict, fr: dict) -> dict:
    reqs = {r["id"]: r for r in fr["requirements"]}
    rules = []
    for item in design["items"]:
        if not item.get("checks"):
            continue
        rid = item["requirement_id"]
        br = "BR-" + rid.split("-")[1]
        r = reqs[rid]
        rules.append({
            "id": br,
            "business_rule": r["statement"],
            "source": f"{fr['document_id']}, {', '.join(r['sources'])}",
            "origin": [rid],
            "checks": [{"id": f"{br}.{k}", **{key: c[key] for key in ("area", "what", "how", "severity", "rule", "notes")
                                              if key in c}}
                       for k, c in enumerate(item["checks"], start=1)],
        })
    return {"project": f.name, "status": "approved", "approved_by": design["approved_by"],
            "approved_on": design["approved_on"], "rules": rules}


def cmd_approve(by: str) -> str:
    f = folder()
    if not by.strip():
        raise DesignError("--by needs your name.")
    path = f / "requisitos" / "solution-design.json"
    if not path.exists():
        raise DesignError("No solution-design.json yet.")
    design = load(path)
    fr_ids = [r["id"] for r in requirements(f)["requirements"]]
    items = [i["requirement_id"] for i in design["items"]]
    if sorted(fr_ids) != sorted(items):
        missing = sorted(set(fr_ids) - set(items))
        extra = sorted(set(items) - set(fr_ids))
        raise DesignError("The design is out of date: the requirements changed after it was written"
                          + (f" (no item for {', '.join(missing)})" if missing else "")
                          + (f" (items for {', '.join(extra)}, no longer requirements)" if extra else "")
                          + ". Run /design again (plan --force) before decision 1.")
    problems = []
    for item in design["items"]:
        rid = item["requirement_id"]
        consultant = item["decided_by"] == "consultant"
        if item["choice"] is None:
            problems.append(f"{rid}: no choice yet (set choice and decided_by: consultant)")
        elif item["choice"] not in catalog.by_id():
            problems.append(f"{rid}: G8: {item['choice']} is not in the catalog")
        elif item["choice"] not in [o["feature"] for o in item["options"]]:
            problems.append(f"{rid}: choice {item['choice']} is not one of its options (add it as an option)")
        if item["needs_human_decision"] and not consultant:
            problems.append(f"{rid}: waits for a person (decide it and set decided_by: consultant)")
        if item["review"]["status"] != "approved" and not consultant:
            problems.append(f"{rid}: the reviewer did not approve it ({item['review']['status']}); "
                            "fix it or decide it yourself (decided_by: consultant)")
        for k, chk in enumerate(item.get("checks", []), start=1):
            if chk["how"] == "code":
                problems += [f"{rid}: check {k}: {p}" for p in oa_rules.problems(chk.get("rule"))]
    if problems:
        raise DesignError("Decision 1 cannot be recorded yet:\n" + "\n".join(f"  - {p}" for p in problems))
    for item in design["items"]:
        if item["decided_by"] == "consultant":
            item["needs_human_decision"] = False
            if item["review"]["status"] != "approved":
                item["review"]["status"] = "approved"
                item["review"]["findings"] = [f"Decided by the consultant over: {x}" for x in item["review"]["findings"]]
    design.update(status="approved", approved_by=by.strip(), approved_on=date.today().isoformat())
    errs = errors(design, "solution-design.schema.json")
    if errs:
        raise DesignError(f"solution-design.json would be invalid: {errs[:3]}")
    fr = requirements(f)
    req_yaml = to_yaml(f, design, fr)
    errs = errors(req_yaml, "requirements.schema.json")
    if errs:
        raise DesignError(f"requirements.yaml would be invalid: {errs[:3]}")
    write(path, design)
    header = ("# Generated by scripts/design.py approve from the approved solution-design.json.\n"
              "# Approved at decision 1; Org Assessment runs these checks (anonymised text).\n")
    (f / "requisitos" / "requirements.yaml").write_text(
        header + yaml.safe_dump(req_yaml, allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")
    problems = trace(f)
    if problems:
        raise DesignError("Traceability failed after approval:\n" + "\n".join(f"  - {p}" for p in problems))
    state.set_stage(f, "assess")
    n = sum(len(r["checks"]) for r in req_yaml["rules"])
    return (f"Design approved by {by.strip()}. requirements.yaml: {len(req_yaml['rules'])} rules, {n} checks, "
            "ready for Org Assessment (M4).")


# --- score --------------------------------------------------------------------------------


def cmd_score(expected_path: str) -> tuple[bool, str]:
    f = folder()
    design = load(f / "requisitos" / "solution-design.json")
    fr = requirements(f)
    chunks = extract.approved_chunks(f)
    expected = json.loads(Path(expected_path).read_text(encoding="utf-8"))
    items = {i["requirement_id"]: i for i in design["items"]}
    lines = ["| Expected | Need | Requirement | Choice | Accepted |", "| --- | --- | --- | --- | --- |"]
    misses = []
    for exp in expected["requirements"]:
        needle = fold(exp["source_contains"])
        origin = {c["id"] for c in chunks["chunks"] if needle in fold(c["text"])}
        reqs = [r for r in fr["requirements"] if set(r["sources"]) & origin
                and any(fold(k) in fold(r["statement"] + " " + " ".join(r.get("acceptance", [])))
                        for k in exp["keywords"])]
        choices = [(r["id"], items[r["id"]]["choice"]) for r in reqs if r["id"] in items]
        good = [c for c in choices if c[1] in exp["accepted_choices"]]
        lines.append(f"| {exp['id']} | {exp['what']} | {', '.join(r for r, _ in choices) or '-'} | "
                     f"{', '.join(str(c) for _, c in choices) or '-'} | {'yes' if good else 'NO'} |")
        if not good:
            misses.append(f"{exp['id']}: expected one of {', '.join(exp['accepted_choices'])}")
    lines += ["", f"Choices: {len(expected['requirements']) - len(misses)}/{len(expected['requirements'])} accepted."]
    return not misses, "\n".join(lines + misses)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Solution design, exact parts (see docstring).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--max-requirements", type=int, default=MAX_REQUIREMENTS)
    p.add_argument("--force", action="store_true")
    sub.add_parser("check")
    sub.add_parser("merge")
    sub.add_parser("finalize")
    a = sub.add_parser("approve")
    a.add_argument("--by", required=True)
    s = sub.add_parser("score")
    s.add_argument("--expected", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "plan":
            print(cmd_plan(args.max_requirements, args.force))
            return 0
        if args.cmd == "approve":
            print(cmd_approve(args.by))
            return 0
        ok, msg = {"check": cmd_check, "merge": cmd_merge, "finalize": cmd_finalize}[args.cmd]() \
            if args.cmd != "score" else cmd_score(args.expected)
        print(msg)
        return 0 if ok else 1
    except (DesignError, extract.ExtractError, client.ClientError) as exc:
        print(f"[design] {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"[design] setup error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
