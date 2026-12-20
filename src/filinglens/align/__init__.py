"""Paragraph alignment between two consecutive filings (SPEC §6)."""

from filinglens.align.anchors import find_anchors, longest_increasing, unique_matches
from filinglens.align.diff import diff_stats
from filinglens.align.dp import align_gap
from filinglens.align.engine import (
    align_filing,
    align_item,
    finish_item,
    item_order_key,
    run_stages_1_to_3,
    validate_edges,
    validate_filing,
)
from filinglens.align.measures import change_intensity_raw, cosine_and_jaccard
from filinglens.align.moves import greedy_pairs
from filinglens.align.splitmerge import SplitMerge, containment, find_merges, find_splits
from filinglens.align.tfidf import TfidfModel, term_hash, terms
from filinglens.align.types import (
    AlignConfig,
    AlignmentError,
    Edge,
    FilingAlignment,
    ItemState,
    Label,
    Match,
    Para,
    SimFn,
)

__all__ = [
    "AlignConfig",
    "AlignmentError",
    "Edge",
    "FilingAlignment",
    "ItemState",
    "Label",
    "Match",
    "Para",
    "SimFn",
    "SplitMerge",
    "TfidfModel",
    "align_filing",
    "align_gap",
    "align_item",
    "change_intensity_raw",
    "containment",
    "cosine_and_jaccard",
    "diff_stats",
    "find_anchors",
    "find_merges",
    "find_splits",
    "finish_item",
    "greedy_pairs",
    "item_order_key",
    "longest_increasing",
    "run_stages_1_to_3",
    "term_hash",
    "terms",
    "unique_matches",
    "validate_edges",
    "validate_filing",
]
