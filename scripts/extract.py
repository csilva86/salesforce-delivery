#!/usr/bin/env python3
"""Extraction and consolidation of functional requirements (M2): the exact parts.

The agents do the reading; this script does everything that has an exact
answer, always on the ACTIVE client (scripts/client.py use), so an agent
cannot point it at another client (G4).

    python scripts/extract.py plan [--max-chunks 12] [--max-chars 6000] [--force]
    python scripts/extract.py check
    python scripts/extract.py finalize
    python scripts/extract.py status
    python scripts/extract.py reconsolidate
    python scripts/extract.py score --expected examples/avaliacao/extracao-esperada.json

plan      Splits the approved chunks.json into batches (requisitos/extraction/batch-NN.json),
          one per req-extractor. Refuses until the anonymisation is approved (G2) and the
          client is authorised (G3).
check     Validates every batch-NN.result.json: schema, ids, sources inside the batch,
          every chunk either used or skipped with a reason, and no placeholder the
          batch does not contain. Lists the batches to redo.
finalize  Validates functional-requirements.json written by req-consolidator: schema,
          the chain to chunks.json, every extractor requirement merged or dropped
          with a reason, sources kept, placeholders known. Moves the run to design.
status    Where the extraction stands and what comes next (the conductor starts here).
reconsolidate
          When the consultant answered questions (the `answer` field): refuses answers that
          contain client names, e-mails or numbers (G2; only question ids are printed), keeps a
          copy of the current file, and hands over to req-consolidator in reconsolidation mode.
          finalize then accepts requirements born of answers (`from_answers`), keeps every
          requirement id and every answer, and needs every answer applied (`applied_to`).
score     Compares the requirements with an expected list (the evaluation set): each
          expected requirement must be found, citing the chunk it comes from.

Exit codes: 0 ok, 1 something to fix (listed), 2 setup error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
from delivery import state  # noqa: E402
from delivery.anonymize import PLACEHOLDER, fold  # noqa: E402
from delivery.contracts import errors, trace  # noqa: E402

MAX_CHUNKS = 12
MAX_CHARS = 6000


class ExtractError(Exception):
    pass


# --- paths -------------------------------------------------------------------------------


def active_folder() -> Path:
    name = client.active_client()
    return client.client_dir(name)


def req_dir(folder: Path) -> Path:
    return folder / "requisitos"


def extraction_dir(folder: Path) -> Path:
    return req_dir(folder) / "extraction"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def approved_chunks(folder: Path) -> dict:
    path = req_dir(folder) / "chunks.json"
    if not path.exists():
        raise ExtractError("No chunks.json. The consultant runs `python scripts/ingest.py read <client>` first.")
    data = load(path)
    problems = errors(data, "chunks.schema.json")
    if problems:
        raise ExtractError(f"chunks.json is invalid: {problems[:3]}")
    if (data.get("anonymization") or {}).get("status") != "approved":
        raise ExtractError("G2: the anonymisation of chunks.json is not approved. The consultant reviews "
                           "privado/revisao.md and runs `python scripts/ingest.py approve <client> --by <name>`.")
    return data


def placeholders(text: str) -> set[str]:
    return {m.group(0) for m in PLACEHOLDER.finditer(text)}


# --- plan ---------------------------------------------------------------------------------


def make_batches(chunks: list[dict], max_chunks: int, max_chars: int) -> list[list[dict]]:
    """Consecutive chunks, a new batch when either limit would be passed or the section changes
    after the batch is half full (so related text stays together)."""
    batches: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    for c in chunks:
        n = len(c["text"])
        new_section = cur and c["section"] != cur[-1]["section"] and len(cur) >= max_chunks // 2
        if cur and (len(cur) >= max_chunks or size + n > max_chars or new_section):
            batches.append(cur)
            cur, size = [], 0
        cur.append(c)
        size += n
    if cur:
        batches.append(cur)
    if len(batches) > 99:
        raise ExtractError("more than 99 batches; raise --max-chunks or --max-chars.")
    return batches


def cmd_plan(max_chunks: int, max_chars: int, force: bool) -> str:
    folder = active_folder()
    ok, msg = client.cmd_check_auth(folder.name)
    if not ok:
        raise ExtractError(msg)
    data = approved_chunks(folder)
    out = extraction_dir(folder)
    out.mkdir(exist_ok=True)
    old = sorted(out.glob("batch-*.json"))
    if old and not force:
        raise ExtractError(f"extraction/ already has {len(old)} files; rerun with --force to plan again "
                           "(earlier results are removed).")
    for p in old:
        p.unlink()
    batches = make_batches(data["chunks"], max_chunks, max_chars)
    for i, batch in enumerate(batches, start=1):
        doc = {"schema_version": 1, "batch": f"{i:02d}", "document_id": data["document"]["id"],
               "language": data["document"]["language"], "chunks": batch}
        problems = errors(doc, "batch.schema.json")
        if problems:
            raise ExtractError(f"batch-{i:02d} would be invalid: {problems[:3]}")
        write(out / f"batch-{i:02d}.json", doc)
    state.set_stage(folder, "extract")
    sizes = ", ".join(f"{i:02d}: {len(b)}" for i, b in enumerate(batches, start=1))
    return (f"{len(data['chunks'])} chunks in {len(batches)} batches ({sizes}).\n"
            f"Folder: {out}\n"
            f"Next: one req-extractor per batch, in parallel; each writes extraction/batch-NN.result.json.")


# --- check --------------------------------------------------------------------------------


def check_batch(batch_path: Path) -> list[str]:
    batch = load(batch_path)
    nn = batch["batch"]
    result_path = batch_path.with_name(f"batch-{nn}.result.json")
    if not result_path.exists():
        return ["missing result"]
    try:
        result = load(result_path)
    except ValueError as exc:
        return [f"not valid JSON ({exc})"]
    problems = errors(result, "extracted-batch.schema.json")
    if problems:
        return problems[:5]
    out = []
    if result["batch"] != nn:
        out.append(f"batch is {result['batch']}, expected {nn}")
    ids = {c["id"] for c in batch["chunks"]}
    known_ph = set().union(*(placeholders(c["text"] + " " + c["section"]) for c in batch["chunks"]))
    used: set[str] = set()
    seen_ids: set[str] = set()
    for r in result["requirements"]:
        if not r["id"].startswith(f"B{nn}-"):
            out.append(f"{r['id']}: ids of this batch start with B{nn}-")
        if r["id"] in seen_ids:
            out.append(f"{r['id']}: repeated id")
        seen_ids.add(r["id"])
        for c in r["sources"]:
            if c not in ids:
                out.append(f"{r['id']}: source {c} is not in this batch")
        used.update(r["sources"])
        for ph in placeholders(" ".join([r["statement"], r["actor"] or "", *r["acceptance"]])) - known_ph:
            out.append(f"{r['id']}: placeholder {ph} does not appear in the batch")
    skipped = {s["chunk"] for s in result["skipped"]}
    for c in sorted(skipped - ids):
        out.append(f"skipped {c} is not in this batch")
    for c in sorted(ids - used - skipped):
        out.append(f"{c}: neither a source nor skipped")
    for q in result["questions"]:
        for ref in q["about"]:
            if ref.startswith("C-") and ref not in ids:
                out.append(f"question about {ref}, which is not in this batch")
            if ref.startswith("B") and ref not in seen_ids:
                out.append(f"question about {ref}, which is not a requirement of this batch")
    return out


def cmd_check(record: bool = True) -> tuple[bool, str]:
    folder = active_folder()
    batches = sorted(extraction_dir(folder).glob("batch-[0-9][0-9].json"))
    if not batches:
        raise ExtractError("No batches. Run `python scripts/extract.py plan` first.")
    lines, redo = [], []
    for b in batches:
        problems = check_batch(b)
        nn = b.stem.split("-")[1]
        if problems:
            redo.append(nn)
            lines.append(f"batch {nn}: FAIL")
            lines += [f"  - {p}" for p in problems]
        else:
            n = len(load(b.with_name(f"batch-{nn}.result.json"))["requirements"])
            lines.append(f"batch {nn}: OK ({n} requirements)")
    if redo:
        lines.append(f"Redo batches: {', '.join(redo)} (each at most once more; then stop and tell the consultant).")
        return False, "\n".join(lines)
    if record:
        state.set_stage(folder, "consolidate")
    lines.append("All batches OK. Next: req-consolidator writes requisitos/functional-requirements.json.")
    return True, "\n".join(lines)


# --- finalize -----------------------------------------------------------------------------


def extracted(folder: Path) -> dict[str, dict]:
    out = {}
    for p in sorted(extraction_dir(folder).glob("batch-[0-9][0-9].result.json")):
        for r in load(p)["requirements"]:
            out[r["id"]] = r
    return out


def cmd_finalize(record: bool = True) -> tuple[bool, str]:
    """With record=False (deliver.py status), only checks: the run's stage is left alone."""
    folder = active_folder()
    ok, msg = cmd_check(record)
    if not ok:
        return False, msg
    chunks = approved_chunks(folder)
    path = req_dir(folder) / "functional-requirements.json"
    if not path.exists():
        raise ExtractError("No functional-requirements.json yet; req-consolidator writes it.")
    problems = [f"functional-requirements.json: {p}" for p in errors(load(path), "functional-requirements.schema.json")]
    if not problems:
        problems = trace(folder, upto="fr")
    fr = load(path) if not problems else None
    if fr is not None:
        local = extracted(folder)
        chunk_text = {c["id"]: c["text"] + " " + c["section"] for c in chunks["chunks"]}
        known_ph = set().union(*(placeholders(t) for t in chunk_text.values()))
        accounted: dict[str, str] = {}
        questions = {q["id"]: q for q in fr["questions"]}
        answered = {qid for qid, q in questions.items() if q["answer"]}
        fr_ids = {r["id"] for r in fr["requirements"]}
        fr_sources = {r["id"]: set(r["sources"]) for r in fr["requirements"]}
        for r in fr["requirements"]:
            merged = r.get("merged_from") or []
            answers = r.get("from_answers") or []
            if not merged and not answers:
                problems.append(f"{r['id']}: comes from no extractor item (merged_from) and no answer (from_answers)")
            for qid in answers:
                if qid not in answered:
                    problems.append(f"{r['id']}: from_answers {qid} is not an answered question")
            if answers and not merged:
                # A requirement born of an answer points at what the question was about.
                allowed = set()
                for qid in answers:
                    for ref in questions.get(qid, {}).get("about", []):
                        allowed |= {ref} if ref.startswith("C-") else fr_sources.get(ref, set())
                extra = set(r["sources"]) - allowed
                if extra:
                    problems.append(f"{r['id']}: sources {', '.join(sorted(extra))} are not what "
                                    f"{', '.join(answers)} was about")
            for lid in merged:
                if lid not in local:
                    problems.append(f"{r['id']}: merged_from {lid} is not an extractor requirement")
                elif lid in accounted:
                    problems.append(f"{lid}: merged into {accounted[lid]} and {r['id']}")
                else:
                    accounted[lid] = r["id"]
                    missing = set(local[lid]["sources"]) - set(r["sources"])
                    if missing:
                        problems.append(f"{r['id']}: lost the sources {', '.join(sorted(missing))} of {lid}")
            text = " ".join([r["statement"], r.get("actor") or "", *r.get("acceptance", [])])
            for ph in placeholders(text) - known_ph:
                problems.append(f"{r['id']}: placeholder {ph} is not in the document")
        for qid in sorted(answered):
            q = questions[qid]
            if "applied_to" not in q:
                problems.append(f"{qid} was answered but not applied yet: run the reconsolidation "
                                "(`python scripts/extract.py reconsolidate`, then req-consolidator)")
            for rid in q.get("applied_to", []):
                if rid not in fr_ids:
                    problems.append(f"{qid}: applied_to {rid} is not a requirement")
        previous = extraction_dir(folder) / "functional-requirements.previous.json"
        if previous.exists():
            before = load(previous)
            for r in before["requirements"]:
                if r["id"] not in fr_ids:
                    problems.append(f"{r['id']} disappeared in the reconsolidation; requirement ids stay stable")
            for q in before["questions"]:
                now = questions.get(q["id"])
                if now is None:
                    problems.append(f"{q['id']} disappeared in the reconsolidation")
                elif q["answer"] and now["answer"] != q["answer"]:
                    problems.append(f"{q['id']}: the consultant's answer was changed; answers are the consultant's")
        for d in fr.get("dropped", []):
            if d["id"] not in local:
                problems.append(f"dropped {d['id']} is not an extractor requirement")
            elif d["id"] in accounted:
                problems.append(f"{d['id']}: both merged and dropped")
            else:
                accounted[d["id"]] = "dropped"
        for lid in sorted(set(local) - set(accounted)):
            problems.append(f"{lid}: neither merged into a requirement nor dropped with a reason")
    if problems:
        return False, "functional-requirements.json: FAIL\n" + "\n".join(f"  - {p}" for p in problems)
    if record:
        state.set_stage(folder, "design")
    open_q = [q for q in fr["questions"] if not q["answer"]]
    from_answers = [r["id"] for r in fr["requirements"] if r.get("from_answers")]
    return True, (f"functional-requirements.json: OK. {len(fr['requirements'])} requirements, "
                  f"{len(fr['conflicts'])} conflicts, {len(open_q)} open questions, "
                  f"{len(fr.get('dropped', []))} dropped"
                  + (f", {len(from_answers)} from the consultant's answers ({', '.join(from_answers)})" if from_answers else "")
                  + ".\nThe consultant answers the questions and resolves the conflicts; then /design.")


# --- answers (M3.1) ----------------------------------------------------------------------


def pending_answers(fr: dict) -> list[str]:
    return [q["id"] for q in fr["questions"] if q["answer"] and "applied_to" not in q]


def answer_problems(folder: Path, fr: dict) -> list[str]:
    """G2 for the consultant's own text: answers go to the model, so they must be anonymised too.
    Only question ids are printed, never what was found."""
    from delivery.anonymize import PATTERNS, TermsError, parse_terms, term_regex

    terms_path = folder / "privado" / "termos.txt"
    try:
        terms = parse_terms(terms_path.read_text(encoding="utf-8-sig")) if terms_path.exists() else []
    except TermsError:
        terms = []
    rules = [rx for _, rx in PATTERNS] + [term_regex(term) for _, term in terms]
    out = []
    for q in fr["questions"]:
        text = PLACEHOLDER.sub(" ", q["answer"] or "")
        if any(rx.search(text) for rx in rules):
            out.append(f"G2: the answer to {q['id']} contains a client name, e-mail, document number, phone or "
                       "address. Write it with the placeholders of the text ([PESSOA_1], [EMPRESA_1]) or with roles.")
    return out


def cmd_reconsolidate() -> str:
    folder = active_folder()
    path = req_dir(folder) / "functional-requirements.json"
    if not path.exists():
        raise ExtractError("No functional-requirements.json yet: run the extraction first.")
    ok, msg = cmd_check()
    if not ok:
        raise ExtractError(msg)
    fr = load(path)
    pending = pending_answers(fr)
    if not pending:
        raise ExtractError("No answered question waits to be applied. Nothing to reconsolidate.")
    problems = answer_problems(folder, fr)
    if problems:
        raise ExtractError("\n".join(problems))
    write(extraction_dir(folder) / "functional-requirements.previous.json", fr)
    state.set_stage(folder, "consolidate")
    return (f"Answers to apply: {', '.join(pending)}.\n"
            f"Folder: {req_dir(folder)}\n"
            "Next: one req-consolidator with `Mode: reconsolidate`; then `python scripts/extract.py finalize`.")


def cmd_status() -> str:
    folder = active_folder()
    req = req_dir(folder)
    chunks = req / "chunks.json"
    if not chunks.exists():
        return "Next: the consultant reads and anonymises the document (ingest.py read, then approve)."
    if (load(chunks).get("anonymization") or {}).get("status") != "approved":
        return "Next: the consultant reviews privado/revisao.md and runs ingest.py approve."
    batches = sorted(extraction_dir(folder).glob("batch-[0-9][0-9].json")) if extraction_dir(folder).exists() else []
    if not batches:
        return "Next: extraction (plan, then the extractors)."
    missing = [b.stem.split("-")[1] for b in batches if not b.with_name(b.stem + ".result.json").exists()]
    if missing:
        return f"Next: extractors for batches {', '.join(missing)} (then check)."
    fr_path = req / "functional-requirements.json"
    if not fr_path.exists():
        return "Next: check, then req-consolidator."
    fr = load(fr_path)
    pending = pending_answers(fr)
    if pending:
        return (f"Answered questions not applied yet: {', '.join(pending)}.\n"
                "Next: python scripts/extract.py reconsolidate, then req-consolidator (Mode: reconsolidate).")
    ok, msg = cmd_finalize()
    return ("Requirements are final.\n" if ok else "Requirements need attention:\n") + msg


# --- score --------------------------------------------------------------------------------


def score(fr: dict, chunks: dict, expected: dict) -> tuple[list[dict], list[str]]:
    rows, missing = [], []
    for exp in expected["requirements"]:
        needle = fold(exp["source_contains"])
        origin = {c["id"] for c in chunks["chunks"] if needle in fold(c["text"])}
        if not origin:
            missing.append(f"{exp['id']}: no chunk contains '{exp['source_contains']}' (expected file out of date?)")
            continue
        hits = [r for r in fr["requirements"] if set(r["sources"]) & origin
                and any(fold(k) in fold(r["statement"] + " " + " ".join(r.get("acceptance", [])))
                        for k in exp["keywords"])]
        rows.append({"id": exp["id"], "what": exp["what"], "origin": sorted(origin),
                     "found": [r["id"] for r in hits]})
        if not hits:
            missing.append(f"{exp['id']}: not found ({exp['what']}; source {', '.join(sorted(origin))})")
    return rows, missing


def cmd_score(expected_path: str) -> tuple[bool, str]:
    folder = active_folder()
    chunks = approved_chunks(folder)
    fr = load(req_dir(folder) / "functional-requirements.json")
    expected = json.loads(Path(expected_path).read_text(encoding="utf-8"))
    rows, missing = score(fr, chunks, expected)
    lines = ["| Expected | Requirement | Origin | Found as |", "| --- | --- | --- | --- |"]
    lines += [f"| {r['id']} | {r['what']} | {', '.join(r['origin'])} | {', '.join(r['found']) or 'NOT FOUND'} |"
              for r in rows]
    found = sum(1 for r in rows if r["found"])
    lines.append("")
    lines.append(f"Recall: {found}/{len(expected['requirements'])} expected requirements found with their origin; "
                 f"{len(fr['requirements'])} requirements extracted in all.")
    lines += missing
    return not missing, "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Extraction and consolidation, exact parts (see docstring).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--max-chunks", type=int, default=MAX_CHUNKS)
    p.add_argument("--max-chars", type=int, default=MAX_CHARS)
    p.add_argument("--force", action="store_true")
    sub.add_parser("check")
    sub.add_parser("finalize")
    sub.add_parser("status")
    sub.add_parser("reconsolidate")
    s = sub.add_parser("score")
    s.add_argument("--expected", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "plan":
            print(cmd_plan(args.max_chunks, args.max_chars, args.force))
            return 0
        if args.cmd == "status":
            print(cmd_status())
            return 0
        if args.cmd == "reconsolidate":
            print(cmd_reconsolidate())
            return 0
        if args.cmd == "check":
            ok, msg = cmd_check()
        elif args.cmd == "finalize":
            ok, msg = cmd_finalize()
        else:
            ok, msg = cmd_score(args.expected)
        print(msg)
        return 0 if ok else 1
    except (ExtractError, client.ClientError) as exc:
        print(f"[extract] {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"[extract] setup error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
