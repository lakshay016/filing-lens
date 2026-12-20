"""Stable passage references and SEC URLs (brief R3a, "Stable reference", "Citation").

A reference is ``{accession}:{seq}:{exact_hash[:12]}``. The hash prefix ties it to the
exact text that was served: after a re-parse that changes the paragraph, the reference
is rejected instead of silently pointing at different text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from filinglens.edgar.index import document_url
from filinglens.mcp import ToolInputError

HASH_CHARS = 12
MAX_REF_CHARS = 64

ACCESSION_RE = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_REF_RE = re.compile(r"^(\d{10}-\d{2}-\d{6}):(\d{1,7}):([0-9a-f]{12})$")


@dataclass(frozen=True, slots=True)
class PassageRef:
    accession: str
    seq: int
    hash_prefix: str

    def __str__(self) -> str:
        return f"{self.accession}:{self.seq}:{self.hash_prefix}"


def make_ref(accession: str, seq: int, exact_hash: str) -> str:
    """The stable reference of a stored paragraph."""
    if not ACCESSION_RE.match(accession):
        raise ValueError(f"malformed accession {accession!r}")
    if seq < 0:
        raise ValueError(f"negative seq {seq}")
    prefix = exact_hash.strip().lower()[:HASH_CHARS]
    if len(prefix) != HASH_CHARS:
        raise ValueError("exact_hash is shorter than the reference prefix")
    return f"{accession}:{seq}:{prefix}"


def parse_ref(ref: str) -> PassageRef:
    """Parse a reference; anything that is not exactly the documented form is rejected."""
    if not isinstance(ref, str) or len(ref) > MAX_REF_CHARS:
        raise ToolInputError("ref must be a string of the form 'accession:seq:hash12'")
    match = _REF_RE.match(ref.strip())
    if match is None:
        raise ToolInputError(
            f"malformed ref {ref!r}: expected 'accession:seq:hash12', for example "
            "'0000320193-23-000106:412:0123456789ab'"
        )
    return PassageRef(match.group(1), int(match.group(2)), match.group(3))


def hash_matches(ref: PassageRef, exact_hash: str) -> bool:
    return exact_hash.strip().lower()[:HASH_CHARS] == ref.hash_prefix


def sec_url(cik: int, accession: str, primary_document: str) -> str:
    """``https://www.sec.gov/Archives/edgar/data/{cik}/{accession without dashes}/{doc}``.

    No anchor is claimed; the heading path and the text locate the passage.
    """
    return document_url(cik, accession, primary_document)
