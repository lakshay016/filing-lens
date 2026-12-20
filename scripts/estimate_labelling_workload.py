"""Estimate the hand-labelling workload for the alignment gold pairs (SPEC §6.5).

For every ``[[pairs]]`` and ``[[restructuring_candidates]]`` entry of
``eval/alignment/sample.toml`` and for Items 1A and 7, count the old and new paragraphs,
the links the labelling tool pre-fills (an ``exact_hash`` that occurs exactly once on each
side) and the paragraphs the author still has to place.

Reads only ``sample.toml`` and the ``paragraph`` table. It never touches the alignment
tables, ``filinglens.align`` or any similarity score, so it cannot influence the labels.

    uv run python scripts/estimate_labelling_workload.py
"""

import argparse
import statistics
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.db.session import session_scope

ITEMS = ("1A", "7")
DEV_PAIRS = 10
DEFAULT_SAMPLE = Path("eval/alignment/sample.toml")


@dataclass(frozen=True, slots=True)
class Workload:
    n_old: int
    n_new: int
    prefilled: int

    @property
    def remaining_old(self) -> int:
        return self.n_old - self.prefilled

    @property
    def remaining_new(self) -> int:
        return self.n_new - self.prefilled

    @property
    def remaining(self) -> int:
        """Paragraphs the author must place: unassigned old plus unassigned new."""
        return self.remaining_old + self.remaining_new


def workload(old_hashes: Sequence[str], new_hashes: Sequence[str]) -> Workload:
    """Count what the tool pre-fills: hashes occurring exactly once on each side."""
    old_counts = Counter(old_hashes)
    new_counts = Counter(new_hashes)
    prefilled = sum(1 for h, n in old_counts.items() if n == 1 and new_counts.get(h) == 1)
    return Workload(len(old_hashes), len(new_hashes), prefilled)


@dataclass(frozen=True, slots=True)
class PairRow:
    kind: str
    label: str
    old_accession: str
    new_accession: str
    items: dict[str, Workload]

    @property
    def remaining(self) -> int:
        return sum(w.remaining for w in self.items.values())


def summarise(values: Sequence[int], n: int = DEV_PAIRS) -> dict[str, float]:
    """Median, range and the 10-pair totals: median-based, cheapest ten, dearest ten."""
    ordered = sorted(values)
    median = statistics.median(ordered)
    return {
        "median": median,
        "min": ordered[0],
        "max": ordered[-1],
        "total_median_based": median * n,
        "total_low": sum(ordered[:n]),
        "total_high": sum(ordered[-n:]),
    }


def read_sample(path: Path) -> list[tuple[str, str, str, str]]:
    """(kind, label, old_accession, new_accession) for every drawn pair and candidate."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    rows: list[tuple[str, str, str, str]] = []
    for kind, key in (("drawn", "pairs"), ("candidate", "restructuring_candidates")):
        for p in data.get(key, []):
            label = f"{p.get('ticker') or 'CIK ' + str(p['cik'])} FY{p['fiscal_year']}"
            rows.append((kind, label, p["old_accession"], p["new_accession"]))
    return rows


def item_hashes(session: Session, accession: str, item: str) -> list[str]:
    rows = session.execute(
        sa.text(
            "SELECT p.exact_hash FROM paragraph p JOIN filing f ON f.id = p.filing_id "
            "WHERE f.accession = :acc AND p.item = :item ORDER BY p.seq"
        ),
        {"acc": accession, "item": item},
    ).scalars()
    return list(rows)


def collect(sample: Path) -> list[PairRow]:
    out: list[PairRow] = []
    with session_scope() as session:
        for kind, label, old_acc, new_acc in read_sample(sample):
            items = {
                item: workload(
                    item_hashes(session, old_acc, item), item_hashes(session, new_acc, item)
                )
                for item in ITEMS
            }
            out.append(PairRow(kind, label, old_acc, new_acc, items))
    return out


def _cell(w: Workload) -> str:
    return f"{w.n_old} / {w.n_new} / {w.prefilled} / {w.remaining_old} / {w.remaining_new}"


def _summary_line(name: str, values: Sequence[int]) -> str:
    s = summarise(values)
    return (
        f"{name} ({len(values)} pairs): median {s['median']:.0f}, range "
        f"{s['min']:.0f}-{s['max']:.0f}; 10 pairs: "
        f"median-based {s['total_median_based']:.0f}, "
        f"cheapest ten {s['total_low']:.0f}, dearest ten {s['total_high']:.0f} "
        "paragraphs to place."
    )


def render(rows: Sequence[PairRow]) -> str:
    lines = [
        "| Kind | Pair | 1A: old / new / prefilled / left old / left new "
        "| 7: old / new / prefilled / left old / left new | Left to place (1A+7) |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r.kind} | {r.label} | {_cell(r.items['1A'])} | {_cell(r.items['7'])} "
            f"| {r.remaining} |"
        )
    groups = [
        (kind, [r.remaining for r in rows if r.kind == kind]) for kind in ("drawn", "candidate")
    ]
    groups.append(("all", [r.remaining for r in rows]))
    for name, values in groups:
        if values:
            lines.extend(["", _summary_line(name, values)])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    args = parser.parse_args()
    print(render(collect(args.sample)))


if __name__ == "__main__":
    main()
