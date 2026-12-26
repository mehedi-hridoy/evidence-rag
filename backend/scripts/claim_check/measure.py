"""Count false warnings and missed errors of the claim check (ADR-0055, ADR-0064).

    uv run python scripts/claim_check/measure.py nli|mnli [wrapped]

``wrapped`` breaks the passages into 75-character lines first, as a PDF page does.

``claims.jsonl``: hand-written claims, each correct one with an altered twin. Written by an agent
and used to choose the method, so the counts are optimistic. Needs the ``model`` extra.
"""

import json
import sys
import textwrap
from pathlib import Path
from uuid import UUID

from evidencerag.adapters.verifiers.entailment import MnliEntailment, NliEntailment
from evidencerag.core.verification import verify_claims
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim

HERE = Path(__file__).resolve().parent
CHUNK = ChunkId(UUID(int=1))


def as_printed(passage: str) -> str:
    lines = (textwrap.wrap(line, 75) or [""] for line in passage.split("\n"))
    return "\n".join(part for line in lines for part in line)


def main(model: str, wrapped: bool) -> None:
    scorer = {"nli": NliEntailment, "mnli": MnliEntailment}[model]()
    calls = 0

    def entail(premise: str, hypothesis: str) -> float:
        nonlocal calls
        calls += 1
        return scorer(premise, hypothesis)

    def supported(passage: str, text: str) -> bool:
        claim = Claim(sentence_idx=0, text=text, cited=(CHUNK,), marker_count=1)
        return verify_claims([claim], {CHUNK: passage}, entail)[0].verdict == "supported"

    rows = [json.loads(line) for line in (HERE / "claims.jsonl").read_text().splitlines()]
    for name in ("tuning", "selection"):
        chosen = [r for r in rows if r["set"] == name and r["model"] == model]
        calls = 0
        flagged, passed = [], []
        for r in chosen:
            p = r["passage"]
            if isinstance(p, dict):
                p = (HERE.parents[2] / p["file"]).read_text()[p["start"] : p["end"]]
            if wrapped:
                p = as_printed(p)
            if not supported(p, r["correct"]):
                flagged.append(r["correct"])
            if supported(p, r["altered"]):
                passed.append(r["altered"])
        print(
            f"{model} {name}: {len(chosen)} pairs, {len(flagged)} correct flagged, "
            f"{len(passed)} altered passed, {calls} model calls"
        )
        print("  flagged:", flagged)
        print("  passed:", passed, flush=True)


if __name__ == "__main__":
    main(sys.argv[1], "wrapped" in sys.argv[2:])
