"""The two retrieval methods and the shared budget walk (R5 design: "Methods", "Budget").

Both methods take the same ranking and the same budget. The baseline walks the ranking.
The history method first follows paragraph links from the top-ranked seeds through the
requested years, then fills the rest of the budget from the same ranking.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from filinglens.compare.diff import diff_paragraphs
from filinglens.compare.load import Para
from filinglens.r5.corpus import Passage
from filinglens.r5.lexical import Ranked

BASELINE = "baseline"
HISTORY = "history"

BUDGET_WORDS = 800
SEED_COUNT = 3

PassageKey = tuple[int, int, int]  # (cik, fiscal_year, seq)


# ---- budget walk ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Pick:
    passage: Passage
    score: float
    rank: int | None  # position in the ranking; None for a linked paragraph that scored 0
    via: str  # "ranking" | "chain" | "fill"
    seed_rank: int | None = None

    def to_trace(self) -> dict[str, Any]:
        p = self.passage
        return {
            "cik": p.cik,
            "fiscal_year": p.fiscal_year,
            "accession": p.accession,
            "seq": p.seq,
            "n": p.n,
            "exact_hash": p.exact_hash,
            "words": p.words,
            "score": self.score,
            "rank": self.rank,
            "via": self.via,
            "seed_rank": self.seed_rank,
        }


@dataclass(frozen=True, slots=True)
class Skip:
    fiscal_year: int
    seq: int
    n: int
    words: int
    remaining: int  # budget left when the passage was first turned away
    via: str

    def to_trace(self) -> dict[str, Any]:
        return {
            "fiscal_year": self.fiscal_year,
            "seq": self.seq,
            "n": self.n,
            "words": self.words,
            "remaining": self.remaining,
            "via": self.via,
        }


class BudgetWalk:
    """Selects whole passages while they fit; a passage that does not fit is skipped."""

    def __init__(self, budget: int, ranked: Sequence[Ranked]) -> None:
        self.budget = budget
        self.remaining = budget
        self.picks: list[Pick] = []
        self.skipped: list[Skip] = []
        self._selected: set[PassageKey] = set()
        self._skipped: set[PassageKey] = set()
        self._ranked = {r.passage.key: r for r in ranked}

    def offer(self, passage: Passage, via: str, seed_rank: int | None = None) -> str:
        """Try to select ``passage``; returns the outcome for the trace.

        ``selected`` | ``already_selected`` | ``skipped_too_long``. Every selected passage is
        charged its own word count, so identical text in two years is charged twice.
        """
        if passage.key in self._selected:
            return "already_selected"
        words = passage.words
        if words > self.remaining:
            if passage.key not in self._skipped:
                self._skipped.add(passage.key)
                self.skipped.append(
                    Skip(passage.fiscal_year, passage.seq, passage.n, words, self.remaining, via)
                )
            return "skipped_too_long"
        ranked = self._ranked.get(passage.key)
        self.picks.append(
            Pick(
                passage,
                ranked.score if ranked else 0.0,
                ranked.rank if ranked else None,
                via,
                seed_rank,
            )
        )
        self._selected.add(passage.key)
        self.remaining -= words
        return "selected"

    @property
    def words_used(self) -> int:
        return self.budget - self.remaining


@dataclass(slots=True)
class MethodResult:
    method: str
    budget: int
    picks: list[Pick]
    skipped: list[Skip]
    words_used: int
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def unused(self) -> int:
        return self.budget - self.words_used

    @property
    def passages(self) -> list[Passage]:
        return [p.passage for p in self.picks]

    def to_trace(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "budget_words": self.budget,
            "words_used": self.words_used,
            "unused_words": self.unused,
            "selected": [p.to_trace() for p in self.picks],
            "skipped_too_long": [s.to_trace() for s in self.skipped],
            **self.extras,
        }


# ---- baseline -------------------------------------------------------------------------


def run_baseline(ranking: Sequence[Ranked], budget: int = BUDGET_WORDS) -> MethodResult:
    walk = BudgetWalk(budget, ranking)
    for r in ranking:
        if walk.remaining == 0:
            break
        walk.offer(r.passage, "ranking")
    return MethodResult(BASELINE, budget, walk.picks, walk.skipped, walk.words_used)


# ---- paragraph links ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Link:
    seq: int  # seq of the linked paragraph in the neighbouring year
    status: str  # "equal" | "replaced_1to1"


@dataclass(slots=True)
class PairLinks:
    """Links between two consecutive requested years of one company."""

    old_year: int
    new_year: int
    missing: tuple[int, ...] = ()  # requested years absent from the snapshot
    forward: dict[int, Link] = field(default_factory=dict)  # old seq -> new seq
    backward: dict[int, Link] = field(default_factory=dict)  # new seq -> old seq
    forward_stop: dict[int, str] = field(default_factory=dict)  # old seq -> why no link
    backward_stop: dict[int, str] = field(default_factory=dict)  # new seq -> why no link
    equal: int = 0
    replaced_1to1: int = 0
    ambiguous: list[tuple[int, int]] = field(default_factory=list)  # (old count, new count)
    removed: int = 0
    added: int = 0

    def diagnostics(self) -> dict[str, Any]:
        out: dict[str, Any] = {"from_fiscal_year": self.old_year, "to_fiscal_year": self.new_year}
        if self.missing:
            out["diagnostics"] = [f"missing_year(FY{y})" for y in self.missing]
            return out
        out.update(
            equal=self.equal,
            replaced_1to1=self.replaced_1to1,
            ambiguous_groups=[f"ambiguous_group(old={k},new={m})" for k, m in self.ambiguous],
            break_removed=self.removed,
            break_added=self.added,
        )
        return out


class LinkIndex:
    """Paragraph links per (company, consecutive year pair), computed once and cached."""

    def __init__(self, passages: Sequence[Passage]) -> None:
        self._by_key: dict[PassageKey, Passage] = {p.key: p for p in passages}
        grouped: dict[tuple[int, int], list[Passage]] = {}
        for p in passages:
            grouped.setdefault((p.cik, p.fiscal_year), []).append(p)
        self._paras: dict[tuple[int, int], list[Para]] = {
            k: [
                Para(seq=p.seq, n=p.n, heading_path=(), text=p.text, is_table=p.is_table)
                for p in sorted(v, key=lambda q: q.seq)
            ]
            for k, v in grouped.items()
        }
        self._cache: dict[tuple[int, int, int], PairLinks] = {}

    def passage(self, cik: int, year: int, seq: int) -> Passage:
        return self._by_key[(cik, year, seq)]

    def pair(self, cik: int, old_year: int, new_year: int) -> PairLinks:
        key = (cik, old_year, new_year)
        cached = self._cache.get(key)
        if cached is None:
            cached = self._build(cik, old_year, new_year)
            self._cache[key] = cached
        return cached

    def _build(self, cik: int, old_year: int, new_year: int) -> PairLinks:
        links = PairLinks(old_year, new_year)
        old = self._paras.get((cik, old_year))
        new = self._paras.get((cik, new_year))
        missing = tuple(y for y, side in ((old_year, old), (new_year, new)) if side is None)
        if old is None or new is None:
            links.missing = missing
            return links
        for op in diff_paragraphs(old, new):
            if op.kind == "equal":
                for o, n in zip(op.old, op.new, strict=True):
                    links.forward[o.seq] = Link(n.seq, "equal")
                    links.backward[n.seq] = Link(o.seq, "equal")
                links.equal += len(op.old)
            elif op.kind == "replaced" and len(op.old) == 1 and len(op.new) == 1:
                o, n = op.old[0], op.new[0]
                links.forward[o.seq] = Link(n.seq, "replaced_1to1")
                links.backward[n.seq] = Link(o.seq, "replaced_1to1")
                links.replaced_1to1 += 1
            elif op.kind == "replaced":
                reason = f"ambiguous_group(old={len(op.old)},new={len(op.new)})"
                links.ambiguous.append((len(op.old), len(op.new)))
                for o in op.old:
                    links.forward_stop[o.seq] = reason
                for n in op.new:
                    links.backward_stop[n.seq] = reason
            elif op.kind == "removed":
                for o in op.old:
                    links.forward_stop[o.seq] = "break_removed"
                links.removed += len(op.old)
            else:  # added
                for n in op.new:
                    links.backward_stop[n.seq] = "break_added"
                links.added += len(op.new)
        return links


# ---- history --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Chain:
    members: tuple[tuple[Passage, str], ...]  # (passage, status of the link that reached it)
    backward_stop: str
    forward_stop: str


def build_chain(links: LinkIndex, seed: Passage, years: Sequence[int]) -> Chain:
    """Follow links from ``seed`` backward and forward through ``years`` (ascending).

    Stops in each direction at the first missing link and records why. Only links between
    consecutive requested years exist, so a chain never leaves the requested years or the
    company, and an unlinked paragraph is never added.
    """
    ys = sorted(years)
    cik = seed.cik
    idx = ys.index(seed.fiscal_year)

    back: list[tuple[Passage, str]] = []
    seq = seed.seq
    back_stop = "start_of_requested_years"
    for i in range(idx, 0, -1):
        pair = links.pair(cik, ys[i - 1], ys[i])
        if pair.missing:
            back_stop = ",".join(f"missing_year(FY{y})" for y in pair.missing)
            break
        link = pair.backward.get(seq)
        if link is None:
            back_stop = pair.backward_stop[seq]
            break
        seq = link.seq
        back.append((links.passage(cik, ys[i - 1], seq), link.status))

    fwd: list[tuple[Passage, str]] = []
    seq = seed.seq
    fwd_stop = "end_of_requested_years"
    for i in range(idx, len(ys) - 1):
        pair = links.pair(cik, ys[i], ys[i + 1])
        if pair.missing:
            fwd_stop = ",".join(f"missing_year(FY{y})" for y in pair.missing)
            break
        link = pair.forward.get(seq)
        if link is None:
            fwd_stop = pair.forward_stop[seq]
            break
        seq = link.seq
        fwd.append((links.passage(cik, ys[i + 1], seq), link.status))

    members = [*reversed(back), (seed, "seed"), *fwd]
    return Chain(tuple(members), back_stop, fwd_stop)


def run_history(
    ranking: Sequence[Ranked],
    links: LinkIndex,
    cik: int,
    years: Sequence[int],
    budget: int = BUDGET_WORDS,
    seeds: int = SEED_COUNT,
) -> MethodResult:
    walk = BudgetWalk(budget, ranking)
    seed_traces: list[dict[str, Any]] = []
    for seed in ranking[:seeds]:
        chain = build_chain(links, seed.passage, years)
        member_traces: list[dict[str, Any]] = []
        for passage, status in chain.members:
            outcome = walk.offer(passage, "chain", seed.rank)
            member_traces.append(
                {
                    "fiscal_year": passage.fiscal_year,
                    "seq": passage.seq,
                    "n": passage.n,
                    "words": passage.words,
                    "link": status,
                    "outcome": outcome,
                }
            )
        seed_traces.append(
            {
                "seed_rank": seed.rank,
                "seed_score": seed.score,
                "seed_fiscal_year": seed.passage.fiscal_year,
                "seed_seq": seed.passage.seq,
                "members": member_traces,
                "backward_stop": chain.backward_stop,
                "forward_stop": chain.forward_stop,
            }
        )
    for r in ranking:
        if walk.remaining == 0:
            break
        walk.offer(r.passage, "fill")
    ys = sorted(years)
    pair_diagnostics = [links.pair(cik, a, b).diagnostics() for a, b in pairwise(ys)]
    extras = {
        "seed_count": seeds,
        "chains": seed_traces,
        "link_diagnostics": pair_diagnostics,
        "single_year": len(ys) == 1,
    }
    return MethodResult(HISTORY, budget, walk.picks, walk.skipped, walk.words_used, extras)
