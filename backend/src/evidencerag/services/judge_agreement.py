"""Judge validation against labels (EVAL-8): kappa, n, CI, labeller and the trust rule.

CORE LOGIC (statistics): written by the agent under the 2026-12-12 waiver; the user may take it
over.

Input is a labels CSV (``trace_id,label``) and who made the labels. The judge's stored values
(``metric_values`` with the given ``judge_model`` and rubric version) are paired with the labels
by trace. The gate is the UNWEIGHTED Cohen's kappa for both metrics (EVAL-8; weighting would
inflate it): trusted only if kappa >= 0.6, otherwise ``UNTRUSTED``. For the 3-level correctness the
linear- and quadratic-weighted kappas are shown as secondary numbers. Labels made by an agent
never yield "trusted": the verdict is ``PROVISIONAL``, because they do not replace the human labels
EVAL-8 asks for.
"""

import csv
import dataclasses
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from evidencerag.adapters.storage import traces as traces_repo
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
_SPECS: dict[str, tuple[str, int, tuple[float, ...], tuple[ag.Weights, ...]]] = {
    # (metric, rubric version, ordered levels, secondary weightings)
    "correctness": (
        j.CORRECTNESS_METRIC,
        j.CORRECTNESS_RUBRIC_VERSION,
        (0.0, 0.5, 1.0),
        ("linear", "quadratic"),
    ),
    "faithfulness": (j.FAITHFULNESS_METRIC, j.FAITHFULNESS_RUBRIC_VERSION, (0.0, 1.0), ()),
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
    primary: ag.KappaResult  # unweighted Cohen's kappa: the gate
    secondary: tuple[ag.KappaResult, ...]  # weighted kappas (correctness only), not gated
    trusted: bool  # kappa >= 0.6, ignoring who labelled

    @property
    def verdict(self) -> Literal["trusted", "UNTRUSTED", "PROVISIONAL"]:
        """Agent labels never give "trusted"; a human-labelled report gates on the kappa."""
        if self.labeller == "agent":
            return "PROVISIONAL"
        return "trusted" if self.trusted else "UNTRUSTED"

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
    _, version, cats, secondary = _SPECS[metric]
    if not human:
        raise InvalidInput("no labelled trace has a judge value; run the judge first")
    primary = ag.kappa_with_ci(
        human, judge, categories=cats, weights="none", resamples=resamples, seed=seed
    )
    extra = tuple(
        ag.kappa_with_ci(human, judge, categories=cats, weights=w, resamples=resamples, seed=seed)
        for w in secondary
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
        secondary=extra,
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
        judged = await traces_repo.judge_values(
            conn,
            metric=metric_name,
            metric_version=JUDGE_METRIC_VERSION,
            judge_model=judge_model,
            rubric_version=version,
            trace_ids=[t for t, _ in labels],
        )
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
    undefined = (
        f", {r.undefined_resamples} undefined resamples dropped" if r.undefined_resamples else ""
    )
    return (
        f"{r.kappa:.3f} ({pct}% CI {r.low:.3f} to {r.high:.3f}, {r.resamples} resamples, "
        f"seed {r.seed}, n={r.n}{undefined})"
    )


def format_report(r: AgreementReport) -> str:
    lines = [
        f"judge:      {r.judge_model} (rubric v{r.rubric_version}, metric judge_{r.metric})",
        f"labeller:   {r.labeller}",
        f"n:          {r.n} of {r.n_labels} labels",
        f"kappa:      {_fmt(r.primary)}",
    ]
    lines.extend(f"{x.weights}-weighted kappa (not gated): {_fmt(x)}" for x in r.secondary)
    rule = f"rule: unweighted kappa >= {ag.TRUST_THRESHOLD}"
    if r.verdict == "PROVISIONAL":
        outcome = "would pass" if r.trusted else "would fail"
        lines.append(f"verdict:    PROVISIONAL (agent labels; {outcome} the rule; {rule})")
    else:
        lines.append(f"verdict:    {r.verdict} ({rule})")
    lines.extend(f"warning:    {w}" for w in r.warnings)
    return "\n".join(lines)


def report_json(r: AgreementReport) -> dict[str, Any]:
    """A JSON-safe dict: an undefined (NaN) number becomes ``null``."""

    def clean(v: Any) -> Any:
        if isinstance(v, float) and math.isnan(v):
            return None
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        return v

    doc = dataclasses.asdict(r) | {"verdict": r.verdict, "warnings": r.warnings}
    return dict(clean(doc))


def exit_code(r: AgreementReport) -> int:
    """0 trusted, 3 untrusted, 4 provisional (agent labels)."""
    return {"trusted": 0, "UNTRUSTED": 3, "PROVISIONAL": 4}[r.verdict]
