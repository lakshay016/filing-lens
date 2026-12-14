"""Report paragraph link coverage for adjacent fiscal years in an R5 Item 1A snapshot."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby, pairwise
from pathlib import Path

from filinglens.r5.corpus import Passage, Snapshot, load_snapshot
from filinglens.r5.methods import LinkIndex, PairLinks


def ambiguous_runs(rows: list[Passage], stops: dict[int, str]) -> list[list[int]]:
    # Separate replacement blocks always have an equal paragraph between them.
    return [
        [p.n for p in run]
        for ambiguous, run in groupby(
            rows, key=lambda p: stops.get(p.seq, "").startswith("ambiguous_group(")
        )
        if ambiguous
    ]


def span(numbers: list[int]) -> str:
    return f"¶{numbers[0]}" if len(numbers) == 1 else f"¶{numbers[0]}-{numbers[-1]}"


def pair_row(old: list[Passage], new: list[Passage], pair: PairLinks) -> str:
    label = f"{old[0].ticker} FY{pair.old_year} → FY{pair.new_year}"
    groups = list(
        zip(
            ambiguous_runs(old, pair.forward_stop),
            ambiguous_runs(new, pair.backward_stop),
            strict=True,
        )
    )
    if [(len(a), len(b)) for a, b in groups] != pair.ambiguous:
        raise ValueError(f"{label} has inconsistent ambiguous group sizes")
    old_count = sum(len(a) for a, _ in groups)
    new_count = sum(len(b) for _, b in groups)
    linked = pair.equal + pair.replaced_1to1
    if linked + old_count + pair.removed != len(old) or linked + new_count + pair.added != len(new):
        raise ValueError(f"{label} paragraph totals do not reconcile")
    largest = "—"
    if groups:
        a, b = max(groups, key=lambda g: len(g[0]) + len(g[1]))
        largest = f"{span(a)} → {span(b)}"
    return (
        f"| {label} | {len(old)} / {len(new)} | {pair.equal} | {pair.replaced_1to1} | "
        f"{len(groups)} | {old_count} / {new_count} | {pair.removed} / {pair.added} | {largest} |"
    )


def unlinked_exact(old: list[Passage], new: list[Passage], pair: PairLinks) -> list[str]:
    old_counts = Counter(p.text for p in old)
    new_counts = Counter(p.text for p in new)
    targets = {p.text: p.n for p in new if new_counts[p.text] == 1 and p.seq not in pair.backward}
    return [
        f"¶{p.n} → ¶{targets[p.text]}"
        for p in old
        if old_counts[p.text] == 1 and p.seq not in pair.forward and p.text in targets
    ]


def report(snapshot: Snapshot) -> str:
    links = LinkIndex(snapshot.passages)
    filings: dict[tuple[int, int], list[Passage]] = defaultdict(list)
    for p in snapshot.passages:
        rows = filings[p.cik, p.fiscal_year]
        if p.n != len(rows) + 1 or (rows and p.accession != rows[0].accession):
            raise ValueError(f"{p.ticker} FY{p.fiscal_year} needs one filing numbered from ¶1")
        rows.append(p)

    lines = [
        "# Item 1A paragraph link coverage",
        "",
        f"Development snapshot SHA-256 `{snapshot.sha256}`.",
        "",
        "| Pair | Old / new | Equal | 1:1 replacements | Ambiguous groups | "
        "Ambiguous old / new | Standalone removed / added | Largest ambiguous group |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    gaps = []
    candidates = []
    for cik in sorted({p.cik for p in snapshot.passages}):
        for start, end in pairwise(sorted(snapshot.years_for(cik))):
            old, new = filings[cik, start], filings[cik, end]
            if end != start + 1:
                gaps.append(f"{old[0].ticker} FY{start} → FY{end}")
                continue
            pair = links.pair(cik, start, end)
            lines.append(pair_row(old, new, pair))
            positions = ", ".join(unlinked_exact(old, new, pair)) or "None"
            candidates.append(f"| {old[0].ticker} FY{start} → FY{end} | {positions} |")
    if gaps:
        lines.extend(["", "Skipped fiscal-year gaps — " + ", ".join(gaps) + "."])
    lines.extend(
        [
            "",
            "Each side totals equal links, 1:1 replacements, ambiguous paragraphs and "
            "standalone removals or additions. Counts describe coverage only.",
            "Largest means most paragraphs across both sides, earliest on ties. "
            "Positions start at ¶1 within each year's Item 1A.",
            "",
            "## Unlinked exact text",
            "",
            "These passages have identical verbatim text, occur once per filing within "
            "Item 1A and lack links on both sides. A move would need independent confirmation.",
            "",
            "| Pair | Old → new |",
            "|---|---|",
            *candidates,
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(report(load_snapshot(args.snapshot)))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
