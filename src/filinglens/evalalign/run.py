"""Score the aligner and its baselines on gold data; tune the thresholds on dev (task 1.10).

Only the ``dev`` split is evaluated here. ``select_pairs`` refuses ``split="test"``
unless the private ``_unlock_test`` argument is given, which only the single-run command
of task 1.11 may pass; no command of this task passes it. Pairs without a split are never
evaluated.

Result file ``{run_id}.json`` (``run_id = {UTC yyyymmddThhmmss}_{split}_{git short hash}``)::

    {
      "kind": "run" | "tune",
      "run_id": str, "created_utc": str, "split": "dev",
      "items": ["1A", "7"], "methods": [str, ...],
      "config": {AlignConfig fields}, "config_path": str,
      "versions": {"parser": str, "aligner": str, "idf": str},
      "git": {"commit": str, "short": str, "src_dirty": bool},
      "sample": {"path": str, "seed": int, "universe": str, "n_pairs": int},
      "bootstrap": {"unit": "pair", "n_resamples": int, "seed": int, "alpha": float},
      "pairs": [{"cik", "ticker", "old_accession", "new_accession", "fiscal_year"}],
      "results": {method: {
          "counts": {Counts fields},
          "all": {"precision", "recall", "f1", "ci": {"precision": [lo, hi], ...}},
          "non_identical": {"precision", "recall", "f1", "ci": {...}},
          "label_accuracy": float,
          "confusion": {gold label: {predicted label: n}},
          "per_pair": [{"old_accession", "new_accession", "counts", "items": {item: counts},
                        "f1_ni": float, "f1": float}],
          "disagreements": [...]            # method "full" only
      }},
      "tune": {...}                          # kind "tune" only
    }
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.align.store import group_by_item, item_plan, load_paragraphs
from filinglens.align.types import AlignConfig, Para, SimFn
from filinglens.db.models import Filing
from filinglens.evalalign import gold
from filinglens.evalalign.baselines import METHODS, predict
from filinglens.evalalign.gold import GoldEdge
from filinglens.evalalign.metrics import (
    DEFAULT_ALPHA,
    DEFAULT_RESAMPLES,
    DEFAULT_SEED,
    Counts,
    PredEdge,
    bootstrap_ci,
    confusion_item,
    confusion_table,
    count_item,
    gold_key,
    label_accuracy,
    scores,
    sum_counts,
)
from filinglens.evalalign.sample import SampleError, SamplePair, read_sample
from filinglens.versions import ALIGNER_VERSION, PARSER_VERSION

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
EVAL_ITEMS: tuple[str, ...] = gold.ITEMS  # Items 1A and 7 only (SPEC §6.5)
SPLITS = ("dev", "test")
SNIPPET = 150

# tuning grid (brief 1.10); split_containment is fixed
TAU_GRID: tuple[float, ...] = tuple(round(0.30 + 0.05 * k, 2) for k in range(9))
MOVE_GRID: tuple[float, ...] = (0.70, 0.80, 0.90)
GAIN_GRID: tuple[float, ...] = (0.05, 0.10, 0.15)
FIXED_CONTAINMENT = 0.80
SPEC_DEFAULTS = (0.50, 0.80, 0.10)  # tau, move_threshold, split_gain
_STEPS = (0.05, 0.10, 0.05)  # grid step of each, to measure distance from the defaults


class EvalError(Exception):
    """The evaluation cannot run as asked; the message says why and what to do."""


# ------------------------------------------------------------------------------- pairs


def select_pairs(
    pairs: Sequence[SamplePair], split: str, *, _unlock_test: bool = False
) -> list[SamplePair]:
    """The pairs of one split. ``split="test"`` needs the task 1.11 unlock."""
    if split not in SPLITS:
        raise EvalError(f"split must be one of {', '.join(SPLITS)}, got {split!r}")
    if split == "test" and not _unlock_test:
        raise EvalError(
            "the test split is scored once, by task 1.11's single-run command; "
            "this command evaluates dev only"
        )
    chosen = [p for p in pairs if p.split == split]  # pairs with an empty split never qualify
    if not chosen:
        unassigned = sum(1 for p in pairs if not p.split)
        raise EvalError(
            f"no pairs with split {split!r} ({len(pairs)} pairs, {unassigned} without a split): "
            "run `fl eval alignment sample --assign-split`, then label the dev pairs with "
            "`fl label align` before evaluating"
        )
    return chosen


def load_pairs(sample_path: Path, split: str, *, _unlock_test: bool = False) -> list[SamplePair]:
    try:
        sample = read_sample(sample_path)
    except SampleError as exc:
        raise EvalError(f"cannot read the sample file: {exc}") from exc
    return select_pairs(sample.pairs, split, _unlock_test=_unlock_test)


@dataclass(frozen=True, slots=True)
class PairData:
    """Everything one pair needs to be aligned and scored."""

    pair: SamplePair
    old_by_item: dict[str, list[Para]]
    new_by_item: dict[str, list[Para]]
    aligned_items: tuple[str, ...]
    gold: dict[str, tuple[GoldEdge, ...]]  # per evaluated Item

    @property
    def name(self) -> str:
        return f"{self.pair.old_accession}->{self.pair.new_accession}"


def _filing(session: Session, accession: str) -> Filing | None:
    return session.scalars(sa.select(Filing).where(Filing.accession == accession)).first()


def load_pair_data(
    session: Session, pairs: Sequence[SamplePair], gold_root: Path
) -> list[PairData]:
    """Paragraphs and validated gold of every pair; raises ``EvalError`` listing every problem.

    A gold file that is missing, unreadable, incomplete, for another pair, or that fails
    ``validate_gold`` (a hash mismatch means the parser changed after labelling) stops the
    run. Nothing is re-mapped.
    """
    problems: list[str] = []
    out: list[PairData] = []
    for pair in pairs:
        where = f"{pair.old_accession} -> {pair.new_accession}"
        old_f, new_f = _filing(session, pair.old_accession), _filing(session, pair.new_accession)
        if old_f is None or new_f is None:
            problems.append(f"{where}: filing not in the database")
            continue
        items = item_plan(old_f.parse_notes or {}, new_f.parse_notes or {})
        aligned = tuple(item for item, why in items if why is None)
        reasons = dict(items)
        pair_ok = True
        for item in EVAL_ITEMS:
            if item not in aligned:
                problems.append(
                    f"{where}: Item {item} is not ok on both sides "
                    f"({reasons.get(item, 'missing on both')}); the parser changed?"
                )
                pair_ok = False
        golds: dict[str, tuple[GoldEdge, ...]] = {}
        for item in EVAL_ITEMS:
            path = gold.gold_path(gold_root, pair.old_accession, pair.new_accession, item)
            if not path.exists():
                problems.append(f"{where} Item {item}: no gold file at {path}")
                pair_ok = False
                continue
            try:
                data = gold.load_gold(path)
            except gold.GoldError as exc:
                problems.append(f"{where} Item {item}: {exc}")
                pair_ok = False
                continue
            h = data.header
            if (h.old_accession, h.new_accession, h.item) != (
                pair.old_accession,
                pair.new_accession,
                item,
            ):
                problems.append(f"{where} Item {item}: {path.name} has a header for another pair")
                pair_ok = False
                continue
            if not h.complete:
                problems.append(f"{where} Item {item}: gold file is not complete")
                pair_ok = False
            found = gold.validate_gold(
                data,
                gold.load_paraviews(session, pair.old_accession, item),
                gold.load_paraviews(session, pair.new_accession, item),
            )
            if found:
                problems += [f"{where} Item {item}: {p}" for p in found]
                pair_ok = False
            golds[item] = data.edges
        if not pair_ok:
            continue
        out.append(
            PairData(
                pair=pair,
                old_by_item=group_by_item(load_paragraphs(session, old_f.id)),
                new_by_item=group_by_item(load_paragraphs(session, new_f.id)),
                aligned_items=aligned,
                gold=golds,
            )
        )
    if problems:
        raise EvalError(
            "gold data is not usable; fix it (or re-label) before evaluating:\n  - "
            + "\n  - ".join(problems)
        )
    return out


# ---------------------------------------------------------------------------- scoring


def cached_sim(sim_fn: SimFn) -> SimFn:
    """Memoise ``sim_fn`` on its arguments for one pair (results are read-only arrays).

    ``TfidfModel.sim_matrix`` gives the same value for a cell whatever else is in the
    call, so a cached matrix equals a fresh one; the cache only saves time when several
    methods or grid cells align the same pair.
    """
    cache: dict[tuple[tuple[str, ...], tuple[str, ...]], npt.NDArray[np.float64]] = {}

    def sim(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        key = (tuple(old), tuple(new))
        hit = cache.get(key)
        if hit is None:
            hit = sim_fn(old, new)
            hit.setflags(write=False)
            cache[key] = hit
        return hit

    return sim


@dataclass(slots=True)
class PairResult:
    name: str
    old_accession: str
    new_accession: str
    items: dict[str, Counts]
    confusion: Counter[tuple[str, str]] = field(default_factory=Counter)
    disagreements: list[dict[str, Any]] = field(default_factory=list)

    @property
    def counts(self) -> Counts:
        """The pair's counts: the sum over its Items (the bootstrap unit)."""
        return sum_counts(self.items[item] for item in sorted(self.items))


def _snippet(paras: Sequence[Para], seqs: Sequence[int]) -> str:
    by_seq = {p.seq: p.text for p in paras}
    return " | ".join(by_seq[s][:SNIPPET] for s in seqs if s in by_seq)


def disagreements(
    pred: Sequence[PredEdge],
    gold_edges: Sequence[GoldEdge],
    old: Sequence[Para] = (),
    new: Sequence[Para] = (),
) -> list[dict[str, Any]]:
    """Gold edges the prediction does not reproduce exactly, with the overlapping predictions.

    A gold edge disagrees when no predicted edge has its key, or the one that has it
    carries another label. Every wrong predicted edge overlaps at least one such gold
    edge, because the gold edges cover every paragraph of the Item.
    """
    by_key = {e.key: e for e in pred}
    out: list[dict[str, Any]] = []
    for g in gold_edges:
        key = gold_key(g)
        hit = by_key.get(key)
        if hit is not None and hit.label == g.label:
            continue
        g_old, g_new = sorted(key[0]), sorted(key[1])
        overlap = [
            e
            for e in pred
            if (key[0] and not key[0].isdisjoint(e.old))
            or (key[1] and not key[1].isdisjoint(e.new))
        ]
        out.append(
            {
                "gold": {"label": g.label, "old": g_old, "new": g_new},
                "pred": [
                    {
                        "label": e.label,
                        "old": list(e.old),
                        "new": list(e.new),
                        "cross_item": e.cross_item,
                    }
                    for e in overlap
                ],
                "old_text": _snippet(old, g_old),
                "new_text": _snippet(new, g_new),
            }
        )
    return out


def evaluate_pair(
    method: str,
    data: PairData,
    sim_fn: SimFn,
    cfg: AlignConfig,
    *,
    with_disagreements: bool = False,
) -> PairResult:
    pred = predict(method, data.old_by_item, data.new_by_item, data.aligned_items, sim_fn, cfg)
    result = PairResult(data.name, data.pair.old_accession, data.pair.new_accession, items={})
    for item in EVAL_ITEMS:
        pred_item, gold_item = pred[item], data.gold[item]
        result.items[item] = count_item(pred_item, gold_item)
        result.confusion.update(confusion_item(pred_item, gold_item))
        if with_disagreements:
            for d in disagreements(
                pred_item, gold_item, data.old_by_item.get(item, []), data.new_by_item.get(item, [])
            ):
                result.disagreements.append({"pair": data.name, "item": item, **d})
    return result


def summarize(
    per_pair: Sequence[PairResult],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Micro scores over all pairs and Items, with bootstrap intervals over **pairs**."""
    pair_counts = [r.counts for r in per_pair]
    total = sum_counts(pair_counts)
    point = scores(total)
    ci = bootstrap_ci(pair_counts, n_resamples=n_resamples, seed=seed, alpha=alpha)
    out: dict[str, Any] = {
        "counts": total.as_dict(),
        "all": {
            "precision": point["precision"],
            "recall": point["recall"],
            "f1": point["f1"],
            "ci": {k: list(ci[k]) for k in ("precision", "recall", "f1")},
        },
        "non_identical": {
            "precision": point["precision_ni"],
            "recall": point["recall_ni"],
            "f1": point["f1_ni"],
            "ci": {
                k.removesuffix("_ni"): list(ci[k]) for k in ("precision_ni", "recall_ni", "f1_ni")
            },
        },
        "label_accuracy": label_accuracy(total),
        "confusion": confusion_table(r.confusion for r in per_pair),
        "per_pair": [
            {
                "old_accession": r.old_accession,
                "new_accession": r.new_accession,
                "counts": r.counts.as_dict(),
                "items": {item: c.as_dict() for item, c in r.items.items()},
                "f1": scores(r.counts)["f1"],
                "f1_ni": scores(r.counts)["f1_ni"],
            }
            for r in per_pair
        ],
    }
    return out


def evaluate(
    datas: Sequence[PairData],
    methods: Sequence[str],
    sim_fn: SimFn,
    cfg: AlignConfig,
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> dict[str, dict[str, Any]]:
    """Summary per method; ``full`` also lists its disagreements with gold."""
    for m in methods:
        if m not in METHODS:
            raise EvalError(f"unknown method {m!r}; expected one of {', '.join(METHODS)}")
    per_method: dict[str, list[PairResult]] = {m: [] for m in methods}
    for data in datas:  # pair outer, so the per-pair similarity cache is shared by methods
        sim = cached_sim(sim_fn)
        for m in methods:
            per_method[m].append(evaluate_pair(m, data, sim, cfg, with_disagreements=(m == "full")))
    out: dict[str, dict[str, Any]] = {}
    for m in methods:
        summary = summarize(per_method[m], n_resamples=n_resamples, seed=seed)
        if m == "full":
            summary["disagreements"] = [d for r in per_method[m] for d in r.disagreements]
        out[m] = summary
    return out


def worst_disagreements(found: Sequence[Mapping[str, Any]], n: int = 10) -> list[Mapping[str, Any]]:
    """The ``n`` disagreements that involve the most paragraphs (gold plus overlapping
    predictions); ties keep the input order (pair, Item, gold edge)."""

    def size(d: Mapping[str, Any]) -> int:
        g = d["gold"]
        return len(g["old"]) + len(g["new"]) + sum(len(p["old"]) + len(p["new"]) for p in d["pred"])

    order = sorted(range(len(found)), key=lambda k: (-size(found[k]), k))
    return [found[k] for k in order[:n]]


# ------------------------------------------------------------------------------ tuning


@dataclass(frozen=True, slots=True)
class TuneOutcome:
    grid: list[dict[str, Any]]
    default: dict[str, Any]
    best: dict[str, Any]
    chosen: tuple[float, float, float]
    kept_defaults: bool
    reason: str

    def as_dict(self) -> dict[str, Any]:
        tau, move, gain = self.chosen
        return {
            "method": "full",
            "objective": "f1_ni",
            "grid_axes": {
                "tau": list(TAU_GRID),
                "move_threshold": list(MOVE_GRID),
                "split_gain": list(GAIN_GRID),
                "split_containment": FIXED_CONTAINMENT,
            },
            "grid": self.grid,
            "default": self.default,
            "best": self.best,
            "chosen": {
                "tau": tau,
                "move_threshold": move,
                "split_gain": gain,
                "split_containment": FIXED_CONTAINMENT,
            },
            "kept_defaults": self.kept_defaults,
            "reason": self.reason,
        }


def _distance(cell: tuple[float, float, float]) -> int:
    """Grid steps from the spec defaults, summed over the three thresholds."""
    return sum(abs(round((v - d) / s)) for v, d, s in zip(cell, SPEC_DEFAULTS, _STEPS, strict=True))


def choose(
    cells: Mapping[tuple[float, float, float], Sequence[Counts]],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> TuneOutcome:
    """Pick the cell with the best non-identical F1; ties go to the cell nearest the spec
    defaults (fewest grid steps), then the lowest values. The defaults are kept when the
    best cell beats them by less than the half-width of the defaults' interval."""
    if SPEC_DEFAULTS not in cells:
        raise EvalError("the tuning grid must contain the spec defaults")
    rows: list[dict[str, Any]] = []
    f1: dict[tuple[float, float, float], float] = {}
    for cell, per_pair in cells.items():
        total = sum_counts(per_pair)
        s = scores(total)
        f1[cell] = s["f1_ni"]
        rows.append(
            {
                "tau": cell[0],
                "move_threshold": cell[1],
                "split_gain": cell[2],
                "precision_ni": s["precision_ni"],
                "recall_ni": s["recall_ni"],
                "f1_ni": s["f1_ni"],
                "f1": s["f1"],
                "counts": total.as_dict(),
            }
        )
    best = min(cells, key=lambda c: (-f1[c], _distance(c), c))
    lo, hi = bootstrap_ci(list(cells[SPEC_DEFAULTS]), n_resamples=n_resamples, seed=seed)["f1_ni"]
    half = (hi - lo) / 2
    gain = f1[best] - f1[SPEC_DEFAULTS]
    if best == SPEC_DEFAULTS:
        kept, reason = True, "the spec defaults are the best cell"
    elif gain < half:
        kept = True
        reason = (
            f"best cell {best} beats the defaults by {gain:.4f}, less than the half-width "
            f"{half:.4f} of the defaults' 95% interval: defaults kept"
        )
    else:
        kept = False
        reason = (
            f"best cell {best} beats the defaults by {gain:.4f}, at least the half-width "
            f"{half:.4f} of the defaults' 95% interval"
        )
    by_cell = {(r["tau"], r["move_threshold"], r["split_gain"]): r for r in rows}
    default_row = dict(by_cell[SPEC_DEFAULTS], ci_f1_ni=[lo, hi], half_width=half)
    return TuneOutcome(
        grid=rows,
        default=default_row,
        best=by_cell[best],
        chosen=SPEC_DEFAULTS if kept else best,
        kept_defaults=kept,
        reason=reason,
    )


def tune(
    datas: Sequence[PairData],
    sim_fn: SimFn,
    base: AlignConfig,
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
    on_pair: Callable[[str], None] | None = None,
) -> TuneOutcome:
    """Evaluate the full algorithm on every grid cell (dev pairs only)."""
    grid = [(t, m, g) for t in TAU_GRID for m in MOVE_GRID for g in GAIN_GRID]
    cells: dict[tuple[float, float, float], list[Counts]] = {c: [] for c in grid}
    for data in datas:
        sim = cached_sim(sim_fn)
        for tau, move, gain in grid:
            cfg = replace(
                base,
                tau=tau,
                move_threshold=move,
                split_gain=gain,
                split_containment=FIXED_CONTAINMENT,
            )
            cells[(tau, move, gain)].append(evaluate_pair("full", data, sim, cfg).counts)
        if on_pair is not None:
            on_pair(data.name)
    return choose(cells, n_resamples=n_resamples, seed=seed)


def render_config(chosen: tuple[float, float, float], run_id: str) -> str:
    tau, move, gain = chosen
    return (
        "# Aligner thresholds (SPEC §6.3). Read by `AlignConfig.from_toml`.\n"
        f"# Chosen by `fl eval alignment tune` on the dev split, run {run_id}.\n"
        "# A change needs a new ALIGNER_VERSION and `fl align run --force` before any later\n"
        "# task uses stored edges.\n"
        f"tau = {tau:.2f}\n"
        f"move_threshold = {move:.2f}\n"
        f"split_gain = {gain:.2f}\n"
        f"split_containment = {FIXED_CONTAINMENT:.2f}\n"
    )


# ------------------------------------------------------------------------- run record


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()


@dataclass(frozen=True, slots=True)
class GitState:
    commit: str
    short: str
    src_dirty: bool


def git_state() -> GitState:
    try:
        return GitState(
            commit=_git("rev-parse", "HEAD"),
            short=_git("rev-parse", "--short", "HEAD"),
            src_dirty=bool(_git("status", "--porcelain", "--", "src/")),
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise EvalError(f"cannot read the git state: {exc}") from exc


def require_clean_src(state: GitState) -> None:
    if state.src_dirty:
        raise EvalError("--write refuses a dirty src/ tree: commit the code first")


def make_run_id(now: datetime, split: str, short: str) -> str:
    return f"{now.astimezone(UTC):%Y%m%dT%H%M%S}_{split}_{short}"


def base_record(
    *,
    kind: str,
    run_id: str,
    now: datetime,
    split: str,
    methods: Sequence[str],
    cfg: AlignConfig,
    config_path: Path,
    idf_version: str,
    git: GitState,
    sample_path: Path,
    sample_seed: int,
    sample_universe: str,
    pairs: Sequence[SamplePair],
    n_resamples: int,
    seed: int,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "run_id": run_id,
        "created_utc": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "split": split,
        "items": list(EVAL_ITEMS),
        "methods": list(methods),
        "config": asdict(cfg),
        "config_path": str(config_path),
        "versions": {"parser": PARSER_VERSION, "aligner": ALIGNER_VERSION, "idf": idf_version},
        "git": {"commit": git.commit, "short": git.short, "src_dirty": git.src_dirty},
        "sample": {
            "path": str(sample_path),
            "seed": sample_seed,
            "universe": sample_universe,
            "n_pairs": len(pairs),
        },
        "bootstrap": {
            "unit": "pair",
            "n_resamples": n_resamples,
            "seed": seed,
            "alpha": DEFAULT_ALPHA,
        },
        "pairs": [
            {
                "cik": p.cik,
                "ticker": p.ticker,
                "old_accession": p.old_accession,
                "new_accession": p.new_accession,
                "fiscal_year": p.fiscal_year,
            }
            for p in pairs
        ],
    }


def write_result(results_dir: Path, record: Mapping[str, Any]) -> Path:
    path = results_dir / f"{record['run_id']}.json"
    if path.exists():
        raise EvalError(f"{path} exists; run ids are unique per second and commit")
    results_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(record), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
