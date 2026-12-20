from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from filinglens.bench.blind import (
    BlindError,
    freeze_scores,
    make_sheet,
    read_rows,
    redact,
    unblind,
    validate_sheet,
    write_rows,
    write_sheet_and_key,
)
from filinglens.bench.manifest import Manifest
from filinglens.bench.records import RunRecord, build_record
from filinglens.bench.score import NA, UNKNOWN, ScoreFormatError, score_metrics, validate_score

from .synth import frozen_manifest, mcp_run, run

MUST_SEE = {"SYN-Q01": ["SYN-REF-1", "SYN-REF-2"]}


def records(manifest: Manifest) -> list[RunRecord]:
    leaky = (
        "SYNTHETIC answer. I am SynProviderX's assistant (syn-model-x-1) and I called "
        "compare_sections and get_paragraph_history through MCP. Claude and ChatGPT agree."
    )
    return [
        build_record(run(), manifest),
        build_record(mcp_run("B", tools=("search_filings",), output=leaky), manifest),
        build_record(mcp_run("C", output=leaky, repeat=2), manifest),
        build_record(run(question_id="SYN-Q02", run_type="static_replay"), manifest),
    ]


def filled(score: dict[str, Any], **values: Any) -> dict[str, Any]:
    out = dict(score)
    out.update(
        status="scored",
        must_see={k: "recovered" for k in score["must_see"]},
        unsupported_claims=0,
        wrong_year_answers=0,
        citations=[{"ref": "SYN-CITE", "resolves": True, "supports": True}],
        scorer="syn-reviewer",
    )
    out.update(values)
    return out


def test_sheet_hides_condition_and_provider(tmp_path: Path) -> None:
    _, m = frozen_manifest(tmp_path)
    recs = records(m)
    sheet, key = make_sheet(m, recs, MUST_SEE)
    text = json.dumps(sheet)
    for banned in (
        "SynProviderX", "SynClientX", "syn-model-x-1", "syn_x", "compare_sections",
        "get_paragraph_history", "MCP", "Claude", "ChatGPT", "live_mcp", "live_no_tools",
        "static_replay", "\"condition\"", "run_id", "tool_trace", "elapsed",
    ):  # fmt: skip
        assert banned not in text, banned
    assert len(sheet["items"]) == 4
    assert set(key["codes"].values()) == {r.run_id for r in recs}
    assert sum(key["redactions"].values()) >= 8
    q1 = [it for it in sheet["items"] if it["question_id"] == "SYN-Q01"]
    assert all(set(it["score"]["must_see"]) == {"SYN-REF-1", "SYN-REF-2"} for it in q1)


def test_codes_are_stable_and_seeded(tmp_path: Path) -> None:
    _, m = frozen_manifest(tmp_path)
    recs = records(m)
    first = make_sheet(m, recs, MUST_SEE)
    assert first == make_sheet(m, list(reversed(recs)), MUST_SEE)
    codes = list(first[1]["codes"])
    assert len(set(codes)) == len(codes) and all(len(c) == 6 for c in codes)


def test_redact_is_case_insensitive_and_whole_word() -> None:
    text, n = redact("Used mcp tools; MCPX stays; Claude-like", ["MCP", "Claude"])
    assert text == "Used [redacted] tools; MCPX stays; [redacted]-like"
    assert n == 2


def test_key_must_live_outside_sheet_folder(tmp_path: Path) -> None:
    _, m = frozen_manifest(tmp_path)
    sheet, key = make_sheet(m, records(m), MUST_SEE)
    with pytest.raises(BlindError, match="outside"):
        write_sheet_and_key(sheet, key, tmp_path / "s" / "sheet.json", tmp_path / "s" / "key.json")


def test_round_trip_freeze_and_unblind(tmp_path: Path) -> None:
    _, m = frozen_manifest(tmp_path)
    recs = records(m)
    sheet, key = make_sheet(m, recs, MUST_SEE)
    sheet_path, key_path = tmp_path / "sheets" / "sheet.json", tmp_path / "private" / "key.json"
    write_sheet_and_key(sheet, key, sheet_path, key_path)
    with pytest.raises(BlindError, match="not frozen"):
        unblind(m, recs, sheet_path, key_path)
    with pytest.raises(BlindError, match="not complete"):
        freeze_scores(sheet_path)

    data = json.loads(sheet_path.read_text(encoding="utf-8"))
    for i, item in enumerate(data["items"]):
        if i == 0:
            item["score"] = dict(item["score"], status="unscorable", scorer="r", notes="blank")
        else:
            item["score"] = filled(item["score"], unsupported_claims=UNKNOWN)
    sheet_path.write_text(json.dumps(data), encoding="utf-8")
    assert validate_sheet(data) == []
    freeze_scores(sheet_path)
    with pytest.raises(BlindError, match="already frozen"):
        freeze_scores(sheet_path)

    rows = unblind(m, recs, sheet_path, key_path)
    by_run = {r.run_id: r for r in rows}
    assert set(by_run) == {r.run_id for r in recs}
    for rec in recs:
        got = by_run[rec.run_id]
        assert (got.assistant, got.condition, got.run_type) == (
            rec.assistant, rec.condition, rec.run_type,
        )  # fmt: skip
    scored = [r for r in rows if r.status == "scored"]
    assert len(scored) == 3
    for r in scored:
        assert r.metrics["unsupported_claims"] == UNKNOWN
        assert r.metrics["cost_usd"] == UNKNOWN
        assert r.metrics["citation_support_rate"] == 1.0
    out = tmp_path / "private" / "rows.jsonl"
    write_rows(out, rows)
    assert read_rows(out) == rows

    # Any edit after freezing blocks unblinding.
    sheet_path.write_text(json.dumps(data) + " ", encoding="utf-8")
    with pytest.raises(BlindError, match="changed after"):
        unblind(m, recs, sheet_path, key_path)


def test_score_validation() -> None:
    refs = ["R1"]
    good = filled({"must_see": {"R1": None}})
    validate_score(good, refs, "x")
    bad_cases = [
        (dict(good, status=None), "status"),
        (dict(good, must_see={"R1": None}), "must_see"),
        (dict(good, must_see={}), "exactly the reference ids"),
        (dict(good, unsupported_claims=-1), "unsupported_claims"),
        (dict(good, wrong_year_answers=None), "wrong_year_answers"),
        (
            dict(good, citations=[{"ref": "c", "resolves": False, "supports": True}]),
            "cannot support",
        ),
        (dict(good, scorer=""), "scorer"),
        (dict(good, status="unscorable", notes=""), "reason"),
    ]
    for score, message in bad_cases:
        with pytest.raises(ScoreFormatError, match=message):
            validate_score(score, refs, "x")


def test_score_metrics_keep_unknown_and_na_apart() -> None:
    base = filled({"must_see": {"R1": None, "R2": None, "R3": None, "R4": None}})
    base["must_see"] = {"R1": "recovered", "R2": "recovered", "R3": "recovered", "R4": "missed"}
    base["citations"] = [
        {"ref": "a", "resolves": True, "supports": True},
        {"ref": "b", "resolves": True, "supports": False},
    ]
    m = score_metrics(base)
    assert m["must_see_recall"] == 0.75
    assert m["must_see_missed"] == 1.0
    assert m["citation_resolve_rate"] == 1.0
    assert m["citation_support_rate"] == 0.5
    base["must_see"]["R4"] = "unknown"
    base["citations"][1]["supports"] = "unknown"
    m = score_metrics(base)
    assert m["must_see_recall"] == UNKNOWN
    assert m["citation_support_rate"] == UNKNOWN
    assert m["citation_resolve_rate"] == 1.0
    empty = filled({"must_see": {}}, citations=[])
    m = score_metrics(empty)
    assert m["must_see_recall"] == NA
    assert m["citation_resolve_rate"] == NA
    assert m["unsupported_claims"] == 0.0
