"""Judge validation against labels (EVAL-8): kappa, n, CI, labeller and the trust rule.

CORE LOGIC (statistics): written by the agent under the 2026-12-12 waiver; the user may take it
over.

Input is a labels CSV (``trace_id,label``) and who made the labels. The judge's stored values
(``metric_values`` with the given ``judge_model`` and rubric version) are paired with the labels
by trace. Correctness is 3-level ordered, so its primary statistic is linear-weighted kappa
(unweighted is shown too); faithfulness is binary, plain kappa. The judge is trusted only if the
primary kappa is >= 0.6 (EVAL-8); otherwise the report says ``UNTRUSTED``. Labels made by an
agent are reported as such: they do not replace the human labels EVAL-8 asks for.
"""

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from evidencerag.adapters.storage.db import Pool
from evidencerag.core import judges as j
from evidencerag.core.evaluation import agreement as ag
from evidencerag.services.errors import InvalidInput
from evidencerag.services.judges import JUDGE_METRIC_VERSION

Labeller = Literal["human", "agent"]
TARGET_N = 60  # EVAL-8
_WORDS = {
    "correctness": {"correct": 1.0, "partial": 0.5, "incorrect": 0.0},
    "faithfulness": {"faithful": 1.0, "unfaithful": 0.0},
}
_SPECS: dict[str, tuple[str, int, tuple[float, ...], ag.Weights]] = {
    "correctness": (j.CORRECTNESS_METRIC, j.CORRECTNESS_RUBRIC_VERSION, (0.0, 0.5, 1.0), "linear"),
    "faithfulness": (j.FAITHFULNESS_METRIC, j.FAITHFULNESS_RUBRIC_VERSION, (0.0, 1.0), "none"),
}


@dataclass(frozen=True, slots=True)
class AgreementReport:
    metric: str  # "correctness" | "faithfulness"
    judge_model: str
    rubric_version: int
    labeller: Labeller
    n: int  # pairs used
    n_labels: int  # rows in the CSV
    unjudged: int  # labelled traces with no (or a not-applicable) judge value
    primary: ag.KappaResult
    unweighted: ag.KappaResult | None  # shown for correctness next to the weighted primary
    trusted: bool

    @property
    def warnings(self) -> list[str]:
        out = []
        if self.n < TARGET_N:
            out.append(f"n={self.n} is below the {TARGET_N} labels EVAL-8 asks for")
        if self.labeller == "agent":
            out.append("labels are agent-made, not human labels; EVAL-8 validation is provisional")
        if self.unjudged:
            out.append(f"{self.unjudged} labelled trace(s) have no usable judge value")
        return out


def parse_labels_csv(text: str, metric: str) -> list[tuple[UUID, float]]:
    """Rows of ``trace_id,label``. A label is the number (correctness 1/0.5/0, faithfulness 1/0)
    or its word. Raises ``InvalidInput`` on a missing column, bad id, bad label or duplicate."""
    if metric not in _SPECS:
        raise InvalidInput(f"unknown metric {metric!r}")
    allowed = set(_SPECS[metric][2])
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or not {"trace_id", "label"} <= set(reader.fieldnames):
        raise InvalidInput("labels CSV needs the columns trace_id and label")
    seen: dict[UUID, float] = {}
    for lineno, row in enumerate(reader, start=2):
        raw_id, raw = (row["trace_id"] or "").strip(), (row["label"] or "").strip().lower()
        try:
            trace_id = UUID(raw_id)
        except ValueError as exc:
            raise InvalidInput(f"line {lineno}: bad trace_id {raw_id!r}") from exc
        if raw in _WORDS[metric]:
            value = _WORDS[metric][raw]
        else:
            try:
                value = float(raw)
            except ValueError as exc:
                raise InvalidInput(f"line {lineno}: bad label {raw!r}") from exc
        if value not in allowed:
            raise InvalidInput(f"line {lineno}: label {raw!r} is not one of {sorted(allowed)}")
        if trace_id in seen:
            raise InvalidInput(f"line {lineno}: duplicate trace_id {trace_id}")
        seen[trace_id] = value
    if not seen:
        raise InvalidInput("labels CSV has no rows")
    return list(seen.items())


def build_report(
    *,
    metric: str,
    judge_model: str,
    labeller: Labeller,
    human: Sequence[float],
    judge: Sequence[float],
    n_labels: int,
    resamples: int = 10_000,
    seed: int = 0,
) -> AgreementReport:
    """Pure: kappa of paired labels (human = the labels, judge = the judge's values)."""
    if labeller not in ("human", "agent"):
        raise InvalidInput("labeller must be 'human' or 'agent'")
    _, version, cats, weights = _SPECS[metric]
    if not human:
        raise InvalidInput("no labelled trace has a judge value; run the judge first")
    primary = ag.kappa_with_ci(
        human,
        judge,
        categories=cats,
        weights=weights,
        resamples=resamples,
        seed=seed,
    )
    unweighted = (
        ag.kappa_with_ci(human, judge, categories=cats, resamples=resamples, seed=seed)
        if weights != "none"
        else None
    )
    return AgreementReport(
        metric=metric,
        judge_model=judge_model,
        rubric_version=version,
        labeller=labeller,
        n=len(human),
        n_labels=n_labels,
        unjudged=n_labels - len(human),
        primary=primary,
        unweighted=unweighted,
        trusted=ag.is_trusted(primary.kappa),
    )


async def judge_agreement(
    pool: Pool,
    *,
    labels: Sequence[tuple[UUID, float]],
    metric: str,
    judge_model: str,
    labeller: Labeller,
    resamples: int = 10_000,
    seed: int = 0,
) -> AgreementReport:
    metric_name, version, _, _ = _SPECS[metric]
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT trace_id, value FROM metric_values WHERE metric = %s AND metric_version = %s"
            " AND params->>'judge_model' = %s AND (params->>'rubric_version')::int = %s"
            " AND trace_id = ANY(%s) AND value IS NOT NULL",
            (metric_name, JUDGE_METRIC_VERSION, judge_model, version, [t for t, _ in labels]),
        )
        judged = {r[0]: float(r[1]) for r in await cur.fetchall()}
    pairs = [(v, judged[t]) for t, v in labels if t in judged]
    return build_report(
        metric=metric,
        judge_model=judge_model,
        labeller=labeller,
        human=[p[0] for p in pairs],
        judge=[p[1] for p in pairs],
        n_labels=len(labels),
        resamples=resamples,
        seed=seed,
    )


def _fmt(r: ag.KappaResult) -> str:
    pct = round(r.confidence * 100)
    return (
        f"{r.kappa:.3f} ({pct}% CI {r.low:.3f} to {r.high:.3f}, {r.resamples} resamples, "
        f"seed {r.seed}, n={r.n})"
    )


def format_report(r: AgreementReport) -> str:
    kind = "linear-weighted kappa" if r.primary.weights == "linear" else "kappa"
    lines = [
        f"judge:      {r.judge_model} (rubric v{r.rubric_version}, metric judge_{r.metric})",
        f"labeller:   {r.labeller}",
        f"n:          {r.n} of {r.n_labels} labels",
        f"{kind}: {_fmt(r.primary)}",
    ]
    if r.unweighted is not None:
        lines.append(f"unweighted kappa: {_fmt(r.unweighted)}")
    verdict = "trusted" if r.trusted else "UNTRUSTED"
    lines.append(f"verdict:    {verdict} (rule: {kind} >= {ag.TRUST_THRESHOLD})")
    lines.extend(f"warning:    {w}" for w in r.warnings)
    return "\n".join(lines)
