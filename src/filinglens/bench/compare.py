"""Paired comparisons per assistant and task type (SPEC §9.6 "Score and decide").

Each assistant is compared only with its own controls: C-A (total benefit), B-A
(extraction and search) and C-B (comparison and history tools). For one contrast and
metric:

1. Runs of the other run class, runs with protocol deviations and unscorable runs are
   set aside and listed in ``run_exclusions``.
2. Per question and condition, the metric is averaged over the repeats whose value is
   known. A question/condition with no valid scored run, or with only unknown or
   not-applicable values, has no value.
3. Only questions where both conditions have a value enter the comparison; every other
   question is listed with the reason. Unknown is never replaced with zero.
4. The paired difference is the mean over questions of (treatment - control). Its
   uncertainty is a percentile bootstrap that resamples *questions* with replacement
   (repeats were already averaged inside each question), with a NumPy generator seeded
   from the manifest's ``bootstrap_seed`` and the cell's name, so results do not depend
   on iteration order. With fewer than two questions no interval is reported.

Live runs and static replay are never mixed: ``run_class="live"`` compares
``live_no_tools`` A with ``live_mcp`` B and C; ``run_class="static_replay"`` is the
diagnostic. No thresholds or decisions are applied here.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from filinglens.bench.blind import UnblindedRow
from filinglens.bench.manifest import Manifest
from filinglens.bench.score import METRICS, NA, UNKNOWN

CONTRASTS: tuple[tuple[str, str], ...] = (("C", "A"), ("B", "A"), ("C", "B"))
RUN_CLASSES = ("live", "static_replay")
ALL_TASKS = "all"


class CompareError(Exception):
    """The inputs cannot be compared."""


@dataclass(frozen=True, slots=True)
class Exclusion:
    question_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class CellValue:
    """A question/condition mean over known repeats, or the reason there is none."""

    value: float | None
    repeats_used: int
    repeats_unknown: int
    reason: str


@dataclass(frozen=True, slots=True)
class PairedResult:
    assistant: str
    task_type: str
    metric: str
    contrast: str
    higher_is_better: bool
    n: int
    mean_treatment: float | None
    mean_control: float | None
    mean_diff: float | None
    ci_low: float | None
    ci_high: float | None
    partial_repeats: int
    unavailable: str
    excluded: tuple[Exclusion, ...]


@dataclass(frozen=True, slots=True)
class Report:
    study_id: str
    synthetic: bool
    manifest_hash: str
    run_class: str
    bootstrap_seed: int
    bootstrap_resamples: int
    ci_level: float
    run_exclusions: tuple[tuple[str, str], ...]
    results: tuple[PairedResult, ...]

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def cell_seed(base: int, *parts: str) -> int:
    text = "|".join([str(base), *parts])
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def bootstrap_ci(
    diffs: list[float], *, seed: int, resamples: int, level: float
) -> tuple[float, float] | None:
    """Percentile bootstrap of the mean; each element is one question's difference."""
    if len(diffs) < 2:
        return None
    d = np.asarray(diffs, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(resamples, len(d)))
    means = d[idx].mean(axis=1)
    alpha = (1.0 - level) / 2.0
    low, high = np.quantile(means, [alpha, 1.0 - alpha])
    return float(low), float(high)


def cell_value(rows: list[UnblindedRow], metric: str, condition: str) -> CellValue:
    if not rows:
        return CellValue(None, 0, 0, f"no valid scored run for {condition}")
    values = [r.metrics.get(metric, UNKNOWN) for r in rows]
    known = [float(v) for v in values if not isinstance(v, str)]
    if not known:
        kind = "not applicable" if all(v == NA for v in values) else "unknown"
        return CellValue(None, 0, len(values), f"{metric} {kind} for {condition}")
    return CellValue(sum(known) / len(known), len(known), len(values) - len(known), "")


def _run_exclusion(row: UnblindedRow, run_class: str) -> str | None:
    if row.run_class != run_class:
        return f"run class {row.run_class}"
    if not row.valid:
        return "protocol deviations: " + "; ".join(row.deviations)
    if row.status != "scored":
        return "unscorable"
    return None


def compare(manifest: Manifest, rows: list[UnblindedRow], run_class: str = "live") -> Report:
    if run_class not in RUN_CLASSES:
        raise CompareError(f"run_class must be one of {RUN_CLASSES}")
    run_exclusions: list[tuple[str, str]] = []
    # (assistant, condition, question) -> usable rows
    usable: dict[tuple[str, str, str], list[UnblindedRow]] = defaultdict(list)
    for row in rows:
        if row.assistant not in manifest.assistants:
            raise CompareError(f"row {row.run_id} names unknown assistant {row.assistant}")
        reason = _run_exclusion(row, run_class)
        if reason is None:
            usable[(row.assistant, row.condition, row.question_id)].append(row)
        elif row.run_class == run_class:
            run_exclusions.append((row.run_id, reason))

    task_groups = [(ALL_TASKS, list(manifest.questions))] + [
        (t, [q for q in manifest.questions if q.task_type == t]) for t in manifest.task_types
    ]
    results: list[PairedResult] = []
    a = manifest.analysis
    for aid in sorted(manifest.assistants):
        assistant = manifest.assistants[aid]
        for task_type, questions in task_groups:
            if not questions:
                continue
            for metric, higher in METRICS.items():
                for treat, ctrl in CONTRASTS:
                    contrast = f"{treat}-{ctrl}"
                    missing = [
                        f"condition {c} unavailable: {assistant.conditions[c].reason}"
                        for c in (treat, ctrl)
                        if not assistant.conditions[c].available
                    ]
                    if missing:
                        results.append(
                            PairedResult(
                                aid, task_type, metric, contrast, higher, 0, None, None,
                                None, None, None, 0, "; ".join(missing), (),
                            )
                        )  # fmt: skip
                        continue
                    diffs: list[float] = []
                    treat_vals: list[float] = []
                    ctrl_vals: list[float] = []
                    excluded: list[Exclusion] = []
                    partial = 0
                    for q in questions:
                        tv = cell_value(usable[(aid, treat, q.id)], metric, treat)
                        cv = cell_value(usable[(aid, ctrl, q.id)], metric, ctrl)
                        if tv.value is None or cv.value is None:
                            reason = "; ".join(r for r in (tv.reason, cv.reason) if r)
                            excluded.append(Exclusion(q.id, reason))
                            continue
                        partial += int(tv.repeats_unknown > 0) + int(cv.repeats_unknown > 0)
                        treat_vals.append(tv.value)
                        ctrl_vals.append(cv.value)
                        diffs.append(tv.value - cv.value)
                    n = len(diffs)
                    ci = bootstrap_ci(
                        diffs,
                        seed=cell_seed(a.bootstrap_seed, aid, task_type, metric, contrast),
                        resamples=a.bootstrap_resamples,
                        level=a.ci_level,
                    )
                    results.append(
                        PairedResult(
                            assistant=aid,
                            task_type=task_type,
                            metric=metric,
                            contrast=contrast,
                            higher_is_better=higher,
                            n=n,
                            mean_treatment=sum(treat_vals) / n if n else None,
                            mean_control=sum(ctrl_vals) / n if n else None,
                            mean_diff=sum(diffs) / n if n else None,
                            ci_low=ci[0] if ci else None,
                            ci_high=ci[1] if ci else None,
                            partial_repeats=partial,
                            unavailable="",
                            excluded=tuple(excluded),
                        )
                    )
    return Report(
        study_id=manifest.study_id,
        synthetic=manifest.synthetic,
        manifest_hash=manifest.manifest_hash,
        run_class=run_class,
        bootstrap_seed=a.bootstrap_seed,
        bootstrap_resamples=a.bootstrap_resamples,
        ci_level=a.ci_level,
        run_exclusions=tuple(sorted(run_exclusions)),
        results=tuple(results),
    )


def _num(value: float | None) -> str:
    return "unknown" if value is None else f"{value:+.3f}"


def format_report(report: Report, *, task_type: str = ALL_TASKS) -> list[str]:
    """Text summary for one task type (default: all questions)."""
    lines: list[str] = []
    if report.synthetic:
        lines.append("SYNTHETIC DATA: these numbers test the tooling and measure nothing.")
    if report.run_class == "static_replay":
        lines.append("STATIC REPLAY DIAGNOSTIC: not MCP runs; never compare with live runs.")
    lines.append(
        f"study {report.study_id}  manifest {report.manifest_hash[:12]}  "
        f"run class {report.run_class}  bootstrap {report.bootstrap_resamples} "
        f"resamples over questions, seed {report.bootstrap_seed}, "
        f"{int(report.ci_level * 100)}% interval"
    )
    lines.append(f"runs set aside: {len(report.run_exclusions)}")
    for run_id, reason in report.run_exclusions:
        lines.append(f"  {run_id}: {reason}")
    current = None
    for r in report.results:
        if r.task_type != task_type:
            continue
        if r.assistant != current:
            current = r.assistant
            lines.append(f"\nassistant {r.assistant}, task type {task_type}")
            lines.append(f"  {'metric':<24}{'contrast':<9}{'n':>4} {'diff':>9}  interval")
        if r.unavailable:
            lines.append(f"  {r.metric:<24}{r.contrast:<9}   - unavailable ({r.unavailable})")
            continue
        ci = f"[{_num(r.ci_low)}, {_num(r.ci_high)}]" if r.ci_low is not None else "none (n < 2)"
        direction = "higher better" if r.higher_is_better else "lower better"
        lines.append(
            f"  {r.metric:<24}{r.contrast:<9}{r.n:>4} {_num(r.mean_diff):>9}  {ci}  "
            f"({direction}; {len(r.excluded)} questions excluded)"
        )
    return lines
