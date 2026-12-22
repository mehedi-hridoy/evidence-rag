#!/usr/bin/env python3
"""Print the sentences of a corpus B file that contain a pattern (helper for golden drafting).

python3 scripts/corpus_b_find.py en/dhaka.md "founded in" [max]
"""

import re
import sys
from pathlib import Path

CORPUS = Path(__file__).resolve().parent.parent / "corpus" / "bangladesh-wiki"
SPLIT = re.compile(r"(?<=[.!?।])\s+")


def sentences(text: str) -> list[str]:
    out = []
    for para in text.split("\n\n"):
        out.extend(s for s in SPLIT.split(para) if s.strip())
    return out


if __name__ == "__main__":
    doc, pat = sys.argv[1], sys.argv[2]
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    text = (CORPUS / doc).read_text(encoding="utf-8")
    hits = [s for s in sentences(text) if re.search(pat, s)]
    for s in hits[:limit]:
        print("-", s[:400])
    print(f"({len(hits)} hits)")
