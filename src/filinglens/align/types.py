"""Data shapes shared by the aligner stages (SPEC §6.1, §6.3)."""

from __future__ import annotations

import dataclasses
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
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

    @classmethod
    def from_toml(cls, path: Path) -> AlignConfig:
        """Read top-level keys named like the fields; omitted fields keep the spec defaults.

        An unknown key, a value of the wrong type, or a threshold outside ``[0, 1]`` raises
        ``ValueError``. An integer is accepted for a float field.
        """
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        defaults = cls()
        names = [f.name for f in dataclasses.fields(cls)]
        values: dict[str, float | int | bool] = {n: getattr(defaults, n) for n in names}
        for name, value in data.items():
            if name not in values:
                raise ValueError(f"{path}: unknown setting {name!r}")
            expected = type(values[name])
            if expected is float and type(value) is int:
                value = float(value)
            if type(value) is not expected:
                raise ValueError(
                    f"{path}: {name} must be {expected.__name__}, got {type(value).__name__}"
                )
            if name in _THRESHOLDS and not 0.0 <= value <= 1.0:
                raise ValueError(f"{path}: {name} must be in [0, 1], got {value}")
            values[name] = value

        def num(name: str) -> float:
            v = values[name]
            assert isinstance(v, float)
            return v

        def whole(name: str) -> int:
            v = values[name]
            assert isinstance(v, int) and not isinstance(v, bool)
            return v

        def flag(name: str) -> bool:
            v = values[name]
            assert isinstance(v, bool)
            return v

        return cls(
            tau=num("tau"),
            move_threshold=num("move_threshold"),
            split_gain=num("split_gain"),
            split_containment=num("split_containment"),
            max_gap_cells=whole("max_gap_cells"),
            band=whole("band"),
            max_sim_cells=whole("max_sim_cells"),
            enable_moves=flag("enable_moves"),
            enable_splitmerge=flag("enable_splitmerge"),
        )


_THRESHOLDS = ("tau", "move_threshold", "split_gain", "split_containment")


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
