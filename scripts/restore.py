#!/usr/bin/env python3
"""Put the real names back into a file for the client (M1). Human only: it opens privado/.

    python scripts/restore.py <client> <file>

<file> is a name under the client's requisitos/ (for example
solution-design.json). The result goes to entrega/<file>, which agents cannot
read (G2). Placeholders not in privado/mapa.json are left as they are and
listed, so nothing is silently wrong.

Exit codes: 0 ok, 1 refused.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import client  # noqa: E402
from delivery.anonymize import PLACEHOLDER, restore  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 1
    name, file_name = argv
    try:
        folder = client.client_dir(name)
    except client.ClientError as exc:
        print(f"[restore] {exc}", file=sys.stderr)
        return 1
    source = (folder / "requisitos" / file_name).resolve()
    if source.parent != (folder / "requisitos").resolve() or not source.is_file():
        print(f"[restore] {file_name} is not a file in requisitos/.", file=sys.stderr)
        return 1
    mapping = json.loads((folder / "privado" / "mapa.json").read_text(encoding="utf-8"))
    text = source.read_text(encoding="utf-8")
    unknown = sorted({m.group(0) for m in PLACEHOLDER.finditer(text)} - set(mapping))
    target = folder / "entrega" / source.name
    target.write_text(restore(text, mapping), encoding="utf-8")
    print(f"Restored {source.name} -> entrega/{source.name}")
    if unknown:
        print(f"Not in the map (left as they are): {', '.join(unknown)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
