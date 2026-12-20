"""Data shapes shared by the aligner stages (SPEC §6.1, §6.3)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from filinglens.parse.normalize import count_tokens, norm_exact, norm_masked, sha1_hex

Label = Literal[
    "unchanged",
    "rollforward",
    "modified",
    "moved",
    "split",
    "merged",
    "added",
    "deleted",
]

FloatMatrix = npt.NDArray[np.float64]

SimFn = Callable[[Sequence[str], Sequence[str]], FloatMatrix]
"""Takes the masked texts of old and new paragraphs and returns a float64 array of shape
``(len(old), len(new))`` with values in ``[0, 1]``, already rounded to 6 decimals."""


class AlignmentError(Exception):
    """The edges of an alignment do not form a valid partition of the paragraphs."""


@dataclass(frozen=True, slots=True)
class Para:
    key: int  # caller's unique id (database paragraph id); opaque here
    item: str
    seq: int  # position in the filing; strictly increasing within a list
    text: str  # display text
    masked: str  # normalize.norm_masked(text)
    exact_hash: str
    masked_hash: str
    n_tokens: int
    is_table: bool = False

    @classmethod
    def from_text(cls, key: int, item: str, seq: int, text: str, is_table: bool = False) -> Para:
        masked = norm_masked(text)
        return cls(
            key=key,
            item=item,
            seq=seq,
            text=text,
            masked=masked,
            exact_hash=sha1_hex(norm_exact(text)),
            masked_hash=sha1_hex(masked),
            n_tokens=count_tokens(text),
            is_table=is_table,
        )


@dataclass(frozen=True, slots=True)
class Edge:
    label: Label
    old: tuple[int, ...]  # Para.key values in document order; length 0, 1 or 2
    new: tuple[int, ...]
    sim: float | None  # None for added/deleted; otherwise in [0, 1], 6 decimals
    n_ins: int
    n_del: int
    changed_ratio: float  # 6 decimals
    cross_item: bool = False
    stage: int = 0  # 1 anchor, 2 gap DP, 3 move, 4 split/merge, 0 leftover


@dataclass(frozen=True, slots=True)
class AlignConfig:
    tau: float = 0.50
    move_threshold: float = 0.80
    split_gain: float = 0.10
    split_containment: float = 0.80
    max_gap_cells: int = 160_000  # 400 x 400
    band: int = 50
    max_sim_cells: int = 25_000_000  # refuse to build a bigger similarity matrix
    enable_moves: bool = True  # Stage 3, within and across Items
    enable_splitmerge: bool = True  # Stage 4


@dataclass(frozen=True, slots=True)
class Match:
    """A 1-to-1 match between old list index ``i`` and new list index ``j`` of one Item."""

    i: int
    j: int
    sim: float
    stage: int
    moved: bool


@dataclass(slots=True)
class ItemState:
    """Mutable working state of one Item between the stages; not frozen."""

    old: Sequence[Para]
    new: Sequence[Para]
    matches: list[Match]  # 1-to-1 matches so far
    free_old: list[int]  # unmatched old indices, ascending
    free_new: list[int]  # unmatched new indices, ascending
    banded_gaps: int = 0  # Stage-2 gaps that fell back to the banded DP


@dataclass(frozen=True, slots=True)
class FilingAlignment:
    item_edges: dict[str, list[Edge]]  # one entry per aligned Item, canonical Item order
    cross_item_edges: list[Edge]  # label "moved", cross_item=True
    banded_gaps: int = 0  # Stage-2 gaps that fell back to the banded DP, all Items
