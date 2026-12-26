"""Rebuild the FastAPI gate subset (#170) from a checkout of fastapi at the pinned commit.

Usage: python backend/scripts/gate_subset.py <fastapi checkout>

Selection (as recorded in MANIFEST.json): every document cited by golden/fastapi/v1.jsonl plus
12 distractors: non-evidence files of 3000-12000 bytes, excluding release notes and index.md,
first 12 by sha256(path). Rewrites the .md files and MANIFEST.json; LICENSE is kept as is.
After a change, regenerate the baseline (see docs/experiments/README.md).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUBSET = ROOT / "backend/tests/baselines/fastapi_gate_subset"
GOLDEN = ROOT / "golden/fastapi/v1.jsonl"
N_DISTRACTORS = 12
MIN_BYTES, MAX_BYTES = 3000, 12000


def main(checkout: Path) -> None:
    docs = checkout / "docs/en/docs"
    old = json.loads((SUBSET / "MANIFEST.json").read_text("utf-8"))
    cited = {
        ev["doc"]
        for line in GOLDEN.read_text("utf-8").splitlines()
        if line.strip()
        for ev in json.loads(line)["evidence"]
    }
    candidates = [
        p.relative_to(docs).as_posix()
        for p in docs.rglob("*.md")
        if MIN_BYTES <= p.stat().st_size <= MAX_BYTES
        and p.name != "index.md"
        and "release-notes" not in p.name
    ]
    candidates = [c for c in candidates if c not in cited]
    candidates.sort(key=lambda c: hashlib.sha256(c.encode()).hexdigest())
    chosen = {c: "distractor" for c in candidates[:N_DISTRACTORS]}
    chosen.update({c: "evidence" for c in cited})

    for p in SUBSET.rglob("*.md"):
        p.unlink()
    files = []
    for rel in sorted(chosen):
        dst = SUBSET / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(docs / rel, dst)
        data = dst.read_bytes()
        files.append(
            {
                "path": rel,
                "role": chosen[rel],
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    old["files"] = files
    old["total_bytes"] = sum(f["size"] for f in files)
    (SUBSET / "MANIFEST.json").write_text(json.dumps(old, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
