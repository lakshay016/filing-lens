"""Paragraph alignment between two consecutive filings (SPEC §6)."""

from filinglens.align.anchors import find_anchors, longest_increasing, unique_matches
from filinglens.align.diff import diff_stats
from filinglens.align.dp import align_gap
from filinglens.align.engine import align_item, validate_edges
from filinglens.align.tfidf import TfidfModel, term_hash, terms
from filinglens.align.types import AlignConfig, AlignmentError, Edge, Label, Para, SimFn

__all__ = [
    "AlignConfig",
    "AlignmentError",
    "Edge",
    "Label",
    "Para",
    "SimFn",
    "TfidfModel",
    "align_gap",
    "align_item",
    "diff_stats",
    "find_anchors",
    "longest_increasing",
    "term_hash",
    "terms",
    "unique_matches",
    "validate_edges",
]
