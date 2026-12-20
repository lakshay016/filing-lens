"""Stable passage references and SEC URLs (brief R3a)."""

from __future__ import annotations

import pytest

from filinglens.mcp import ToolInputError
from filinglens.mcp.refs import PassageRef, hash_matches, make_ref, parse_ref, sec_url

HASH = "0123456789abcdef0123456789abcdef01234567"


def test_round_trip() -> None:
    ref = make_ref("0000320193-23-000106", 412, HASH)
    assert ref == "0000320193-23-000106:412:0123456789ab"
    parsed = parse_ref(ref)
    assert parsed == PassageRef("0000320193-23-000106", 412, "0123456789ab")
    assert str(parsed) == ref
    assert hash_matches(parsed, HASH)


def test_stale_hash_does_not_match() -> None:
    parsed = parse_ref("0000320193-23-000106:412:0123456789ab")
    assert not hash_matches(parsed, "f" * 40)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "0000320193-23-000106:412",
        "0000320193-23-000106:412:0123456789AB",  # upper-case hash is not what we issue
        "0000320193-23-000106:-1:0123456789ab",
        "320193-23-000106:412:0123456789ab",
        "0000320193-23-000106:412:0123456789ab:extra",
        "../../etc/passwd",
        "x" * 100,
    ],
)
def test_malformed_refs_are_rejected(bad: str) -> None:
    with pytest.raises(ToolInputError):
        parse_ref(bad)


def test_make_ref_rejects_bad_parts() -> None:
    with pytest.raises(ValueError):
        make_ref("0000320193-23-00010", 1, HASH)
    with pytest.raises(ValueError):
        make_ref("0000320193-23-000106", -1, HASH)


def test_sec_url_for_a_known_accession() -> None:
    assert (
        sec_url(320193, "0000320193-23-000106", "aapl-20230930.htm")
        == "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/aapl-20230930.htm"
    )
