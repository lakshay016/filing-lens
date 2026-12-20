from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from filinglens.bench.blind import UnblindedRow
from filinglens.bench.compare import (
    PairedResult,
    Report,
    bootstrap_ci,
    cell_seed,
    compare,
    format_report,
)
from filinglens.bench.manifest import Manifest
from filinglens.bench.score import NA, UNKNOWN

from .synth import frozen_manifest, row

R = "must_see_recall"


@pytest.fixture
def manifest(tmp_path: Path) -> Manifest:
    # Q01 syn_control, Q02 syn_add, Q03 syn_control; repeats = 2
    return frozen_manifest(tmp_path, questions=3)[1]


def hand_rows() -> list[UnblindedRow]:
    """Hand-computed case.

    Question means over repeats (must_see_recall):
        Q01  A (0.5+0.5)/2 = 0.50   B (0.5+1.0)/2 = 0.75   C (1.0+1.0)/2 = 1.00
        Q02  A (0.0+0.5)/2 = 0.25   B 0.5 (repeat 2 unknown) C (1.0+0.5)/2 = 0.75
        Q03  A 1.00                 B none valid            C 1.00
    C-A diffs 0.5, 0.5, 0.0 -> mean 1/3, n 3
    B-A diffs 0.25, 0.25    -> mean 0.25, n 2 (Q03 excluded), zero-width interval
    C-B diffs 0.25, 0.25    -> mean 0.25, n 2
    """
    t = {"SYN-Q01": "syn_control", "SYN-Q02": "syn_add", "SYN-Q03": "syn_control"}

    def r(c: str, q: str, rep: int, v: float | str, **kw: object) -> UnblindedRow:
        return row(c, q, rep, task_type=t[q], cost_usd=UNKNOWN, **{R: v}, **kw)

    return [
        r("A", "SYN-Q01", 1, 0.5), r("A", "SYN-Q01", 2, 0.5),
        r("B", "SYN-Q01", 1, 0.5), r("B", "SYN-Q01", 2, 1.0),
        r("C", "SYN-Q01", 1, 1.0), r("C", "SYN-Q01", 2, 1.0),
        r("A", "SYN-Q02", 1, 0.0), r("A", "SYN-Q02", 2, 0.5),
        r("B", "SYN-Q02", 1, 0.5), r("B", "SYN-Q02", 2, UNKNOWN),
        r("C", "SYN-Q02", 1, 1.0), r("C", "SYN-Q02", 2, 0.5),
        r("A", "SYN-Q03", 1, 1.0), r("A", "SYN-Q03", 2, 1.0),
        r("B", "SYN-Q03", 1, 1.0, valid=False), r("B", "SYN-Q03", 2, 1.0, status="unscorable"),
        r("C", "SYN-Q03", 1, 1.0), r("C", "SYN-Q03", 2, 1.0),
        r("C", "SYN-Q01", 1, 0.0, run_type="static_replay"),
    ]  # fmt: skip


def pick(report: Report, contrast: str, metric: str = R, task: str = "all",
         assistant: str = "syn_x") -> PairedResult:  # fmt: skip
    (res,) = [
        x for x in report.results
        if (x.assistant, x.task_type, x.metric, x.contrast) == (assistant, task, metric, contrast)
    ]  # fmt: skip
    return res


def test_hand_computed_paired_differences(manifest: Manifest) -> None:
    rep = compare(manifest, hand_rows())
    ca = pick(rep, "C-A")
    assert ca.n == 3
    assert ca.mean_diff == pytest.approx(1 / 3)
    assert ca.mean_treatment == pytest.approx((1.0 + 0.75 + 1.0) / 3)
    assert ca.mean_control == pytest.approx((0.5 + 0.25 + 1.0) / 3)
    assert ca.excluded == ()
    assert ca.higher_is_better

    ba = pick(rep, "B-A")
    assert (ba.n, ba.mean_diff) == (2, pytest.approx(0.25))
    assert [(e.question_id, e.reason) for e in ba.excluded] == [
        ("SYN-Q03", "no valid scored run for B")
    ]
    assert ba.partial_repeats == 1  # B on Q02 used one known repeat of two
    assert ba.ci_low == pytest.approx(0.25) and ba.ci_high == pytest.approx(0.25)

    cb = pick(rep, "C-B")
    assert (cb.n, cb.mean_diff) == (2, pytest.approx(0.25))

    # One question in the task type: a difference but no interval.
    add = pick(rep, "C-A", task="syn_add")
    assert (add.n, add.mean_diff, add.ci_low, add.ci_high) == (1, pytest.approx(0.5), None, None)


def test_run_exclusions_are_reported(manifest: Manifest) -> None:
    rep = compare(manifest, hand_rows())
    reasons = dict(rep.run_exclusions)
    assert reasons["run-syn_x-B-SYN-Q03-1-live_mcp"].startswith("protocol deviations")
    assert reasons["run-syn_x-B-SYN-Q03-2-live_mcp"] == "unscorable"
    assert len(reasons) == 2  # the static replay run is another class, not an exclusion


def test_unknown_metric_is_never_zero(manifest: Manifest) -> None:
    rep = compare(manifest, hand_rows())
    cost = pick(rep, "C-A", metric="cost_usd")
    assert cost.n == 0 and cost.mean_diff is None and cost.ci_low is None
    assert cost.excluded[0].reason == "cost_usd unknown for C; cost_usd unknown for A"
    # Absent metric (not in rows) also stays unknown.
    assert pick(rep, "C-A", metric="wrong_year_answers").mean_diff is None


def test_not_applicable_is_reported_as_such(manifest: Manifest) -> None:
    rows = [row("A", "SYN-Q01", **{R: NA}), row("C", "SYN-Q01", **{R: 1.0})]
    res = pick(compare(manifest, rows), "C-A")
    assert res.excluded[0].reason.startswith("must_see_recall not applicable for A")


def test_unavailable_condition_is_not_compared(manifest: Manifest) -> None:
    rep = compare(manifest, hand_rows())
    res = pick(rep, "C-A", assistant="syn_y")
    assert res.n == 0 and "condition C unavailable" in res.unavailable


def test_static_replay_is_compared_only_with_itself(manifest: Manifest) -> None:
    rep = compare(manifest, hand_rows(), run_class="static_replay")
    ca = pick(rep, "C-A")
    assert ca.n == 0
    assert all("no valid scored run for A" in e.reason for e in ca.excluded)
    assert "STATIC REPLAY DIAGNOSTIC" in "\n".join(format_report(rep))


def test_identical_pairs_give_zero_width_interval(manifest: Manifest) -> None:
    rows = [row(c, f"SYN-Q0{i}", **{R: 0.5}) for i in (1, 2, 3) for c in "AC"]
    res = pick(compare(manifest, rows), "C-A")
    assert res.n == 3
    assert res.mean_diff == 0.0 and res.ci_low == 0.0 and res.ci_high == 0.0


def test_bootstrap_is_deterministic_for_a_seed() -> None:
    diffs = [0.1, -0.2, 0.4, 0.0, 0.3]
    a = bootstrap_ci(diffs, seed=11, resamples=1000, level=0.95)
    assert a == bootstrap_ci(diffs, seed=11, resamples=1000, level=0.95)
    assert a != bootstrap_ci(diffs, seed=12, resamples=1000, level=0.95)
    assert a is not None and a[0] < np.mean(diffs) < a[1]
    assert bootstrap_ci([0.3], seed=1, resamples=100, level=0.9) is None


def test_compare_is_deterministic_and_order_independent(manifest: Manifest) -> None:
    rows = hand_rows()
    assert compare(manifest, rows) == compare(manifest, list(reversed(rows)))


def test_resampling_unit_is_the_question(manifest: Manifest) -> None:
    """Repeats are averaged first; the bootstrap resamples the 3 question means."""
    rep = compare(manifest, hand_rows())
    ca = pick(rep, "C-A")
    seed = cell_seed(manifest.analysis.bootstrap_seed, "syn_x", "all", R, "C-A")
    d = np.array([0.5, 0.5, 0.0])  # per-question differences of repeat means
    idx = np.random.default_rng(seed).integers(0, 3, size=(500, 3))
    low, high = np.quantile(d[idx].mean(axis=1), [0.05, 0.95])
    assert (ca.ci_low, ca.ci_high) == (pytest.approx(low), pytest.approx(high))

    # Adding more repeats with the same values changes nothing: n stays the question count.
    extra = [
        row("C", "SYN-Q01", 3, task_type="syn_control", cost_usd=UNKNOWN, **{R: 1.0}),
        row("C", "SYN-Q01", 4, task_type="syn_control", cost_usd=UNKNOWN, **{R: 1.0}),
    ]
    again = pick(compare(manifest, hand_rows() + extra), "C-A")
    assert (again.n, again.ci_low, again.ci_high) == (3, ca.ci_low, ca.ci_high)


def test_format_report_marks_synthetic(manifest: Manifest) -> None:
    text = "\n".join(format_report(compare(manifest, hand_rows())))
    assert text.startswith("SYNTHETIC DATA")
    assert "must_see_recall" in text and "unavailable" in text
