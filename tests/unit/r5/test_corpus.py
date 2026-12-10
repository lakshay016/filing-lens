from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from filinglens.r5.corpus import (
    TICKER_CIK,
    CorpusError,
    load_snapshot,
    serialise,
    snapshot_from_bytes,
    write_snapshot,
)

from .synth import corpus


def test_ticker_map_is_fixed() -> None:
    assert TICKER_CIK == {"AAPL": 320193, "MSFT": 789019}


def test_write_and_load_roundtrip_with_content_derived_id(tmp_path: Path) -> None:
    passages = corpus({("MSFT", 2022): ["b one", "b two"], ("AAPL", 2021): ["a one"]})
    snap = write_snapshot(passages, tmp_path / "corpus")
    data = (tmp_path / "corpus" / f"{snap.snapshot_id}.jsonl").read_bytes()
    assert snap.sha256 == hashlib.sha256(data).hexdigest()
    assert snap.snapshot_id == snap.sha256[:12]
    loaded = load_snapshot(snap.path)  # type: ignore[arg-type]
    assert loaded.passages == snap.passages
    assert loaded.snapshot_id == snap.snapshot_id
    # sorted by (cik, fiscal_year, seq): AAPL (320193) before MSFT (789019)
    assert [p.ticker for p in loaded.passages] == ["AAPL", "MSFT", "MSFT"]


def test_serialisation_is_canonical_and_input_order_independent() -> None:
    passages = corpus({("AAPL", 2021): ["x", "y"], ("AAPL", 2022): ["z"]})
    assert serialise(passages) == serialise(list(reversed(passages)))
    first = json.loads(serialise(passages).splitlines()[0])
    assert list(first) == [
        "cik", "ticker", "company", "accession", "fiscal_year",
        "seq", "n", "text", "is_table", "exact_hash",
    ]  # fmt: skip


def test_duplicate_paragraph_and_malformed_lines_are_rejected() -> None:
    passages = corpus({("AAPL", 2021): ["x"]})
    line = serialise(passages)
    with pytest.raises(CorpusError, match="duplicate"):
        snapshot_from_bytes(line + line)
    with pytest.raises(CorpusError, match="line 1"):
        snapshot_from_bytes(b'{"cik": 1}\n')
    with pytest.raises(CorpusError, match="line 1"):
        snapshot_from_bytes(b"not json\n")
    with pytest.raises(CorpusError, match="empty"):
        snapshot_from_bytes(b"")


def test_years_for() -> None:
    snap = snapshot_from_bytes(serialise(corpus({("AAPL", 2021): ["x"], ("AAPL", 2023): ["y"]})))
    assert snap.years_for(TICKER_CIK["AAPL"]) == {2021, 2023}
    assert snap.years_for(TICKER_CIK["MSFT"]) == set()
