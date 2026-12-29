#!/usr/bin/env python3
"""Validate contract files and the traceability between them.

    python scripts/validate_contracts.py FILE ...        # each file against its schema
    python scripts/validate_contracts.py --trace FOLDER  # a client folder (or an example): the whole chain

Exit codes: 0 valid, 1 invalid.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from delivery.contracts import ContractError, trace, validate  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", metavar="FOLDER")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    problems = []
    try:
        for f in args.files:
            problems += [f"{f}: {e}" for e in validate(Path(f))]
        if args.trace:
            problems += trace(Path(args.trace))
    except ContractError as exc:
        problems.append(str(exc))
    if problems:
        print("INVALID")
        print("\n".join(f"  - {p}" for p in problems))
        return 1
    print("VALID")
    return 0


if __name__ == "__main__":
    sys.exit(main())
