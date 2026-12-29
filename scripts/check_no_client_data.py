#!/usr/bin/env python3
"""G1 in CI: nothing that looks like client data is committed.

    python scripts/check_no_client_data.py            # every file git tracks
    python scripts/check_no_client_data.py FILE ...   # only these files

Fails (exit 1) on:
  - any path under clientes/ or a local config (delivery.local.json);
  - office or PDF documents (.docx .doc .pdf .xlsx .xls .pptx) outside examples/;
  - a CPF or CNPJ with valid check digits;
  - an e-mail address outside the example domains.

It is a net, not a proof: names cannot be found by pattern. Client folders
live outside every repository, which is the real protection.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DOC_EXT = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".pptx"}
FORBIDDEN_PATHS = (re.compile(r"(^|/)clientes/"), re.compile(r"(^|/)delivery\.local\.json$"))
CPF = re.compile(r"(?<![\d.])(\d{3})\.?(\d{3})\.?(\d{3})-?(\d{2})(?![\d.])")
CNPJ = re.compile(r"(?<![\d.])(\d{2})\.?(\d{3})\.?(\d{3})/?(\d{4})-?(\d{2})(?![\d.])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
SAFE_DOMAINS = re.compile(r"(^|\.)(example\.(com|org|net)|example|test|invalid|localhost|"
                          r"users\.noreply\.github\.com|anthropic\.com)$", re.I)
TEXT_LIMIT = 2_000_000


def cpf_valid(digits: str) -> bool:
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for n in (9, 10):
        s = sum(int(d) * w for d, w in zip(digits[:n], range(n + 1, 1, -1)))
        if (s * 10 % 11) % 10 != int(digits[n]):
            return False
    return True


def cnpj_valid(digits: str) -> bool:
    if len(digits) != 14 or len(set(digits)) == 1:
        return False
    weights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    for n in (12, 13):
        w = weights if n == 12 else [6] + weights
        r = sum(int(d) * k for d, k in zip(digits[:n], w)) % 11
        if (0 if r < 2 else 11 - r) != int(digits[n]):
            return False
    return True


def scan_text(text: str) -> list[str]:
    out = []
    for m in CPF.finditer(text):
        if cpf_valid("".join(m.groups())):
            out.append(f"looks like a CPF: {m.group(0)[:3]}***")
    for m in CNPJ.finditer(text):
        if cnpj_valid("".join(m.groups())):
            out.append(f"looks like a CNPJ: {m.group(0)[:2]}***")
    for m in EMAIL.finditer(text):
        if not SAFE_DOMAINS.search(m.group(1)):
            out.append(f"e-mail outside the example domains: ***@{m.group(1)}")
    return out


def scan_file(rel: str, path: Path) -> list[str]:
    rel = rel.replace("\\", "/")
    out = [f"{rel}: client folders and local config never go to git" for p in FORBIDDEN_PATHS if p.search(rel)]
    if Path(rel).suffix.lower() in DOC_EXT and not rel.startswith("examples/"):
        out.append(f"{rel}: documents go to git only as fictitious examples under examples/")
    if path.is_file() and path.stat().st_size <= TEXT_LIMIT:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            return out
        out += [f"{rel}: {p}" for p in scan_text(text)]
    return out


def tracked_files() -> list[str]:
    res = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
    return [f for f in res.stdout.decode("utf-8").split("\0") if f]


def main(argv: list[str]) -> int:
    files = argv or tracked_files()
    problems = []
    for f in files:
        p = Path(f)
        rel = str(p.relative_to(ROOT)) if p.is_absolute() and ROOT in p.parents else f
        problems += scan_file(rel, ROOT / rel if not p.is_absolute() else p)
    if problems:
        print("G1: possible client data in the repository:")
        print("\n".join(f"  - {x}" for x in problems))
        return 1
    print(f"G1: no client data found in {len(files)} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
