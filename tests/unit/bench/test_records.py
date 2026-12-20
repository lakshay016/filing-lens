from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from filinglens.bench.manifest import Manifest, load_manifest
from filinglens.bench.records import (
    RecordError,
    append_record,
    build_record,
    prompt_sha256,
    read_records,
)

from .synth import PROMPT, frozen_manifest, manifest_toml, mcp_run, run


@pytest.fixture
def manifest(tmp_path: Path) -> Manifest:
    return frozen_manifest(tmp_path)[1]


def test_live_no_tools_record(manifest: Manifest) -> None:
    rec = build_record(run(), manifest)
    assert rec.run_type == "live_no_tools"
    assert not rec.counts_as_mcp_run
    assert rec.run_class == "live"
    assert rec.valid
    assert rec.prompt_hash == prompt_sha256(PROMPT)
    assert rec.manifest_hash == manifest.manifest_hash
    assert rec.run_id.startswith("run-")


def test_only_live_mcp_counts_as_mcp_run(manifest: Manifest) -> None:
    live = build_record(mcp_run("C"), manifest)
    replay = build_record(mcp_run("C", run_type="static_replay"), manifest)
    assert live.counts_as_mcp_run
    assert not replay.counts_as_mcp_run
    assert replay.run_class == "static_replay"


def test_unknown_costs_and_tokens_stay_null(manifest: Manifest) -> None:
    rec = build_record(run(tokens_input=100, tokens_output=None), manifest)
    assert rec.cost_usd is None
    assert rec.tokens_total is None
    assert rec.to_json()["cost_usd"] is None
    rec2 = build_record(run(tokens_input=100, tokens_output=20, cost_usd=0), manifest)
    assert rec2.tokens_total == 120
    assert rec2.cost_usd == 0.0


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"run_type": "live_api"}, "run_type"),
        ({"run_type": "live_mcp"}, "condition A has no tools"),
        ({"condition": "B"}, "a live run of it is 'live_mcp'"),
        ({"tool_trace": [{"tool": "get_passage"}]}, "cannot have a tool trace"),
        ({"cost_usd": -1}, "cost_usd"),
        ({"tokens_input": 1.5}, "tokens_input"),
        ({"cost_usd": "free"}, "cost_usd"),
        ({"assistant": "nobody"}, "unknown assistant"),
        ({"question_id": "SYN-Q99"}, "unknown question"),
        ({"repeat": 3}, "repeat"),
        ({"date": "20-12-2026"}, "date"),
        ({"synthetic": False}, "synthetic"),
        ({"prompt_text": None}, "prompt_hash"),
        ({"prompt_hash": "0" * 64}, "does not match"),
        ({"inputs": ["SYN-S2"]}, "not snapshots of"),
        ({"manifest_hash": "f" * 64}, "manifest_hash"),
        ({"truncated": "no"}, "truncated"),
    ],
)
def test_invalid_records_are_rejected(
    manifest: Manifest, overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(RecordError, match=message):
        build_record(run(**overrides), manifest)


def test_unavailable_condition_is_rejected(manifest: Manifest) -> None:
    with pytest.raises(RecordError, match="unavailable for syn_y"):
        build_record(mcp_run("B", assistant="syn_y", client="SynClientY"), manifest)


def test_unfrozen_manifest_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "m.toml"
    path.write_text(manifest_toml(), encoding="utf-8")
    with pytest.raises(RecordError, match="frozen"):
        build_record(run(), load_manifest(path))


def test_protocol_deviations_are_kept_not_rejected(manifest: Manifest) -> None:
    rec = build_record(
        mcp_run(
            "B",
            tools=("search_filings", "compare_sections", "get_passage", "get_passage"),
            web_access=True,
            fresh_chat=False,
            elapsed_s=700.0,
        ),
        manifest,
    )
    assert not rec.valid
    text = " | ".join(rec.protocol_deviations)
    assert "tools outside condition B: ['compare_sections']" in text
    assert "tool calls 4 exceed the budget 3" in text
    assert "web access was enabled" in text
    assert "not a fresh isolated chat" in text
    assert "exceeds the time limit 600s" in text


def test_append_only_round_trip_and_duplicates(tmp_path: Path, manifest: Manifest) -> None:
    path = tmp_path / "runs.jsonl"
    a = build_record(run(), manifest)
    c = build_record(mcp_run("C"), manifest)
    assert append_record(path, a) == 1
    assert append_record(path, c) == 2
    assert read_records(path) == [a, c]
    with pytest.raises(RecordError, match="already recorded"):
        append_record(path, a)
    same_slot = build_record(run(output="different"), manifest)
    with pytest.raises(RecordError, match="run slot"):
        append_record(path, same_slot)
    # Same slot under another run type is a different record.
    append_record(path, build_record(run(run_type="static_replay"), manifest))
    assert len(read_records(path)) == 3


def test_edited_record_file_is_refused(tmp_path: Path, manifest: Manifest) -> None:
    path = tmp_path / "runs.jsonl"
    append_record(path, build_record(run(), manifest))
    append_record(path, build_record(mcp_run("C"), manifest))
    lines = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[0])
    entry["record"]["output"] = "edited"
    path.write_text(json.dumps(entry) + "\n" + lines[1] + "\n", encoding="utf-8")
    with pytest.raises(RecordError, match="hash chain broken"):
        read_records(path)
    path.write_text(lines[1] + "\n", encoding="utf-8")
    with pytest.raises(RecordError, match="expected seq 1"):
        read_records(path)
