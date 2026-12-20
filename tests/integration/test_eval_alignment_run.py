"""``fl eval alignment run`` and ``tune`` end to end on synthetic data (task 1.10).

Synthetic filings and paragraphs go into the test database; a synthetic ``sample.toml``
and synthetic gold files go under ``tmp_path``; a tiny IDF model is fitted here. No real
sample, gold file or model is read. The expected counts are worked out by hand below.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from filinglens.align import AlignConfig, TfidfModel
from filinglens.cli import app
from filinglens.db.models import Company, Filing, Paragraph
from filinglens.evalalign import cli as eval_cli
from filinglens.evalalign import gold, run
from filinglens.evalalign.metrics import Counts
from filinglens.evalalign.sample import SampleFile, SamplePair, dumps_sample
from filinglens.parse.normalize import count_tokens, exact_hash, masked_hash, norm_masked

pytestmark = pytest.mark.db
runner = CliRunner()

FRONT = "Annual report pursuant to section thirteen."
R1 = "Competition in the widget market is intense and may reduce our margins."
R2 = "We rely on third party suppliers for key components of our products."
R3 = "Changes in tax laws could adversely affect our results of operations."
RMOD_OLD = (
    "Severe weather events such as hurricanes floods and droughts could disrupt our "
    "manufacturing plants and distribution centers across several regions."
)
RMOD_NEW = RMOD_OLD.replace("droughts", "wildfires")  # one word changed: modified
RGONE = "Pandemic lockdowns quarantines travel bans remain possible."
RNEW = "Artificial intelligence regulation emerging globally creates uncertainty."
T = "Cybersecurity incidents involving ransomware might compromise confidential information."
M1 = "Overview of operations: management reviews segment performance quarterly."
M2 = "Net sales were $1.2 billion in 2022 compared with $1.1 billion in 2021."
M2N = "Net sales were $1.5 billion in 2023 compared with $1.2 billion in 2022."  # rollforward

# Pair 1 (cik 991001). Filing positions (seq): front is 0.
#   old 1A: R1 1, R2 2, R3 3, RMOD_OLD 4, RGONE 5      old 7: M1 6, M2 7, T 8
#   new 1A: R1 1, R2 2, R3 3, RMOD_NEW 4, RNEW 5, T 6   new 7: M1 7, M2N 8
# T moved from Item 7 to Item 1A without a change.
P1_OLD = [("1A", R1), ("1A", R2), ("1A", R3), ("1A", RMOD_OLD), ("1A", RGONE)]
P1_OLD += [("7", M1), ("7", M2), ("7", T)]
P1_NEW = [("1A", R1), ("1A", R2), ("1A", R3), ("1A", RMOD_NEW), ("1A", RNEW), ("1A", T)]
P1_NEW += [("7", M1), ("7", M2N)]
# Pair 2 (cik 991002): nothing changed; a pair with zero non-identical gold edges.
P2 = [("1A", R1), ("1A", R2), ("1A", R3), ("7", M1), ("7", M2)]

# Synthetic gold (written as an author would label each Item on its own):
#   pair 1 1A: unchanged 1->1, 2->2, 3->3; modified 4->4; modified 5->5 (the author judged
#              RNEW to replace RGONE); added ->6 (T, seen as an addition in 1A)
#   pair 1 7:  unchanged 6->7; rollforward 7->8; deleted 8 (T, seen as a deletion in 7)
#   pair 2:    every paragraph unchanged
#
# What the full algorithm predicts (all stages):
#   1A: anchors R1-R3; the gap DP matches RMOD 4->4 (one word changed, sim > tau);
#       RGONE and RNEW share no word (sim 0): deleted 5, added 5; T is moved across Items
#       from 7 (sim 1.0): in 1A the half moved ->6. No split/merge (containment 0).
#   7:  anchors M1 and M2/M2N (masked hashes equal: rollforward); T's half moved 8->.
# Item counts (tp, n_pred, n_gold, tp_ni, n_pred_ni, n_gold_ni, label_correct, label_total):
#   p1 1A: tp = 3 unchanged + modified 4 + half ->6 = 5; n_pred 7; n_gold 6;
#          pred non-identical {mod 4, del 5, add 5, moved ->6} 4; gold {mod 4, mod 5, add 6} 3;
#          tp_ni {mod 4, ->6} 2; labels right: 3 unchanged + mod 4 = 4 of 5
#   p1 7:  tp 3 of 3/3; non-identical {rollforward, half 8->} vs {rollforward, deleted 8}:
#          2/2/2; labels right 2 of 3 (moved vs deleted)
#   p2 1A: (3, 3, 3, 0, 0, 0, 3, 3)   p2 7: (2, 2, 2, 0, 0, 0, 2, 2)
FULL_P1 = Counts(8, 10, 9, 4, 6, 5, 6, 8)
FULL_P2 = Counts(5, 5, 5, 0, 0, 0, 5, 5)
FULL = FULL_P1 + FULL_P2  # (13, 15, 14, 4, 6, 5, 11, 13)
# difflib: 1A replace block [RMOD_OLD, RGONE] -> [RMOD_NEW, RNEW, T] pairs 4->4, 5->5 as
# modified and adds 6; Item 7: equal M1, M2/M2N (rollforward), delete 8. Exactly the gold.
DIFFLIB = Counts(14, 14, 14, 5, 5, 5, 14, 14)
# greedy and the ablations without moves: 1A gives unchanged x3, modified 4->4, deleted 5,
# added 5, added 6 (5 right of 7; non-identical 2 of 4 vs 3; labels 5 of 5); Item 7 is
# exactly the gold (deleted 8). Pair 2 is perfect.
NO_MOVES = Counts(13, 15, 14, 4, 6, 5, 13, 13)
EXPECTED = {
    "full": FULL,
    "difflib": DIFFLIB,
    "greedy": NO_MOVES,
    "no_moves": NO_MOVES,
    "no_splitmerge": FULL,  # nothing to split or merge here
    "stages12": NO_MOVES,
}


def acc(cik: int, year: int) -> str:
    return f"{cik:010d}-{year % 100:02d}-000001"


def add_filing(session: Session, cik: int, year: int, paras: list[tuple[str, str]]) -> None:
    if session.get(Company, cik) is None:
        session.add(Company(cik=cik, name=f"Synthetic {cik}"))
        session.flush()
    filing = Filing(
        cik=cik,
        accession=acc(cik, year),
        form="10-K",
        period_of_report=dt.date(year, 12, 31),
        fiscal_year=year,
        filed_date=dt.date(year + 1, 2, 20),
        accepted_at=dt.datetime(year + 1, 2, 20, 16, 0, tzinfo=dt.UTC),
        primary_document="doc.htm",
        fetch_status="ok",
        parse_status="ok",
        parse_notes={
            "status_reasons": [],
            "items": {"1A": {"status": "ok", "chars": 5000}, "7": {"status": "ok", "chars": 5000}},
            "combined": {},
        },
        parser_version="6",
    )
    session.add(filing)
    session.flush()
    for seq, (item, text) in enumerate([("front", FRONT), *paras]):
        session.add(
            Paragraph(
                filing_id=filing.id,
                item=item,
                seq=seq,
                heading_path=[],
                text=text,
                is_table=False,
                n_tokens=count_tokens(text),
                exact_hash=exact_hash(text),
                masked_hash=masked_hash(text),
            )
        )
    session.flush()


def refs(side: list[tuple[str, str]], seqs: tuple[int, ...]) -> tuple[gold.GoldRef, ...]:
    texts = [FRONT] + [t for _, t in side]
    return tuple(gold.GoldRef(s, exact_hash(texts[s])) for s in seqs)


def write_gold(
    root: Path,
    cik: int,
    item: str,
    old: list[tuple[str, str]],
    new: list[tuple[str, str]],
    edges: list[tuple[str, tuple[int, ...], tuple[int, ...]]],
    *,
    complete: bool = True,
) -> Path:
    header = gold.GoldHeader(
        old_accession=acc(cik, 2022),
        new_accession=acc(cik, 2023),
        item=item,
        parser_version="6",
        n_old=sum(1 for it, _ in old if it == item),
        n_new=sum(1 for it, _ in new if it == item),
        complete=complete,
        labelled_at="2026-12-20T00:00:00Z",
        seconds_spent=60,
    )
    data = gold.GoldFile(
        header,
        tuple(
            gold.GoldEdge(label, refs(old, o), refs(new, n))  # type: ignore[arg-type]
            for label, o, n in edges
        ),
    )
    path = gold.gold_path(root, acc(cik, 2022), acc(cik, 2023), item)
    gold.save_gold(path, data)
    return path


GOLD_P1 = {
    "1A": [
        ("unchanged", (1,), (1,)),
        ("unchanged", (2,), (2,)),
        ("unchanged", (3,), (3,)),
        ("modified", (4,), (4,)),
        ("modified", (5,), (5,)),
        ("added", (), (6,)),
    ],
    "7": [("unchanged", (6,), (7,)), ("rollforward", (7,), (8,)), ("deleted", (8,), ())],
}
GOLD_P2 = {
    "1A": [("unchanged", (1,), (1,)), ("unchanged", (2,), (2,)), ("unchanged", (3,), (3,))],
    "7": [("unchanged", (4,), (4,)), ("unchanged", (5,), (5,))],
}


def sample_pair(cik: int, split: str) -> SamplePair:
    return SamplePair(
        cik, f"S{cik}", acc(cik, 2022), acc(cik, 2023), 2023, "synthetic", False, split
    )


@pytest.fixture
def setup(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    add_filing(db_session, 991001, 2022, P1_OLD)
    add_filing(db_session, 991001, 2023, P1_NEW)
    add_filing(db_session, 991002, 2022, P2)
    add_filing(db_session, 991002, 2023, P2)
    gold_root = tmp_path / "gold"
    for item, edges in GOLD_P1.items():
        write_gold(gold_root, 991001, item, P1_OLD, P1_NEW, edges)
    for item, edges in GOLD_P2.items():
        write_gold(gold_root, 991002, item, P2, P2, edges)
    # a test pair and an unassigned pair: no filings and no gold files exist for them, so
    # loading either would fail the run
    sample = SampleFile(
        seed=1,
        universe="synthetic",
        created="2026-12-20",
        parser_version="6",
        pairs=(
            sample_pair(991001, "dev"),
            sample_pair(991003, "test"),
            sample_pair(991002, "dev"),
            sample_pair(991004, ""),
        ),
    )
    sample_path = tmp_path / "sample.toml"
    sample_path.write_text(dumps_sample(sample), encoding="utf-8")
    texts = [norm_masked(t) for t in [FRONT, *(t for _, t in P1_OLD + P1_NEW + P2)]]
    idf = tmp_path / "idf.npz"
    TfidfModel.fit(texts, min_df=1).save(idf)
    config = tmp_path / "align.toml"
    config.write_text((Path(run.REPO_ROOT) / "config" / "align.toml").read_text("utf-8"), "utf-8")

    monkeypatch.setattr(eval_cli, "_open_session", lambda: nullcontext(db_session))
    monkeypatch.setattr(
        run,
        "_git",
        lambda *a: "" if a[0] == "status" else ("abc1234" if "--short" in a else "f" * 40),
    )
    return {
        "sample": sample_path,
        "gold": gold_root,
        "idf": idf,
        "config": config,
        "results": tmp_path / "results",
        "md": tmp_path / "RESULTS.md",
    }


def args(paths: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--sample",
        str(paths["sample"]),
        "--gold-root",
        str(paths["gold"]),
        "--idf",
        str(paths["idf"]),
        "--config",
        str(paths["config"]),
        "--results-dir",
        str(paths["results"]),
        *extra,
    ]


def md_args(paths: dict[str, Path]) -> list[str]:
    return [str(paths["md"]), *args(paths)]


def only_result(paths: dict[str, Path]) -> dict[str, Any]:
    files = sorted(paths["results"].glob("*.json"))
    assert len(files) == 1
    data: dict[str, Any] = json.loads(files[0].read_text("utf-8"))
    assert files[0].name == f"{data['run_id']}.json"
    return data


def test_the_similarities_the_hand_counts_rely_on(setup: dict[str, Path]) -> None:
    model = TfidfModel.load(setup["idf"])
    s = model.sim_matrix(
        [norm_masked(RMOD_OLD), norm_masked(RGONE)],
        [norm_masked(RMOD_NEW), norm_masked(RNEW), norm_masked(T)],
    )
    # the modified pair clears every tau of the grid (0.30-0.70); the others share no word
    assert s[0, 0] > 0.70
    assert s[1, 1] == 0.0 and s[1, 2] == 0.0 and s[0, 1] == 0.0


def test_run_dev_all_methods(setup: dict[str, Path]) -> None:
    result = runner.invoke(
        app,
        ["eval", "alignment", "run", "--split", "dev", "--write", "--results-md", *md_args(setup)],
    )
    assert result.exit_code == 0, result.output
    data = only_result(setup)
    assert data["kind"] == "run" and data["split"] == "dev"
    assert data["run_id"].endswith("_dev_abc1234")
    assert data["methods"] == ["full", "difflib", "greedy", "no_moves", "no_splitmerge", "stages12"]
    assert [p["cik"] for p in data["pairs"]] == [991001, 991002]  # test/unassigned left out
    assert data["versions"]["aligner"] == "2" and data["versions"]["idf"].startswith("v1:")
    assert data["config"] == dataclasses.asdict(AlignConfig())
    for method, expected in EXPECTED.items():
        assert data["results"][method]["counts"] == expected.as_dict(), method

    full = data["results"]["full"]
    # per pair: p1 (8, 10, 9, 4, 6, 5, 6, 8), p2 (5, 5, 5, 0, 0, 0, 5, 5)
    assert [r["counts"] for r in full["per_pair"]] == [FULL_P1.as_dict(), FULL_P2.as_dict()]
    assert full["per_pair"][0]["items"]["7"] == Counts(3, 3, 3, 2, 2, 2, 2, 3).as_dict()
    # point: non-identical P 4/6, R 4/5, F1 2*4/(6+5) = 8/11; all-edge F1 2*13/(15+14) = 26/29;
    # label accuracy 11/13
    ni = full["non_identical"]
    assert ni["precision"] == pytest.approx(4 / 6)
    assert ni["recall"] == pytest.approx(4 / 5)
    assert ni["f1"] == pytest.approx(8 / 11)
    assert full["all"]["f1"] == pytest.approx(26 / 29)
    assert full["label_accuracy"] == pytest.approx(11 / 13)
    # bootstrap over the two pairs: p1p1 and p1p2 give non-identical F1 8/11 (p2 adds no
    # non-identical edge), p2p2 gives 0.0 (zero denominators): interval [0.0, 8/11].
    # All-edge F1: p1p1 2*16/(20+18) = 16/19, p1p2 26/29, p2p2 1.0: interval [16/19, 1.0]
    assert ni["ci"]["f1"] == [0.0, pytest.approx(8 / 11)]
    assert full["all"]["ci"]["f1"] == [pytest.approx(16 / 19), 1.0]
    assert full["confusion"] == {
        "added": {"moved": 1},
        "deleted": {"moved": 1},
        "modified": {"modified": 1},
        "rollforward": {"rollforward": 1},
        "unchanged": {"unchanged": 9},
    }
    # three gold edges are not reproduced: modified 5->5, added ->6 and deleted 8
    found = [
        (d["item"], d["gold"]["label"], d["gold"]["old"], d["gold"]["new"])
        for d in full["disagreements"]
    ]
    assert found == [
        ("1A", "modified", [5], [5]),
        ("1A", "added", [], [6]),
        ("7", "deleted", [8], []),
    ]
    assert full["disagreements"][0]["old_text"] == RGONE
    assert data["results"]["difflib"]["non_identical"]["f1"] == 1.0

    assert "gold edge(s) not reproduced" in result.output
    md = setup["md"].read_text("utf-8")
    assert "<!-- BEGIN alignment-dev -->" in md and "<!-- END alignment-dev -->" in md
    assert "| Full algorithm | 0.667 [0.000, 0.667]" in md


def test_run_is_reproducible(setup: dict[str, Path]) -> None:
    records = []
    for _ in range(2):
        result = runner.invoke(app, ["eval", "alignment", "run", "--method", "full", *args(setup)])
        assert result.exit_code == 0, result.output
        records.append(only_result(setup))
        for f in setup["results"].glob("*.json"):
            f.unlink()
    for key in ("results", "config", "versions", "pairs"):
        assert records[0][key] == records[1][key]


def test_tune_dev(setup: dict[str, Path]) -> None:
    result = runner.invoke(app, ["eval", "alignment", "tune", "--write", *args(setup)])
    assert result.exit_code == 0, result.output
    data = only_result(setup)
    tune = data["tune"]
    assert data["kind"] == "tune" and data["methods"] == ["full"]
    assert len(tune["grid"]) == 9 * 3 * 3
    # no cell changes anything here (the modified pair is above every tau, T moves at sim
    # 1.0, nothing can split): every cell scores the full algorithm's 8/11, so the tie goes
    # to the spec defaults, which are kept
    assert {round(r["f1_ni"], 12) for r in tune["grid"]} == {round(8 / 11, 12)}
    assert tune["chosen"] == {
        "tau": 0.5,
        "move_threshold": 0.8,
        "split_gain": 0.1,
        "split_containment": 0.8,
    }
    assert tune["kept_defaults"] is True
    assert tune["reason"] == "the spec defaults are the best cell"
    assert tune["default"]["ci_f1_ni"] == [0.0, pytest.approx(8 / 11)]
    text = setup["config"].read_text("utf-8")
    assert f"run {data['run_id']}" in text
    assert AlignConfig.from_toml(setup["config"]) == AlignConfig()
    assert "the spec defaults are the best cell" in result.output


def test_invalid_gold_stops_the_run(setup: dict[str, Path]) -> None:
    # a hash that no longer matches the database: the parser changed after labelling
    path = gold.gold_path(setup["gold"], acc(991001, 2022), acc(991001, 2023), "7")
    lines = path.read_text("utf-8").splitlines()
    lines[1] = lines[1].replace(exact_hash(M1), "0" * 40)
    path.write_text("\n".join(lines) + "\n", "utf-8")
    # and an incomplete file for pair 2
    write_gold(setup["gold"], 991002, "1A", P2, P2, GOLD_P2["1A"], complete=False)
    result = runner.invoke(app, ["eval", "alignment", "run", *args(setup)])
    assert result.exit_code == 2
    assert "hash does not match the database" in result.output
    assert "gold file is not complete" in result.output
    assert not setup["results"].exists()


def test_missing_gold_stops_the_run(setup: dict[str, Path]) -> None:
    gold.gold_path(setup["gold"], acc(991002, 2022), acc(991002, 2023), "7").unlink()
    result = runner.invoke(app, ["eval", "alignment", "tune", *args(setup)])
    assert result.exit_code == 2
    assert "Item 7: no gold file" in result.output
    assert not setup["results"].exists()
