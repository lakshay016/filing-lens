"""The evaluation run: split safeguards, summaries, tuning choice, result file (task 1.10).

No database: the commands are stopped before they would open one, and the database
end-to-end run is ``tests/integration/test_eval_alignment_run.py``. Everything here is
synthetic; no real sample or gold file is read."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from filinglens.align import AlignConfig
from filinglens.cli import app
from filinglens.evalalign import cli as eval_cli
from filinglens.evalalign import run
from filinglens.evalalign.gold import GoldEdge, GoldRef
from filinglens.evalalign.metrics import Counts, PredEdge
from filinglens.evalalign.run import (
    EvalError,
    GitState,
    PairResult,
    choose,
    disagreements,
    select_pairs,
    summarize,
)
from filinglens.evalalign.sample import SampleFile, SamplePair, dumps_sample
from filinglens.report import render_alignment

REPO = Path(__file__).resolve().parents[3]
runner = CliRunner()


def pair(n: int, split: str) -> SamplePair:
    return SamplePair(
        cik=900000 + n,
        ticker=f"SYN{n}",
        old_accession=f"0009000{n:02d}-22-000001",
        new_accession=f"0009000{n:02d}-23-000001",
        fiscal_year=2023,
        stratum="synthetic",
        split=split,
    )


PAIRS = [pair(1, "dev"), pair(2, "test"), pair(3, ""), pair(4, "dev"), pair(5, "test")]


# ----------------------------------------------------------------------- split safeguards


def test_test_split_is_refused_without_the_unlock() -> None:
    with pytest.raises(EvalError, match="test split is scored once"):
        select_pairs(PAIRS, "test")


def test_unlock_is_explicit_and_returns_only_test_pairs() -> None:
    got = select_pairs(PAIRS, "test", _unlock_test=True)
    assert [p.cik for p in got] == [900002, 900005]


def test_dev_pairs_only_and_never_unassigned_ones() -> None:
    assert [p.cik for p in select_pairs(PAIRS, "dev")] == [900001, 900004]
    with pytest.raises(EvalError, match="split must be one of"):
        select_pairs(PAIRS, "")


def test_no_dev_pairs_is_a_clear_error() -> None:
    unassigned = [pair(1, ""), pair(2, "")]
    with pytest.raises(
        EvalError, match=r"no pairs with split 'dev' \(2 pairs, 2 without a split\)"
    ):
        select_pairs(unassigned, "dev")


def test_no_command_passes_the_unlock() -> None:
    for path in (REPO / "src" / "filinglens").rglob("*.py"):
        if path.name == "run.py" and path.parent.name == "evalalign":
            continue
        assert "_unlock_test" not in path.read_text(encoding="utf-8"), path


# ------------------------------------------------------------------------------- the CLI


@contextmanager
def no_database() -> Iterator[None]:
    raise AssertionError("the command must stop before opening the database")
    yield  # pragma: no cover


@pytest.fixture
def sample_file(tmp_path: Path) -> Path:
    path = tmp_path / "sample.toml"
    sample = SampleFile(
        seed=1, universe="synthetic", created="2026-12-20", parser_version="6", pairs=tuple(PAIRS)
    )
    path.write_text(dumps_sample(sample), encoding="utf-8")
    return path


@pytest.fixture
def git_clean(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    def fake(*args: str) -> str:
        calls.append(args)
        if args[0] == "status":
            return ""
        return "abc1234" if "--short" in args else "abc1234" + "0" * 33

    monkeypatch.setattr(run, "_git", fake)
    monkeypatch.setattr(eval_cli, "_open_session", no_database)
    return calls


@pytest.fixture
def git_dirty(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(*args: str) -> str:
        if args[0] == "status":
            assert args[-1] == "src/"
            return " M src/filinglens/align/engine.py"
        return "abc1234"

    monkeypatch.setattr(run, "_git", fake)
    monkeypatch.setattr(eval_cli, "_open_session", no_database)


def test_cli_refuses_the_test_split(sample_file: Path, git_clean: list[tuple[str, ...]]) -> None:
    result = runner.invoke(
        app, ["eval", "alignment", "run", "--split", "test", "--sample", str(sample_file)]
    )
    assert result.exit_code == 2
    assert "test split is scored once" in result.output
    assert git_clean == []  # stopped before anything else


def test_run_write_refuses_a_dirty_src_tree(sample_file: Path, git_dirty: None) -> None:
    result = runner.invoke(
        app, ["eval", "alignment", "run", "--split", "dev", "--write", "--sample", str(sample_file)]
    )
    assert result.exit_code == 2
    assert "--write refuses a dirty src/ tree" in result.output


def test_tune_write_refuses_a_dirty_src_tree(sample_file: Path, git_dirty: None) -> None:
    result = runner.invoke(
        app, ["eval", "alignment", "tune", "--write", "--sample", str(sample_file)]
    )
    assert result.exit_code == 2
    assert "--write refuses a dirty src/ tree" in result.output


def test_missing_idf_model_is_a_clear_error(
    sample_file: Path, git_clean: list[tuple[str, ...]], tmp_path: Path
) -> None:
    args = ["eval", "alignment", "run", "--sample", str(sample_file)]
    result = runner.invoke(app, [*args, "--idf", str(tmp_path / "none.npz")])
    assert result.exit_code == 2
    assert "no IDF model at" in result.output


def test_unknown_method(sample_file: Path, git_clean: list[tuple[str, ...]]) -> None:
    result = runner.invoke(
        app, ["eval", "alignment", "run", "--method", "best", "--sample", str(sample_file)]
    )
    assert result.exit_code == 2
    assert "unknown method 'best'" in result.output


def test_missing_sample_file(tmp_path: Path, git_clean: list[tuple[str, ...]]) -> None:
    result = runner.invoke(app, ["eval", "alignment", "run", "--sample", str(tmp_path / "x.toml")])
    assert result.exit_code == 2
    assert "cannot read the sample file" in result.output


# ------------------------------------------------------------------------------- summary


def test_summary_bootstraps_pairs_not_items() -> None:
    # Pair A: Items with non-identical F1 1.0 (100/100/100) and 0.8 (80/100/100) -> pair
    # F1 360/400 = 0.9. Pair B: two Items of 0/5/5 -> F1 0.0. Resampling pairs gives AA 0.9
    # (prob 1/4), AB 0.857, BB 0.0 (1/4): interval exactly [0.0, 0.9]. Resampling the four
    # Items would give an upper end of 0.984 (three copies of A's Item 1A plus one B Item).
    a1 = Counts(100, 100, 100, 100, 100, 100, 100, 100)
    a7 = Counts(80, 100, 100, 80, 100, 100, 80, 80)
    b = Counts(0, 5, 5, 0, 5, 5, 0, 0)
    per_pair = [
        PairResult("A", "a-old", "a-new", items={"1A": a1, "7": a7}),
        PairResult("B", "b-old", "b-new", items={"1A": b, "7": b}),
    ]
    s = summarize(per_pair)
    assert s["non_identical"]["ci"]["f1"] == [0.0, 0.9]
    assert s["all"]["ci"]["f1"] == [0.0, 0.9]
    # point: 180/210/210 -> P = R = 180/210, F1 = 360/420
    assert s["non_identical"]["f1"] == pytest.approx(360 / 420)
    assert s["counts"] == Counts(180, 210, 210, 180, 210, 210, 180, 180).as_dict()
    assert s["label_accuracy"] == 1.0
    assert [r["f1_ni"] for r in s["per_pair"]] == [0.9, 0.0]
    assert s["per_pair"][0]["items"]["7"]["tp_ni"] == 80


# ------------------------------------------------------------------------------ tuning


D = run.SPEC_DEFAULTS


def ni(tp: int, n: int) -> Counts:
    """Non-identical counts only: tp of n predicted and n gold."""
    return Counts(tp_ni=tp, n_pred_ni=n, n_gold_ni=n)


def test_tune_grid_axes() -> None:
    assert run.TAU_GRID == (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7)
    assert run.MOVE_GRID == (0.7, 0.8, 0.9)
    assert run.GAIN_GRID == (0.05, 0.1, 0.15)
    assert D == (0.5, 0.8, 0.1) and run.FIXED_CONTAINMENT == 0.8


def test_choose_takes_a_clearly_better_cell() -> None:
    # defaults: two identical pairs 5/10/10 -> F1 0.5 with a zero-width interval (half 0);
    # (0.55, 0.8, 0.1): 6/10/10 twice -> F1 0.6; gain 0.1 >= 0 -> chosen
    out = choose({D: [ni(5, 10), ni(5, 10)], (0.55, 0.8, 0.1): [ni(6, 10), ni(6, 10)]})
    assert out.chosen == (0.55, 0.8, 0.1)
    assert not out.kept_defaults
    assert out.default["f1_ni"] == 0.5 and out.default["half_width"] == 0.0
    assert out.best["f1_ni"] == pytest.approx(0.6)


def test_choose_keeps_defaults_inside_their_interval() -> None:
    # defaults: pairs 9/10/10 and 1/10/10 -> F1 2*10/(20+20) = 0.5; resamples AA 0.9,
    # AB 0.5, BB 0.1 -> interval [0.1, 0.9], half-width 0.4.
    # (0.55, 0.8, 0.1): 6/10/10 twice -> F1 0.6; gain 0.1 < 0.4 -> defaults kept
    out = choose({D: [ni(9, 10), ni(1, 10)], (0.55, 0.8, 0.1): [ni(6, 10), ni(6, 10)]})
    assert out.best["tau"] == 0.55
    assert out.kept_defaults and out.chosen == D
    assert out.default["ci_f1_ni"] == [pytest.approx(0.1), pytest.approx(0.9)]
    assert out.default["half_width"] == pytest.approx(0.4)
    assert "defaults kept" in out.reason


def test_choose_breaks_ties_towards_the_defaults() -> None:
    # three cells at F1 0.6 (defaults 0.5, zero-width): grid steps from (0.5, 0.8, 0.1):
    # (0.45, 0.8, 0.1) 1 step; (0.5, 0.7, 0.1) 1 step; (0.6, 0.8, 0.1) 2 steps.
    # The two 1-step cells tie; the lower values win: (0.45, 0.8, 0.1)
    six = [ni(6, 10)]
    out = choose(
        {D: [ni(5, 10)], (0.6, 0.8, 0.1): six, (0.5, 0.7, 0.1): six, (0.45, 0.8, 0.1): six}
    )
    assert out.chosen == (0.45, 0.8, 0.1)
    # all cells equal: the defaults win the tie and are kept
    same = choose({D: [ni(5, 10)], (0.45, 0.8, 0.1): [ni(5, 10)]})
    assert same.chosen == D and same.kept_defaults
    assert same.reason == "the spec defaults are the best cell"


def test_choose_needs_the_defaults() -> None:
    with pytest.raises(EvalError, match="spec defaults"):
        choose({(0.45, 0.8, 0.1): [ni(5, 10)]})


def test_render_config_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "align.toml"
    path.write_text(run.render_config((0.45, 0.9, 0.05), "20261220T000000_dev_abc1234"), "utf-8")
    text = path.read_text("utf-8")
    assert "run 20261220T000000_dev_abc1234" in text
    cfg = AlignConfig.from_toml(path)
    assert (cfg.tau, cfg.move_threshold, cfg.split_gain, cfg.split_containment) == (
        0.45,
        0.9,
        0.05,
        0.8,
    )


# ---------------------------------------------------------------------- disagreements


def G(label: str, old: tuple[int, ...], new: tuple[int, ...]) -> GoldEdge:
    return GoldEdge(
        label,  # type: ignore[arg-type]
        tuple(GoldRef(s, "h") for s in old),
        tuple(GoldRef(s, "h") for s in new),
    )


def test_disagreements_list_gold_edges_not_reproduced() -> None:
    gold = [G("unchanged", (0,), (0,)), G("modified", (1,), (1,)), G("moved", (2,), (3,))]
    pred = [
        PredEdge("unchanged", (0,), (0,)),
        PredEdge("deleted", (1,), ()),
        PredEdge("added", (), (1,)),
        PredEdge("modified", (2,), (3,)),
    ]
    found = disagreements(pred, gold)
    # modified 1->1 is broken into two predicted edges; moved 2->3 has the key, wrong label
    assert [d["gold"] for d in found] == [
        {"label": "modified", "old": [1], "new": [1]},
        {"label": "moved", "old": [2], "new": [3]},
    ]
    assert [p["label"] for p in found[0]["pred"]] == ["deleted", "added"]
    assert [p["label"] for p in found[1]["pred"]] == ["modified"]
    # both involve 4 paragraphs (2 gold + 2 predicted): the tie keeps the input order
    assert run.worst_disagreements(found, 1) == [found[0]]
    # a split predicted as modified + added involves 3 + 3 = 6 and comes first
    split = disagreements(
        [PredEdge("modified", (5,), (5,)), PredEdge("added", (), (6,))], [G("split", (5,), (5, 6))]
    )
    assert run.worst_disagreements([*found, *split], 2) == [split[0], found[0]]


def test_cached_sim_returns_read_only_copies_of_the_same_values() -> None:
    calls: list[int] = []

    def sim(old: object, new: object) -> np.ndarray:
        calls.append(1)
        return np.array([[0.25]])

    cached = run.cached_sim(sim)
    first = cached(["a"], ["b"])
    second = cached(["a"], ["b"])
    assert first is second and calls == [1]
    assert not first.flags.writeable
    cached(["a"], ["c"])
    assert calls == [1, 1]


# --------------------------------------------------------------------------- result file


def test_run_id_format() -> None:
    now = datetime(2026, 12, 20, 4, 5, 6, tzinfo=UTC)
    assert run.make_run_id(now, "dev", "abc1234") == "20261220T040506_dev_abc1234"


def record_for_test() -> dict[str, object]:
    now = datetime(2026, 12, 20, 4, 5, 6, tzinfo=UTC)
    record = run.base_record(
        kind="run",
        run_id=run.make_run_id(now, "dev", "abc1234"),
        now=now,
        split="dev",
        methods=["full", "difflib"],
        cfg=AlignConfig(),
        config_path=Path("config/align.toml"),
        idf_version="v1:000000000000",
        git=GitState("abc1234" + "0" * 33, "abc1234", False),
        sample_path=Path("sample.toml"),
        sample_seed=1,
        sample_universe="synthetic",
        pairs=[PAIRS[0], PAIRS[3]],
        n_resamples=10_000,
        seed=20261115,
    )
    result = PairResult("A", "a-old", "a-new", items={"1A": Counts(5, 7, 6, 2, 4, 3, 5, 5)})
    record["results"] = {"full": summarize([result]), "difflib": summarize([result])}
    return record


def test_result_file_schema(tmp_path: Path) -> None:
    path = run.write_result(tmp_path / "results", record_for_test())
    assert path.name == "20261220T040506_dev_abc1234.json"
    data = json.loads(path.read_text("utf-8"))
    assert set(data) == {
        "bootstrap",
        "config",
        "config_path",
        "created_utc",
        "git",
        "items",
        "kind",
        "methods",
        "pairs",
        "results",
        "run_id",
        "sample",
        "split",
        "versions",
    }
    assert data["split"] == "dev" and data["items"] == ["1A", "7"]
    assert data["versions"] == {"parser": "6", "aligner": "2", "idf": "v1:000000000000"}
    assert data["bootstrap"] == {
        "unit": "pair",
        "n_resamples": 10_000,
        "seed": 20261115,
        "alpha": 0.05,
    }
    assert data["config"]["tau"] == 0.5 and data["git"]["src_dirty"] is False
    full = data["results"]["full"]
    assert set(full) == {
        "counts",
        "all",
        "non_identical",
        "label_accuracy",
        "confusion",
        "per_pair",
    }
    assert set(full["non_identical"]) == {"precision", "recall", "f1", "ci"}
    assert set(full["non_identical"]["ci"]) == {"precision", "recall", "f1"}
    # brief case counts: non-identical P 2/4, R 2/3, F1 4/7
    assert full["non_identical"]["precision"] == 0.5
    assert full["non_identical"]["f1"] == pytest.approx(4 / 7)
    with pytest.raises(EvalError, match="exists"):
        run.write_result(tmp_path / "results", record_for_test())


def test_render_alignment_rows() -> None:
    text = render_alignment(record_for_test())
    assert text.startswith("## Alignment on the dev split")
    assert "not held-out results" in text
    # one pair, so every bootstrap resample is that pair: zero-width intervals
    assert (
        "| Full algorithm | 0.500 [0.500, 0.500] | 0.667 [0.667, 0.667] | 0.571 [0.571, 0.571]"
        in text
    )
    # all-edge F1 = 10/13 = 0.769; label accuracy 5/5
    assert text.rstrip().endswith("| 0.769 | 1.000 |")
    assert "| Baseline: difflib |" in text
