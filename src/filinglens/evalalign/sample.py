"""Sampling of the gold-data pairs (SPEC §6.5, task 1.9).

Candidate pairs are computed from ``filing`` and ``paragraph`` rows with the same planning
rule the aligner uses (one filing per fiscal year, periods 270 to 460 days apart). This
module never calls the aligner and never measures paragraph similarity: the only text
comparison is the heading-change score, a ``difflib`` ratio over heading lists.
"""

from __future__ import annotations

import difflib
import json
import random
import tomllib
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.compare.load import FilingRef, Gap, filings_for, plan_pairs
from filinglens.db.models import Company, Filing, Paragraph
from filinglens.edgar.index import sic_division
from filinglens.edgar.universe import Universe
from filinglens.evalalign.gold import ITEMS
from filinglens.parse.items import item_status

ERAS: tuple[str, ...] = ("2006-2012", "2013-2019", "2020-")
TERCILES: tuple[str, ...] = ("short", "medium", "long")
DEFAULT_SEED = 20261115
MAX_PER_COMPANY = 2
RESTRUCTURING_LISTED = 15


class SampleError(ValueError):
    """The sample cannot be drawn, read or split as asked.

    ``problems`` holds the message(s) as plain strings built from data (paths, field
    names, counts), never from another exception's text, so the labelling server can
    show them without exposing exception internals.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.problems: list[str] = [message]


def _field_problem(exc: Exception) -> str:
    if isinstance(exc, KeyError) and exc.args:
        return f"missing field {str(exc.args[0])!r}"
    return "a field has the wrong type or value"


@dataclass(frozen=True, slots=True)
class Candidate:
    cik: int
    ticker: str
    company: str
    division: str
    old_accession: str
    new_accession: str
    fiscal_year: int  # of the new filing
    period_new: date
    chars: int  # Item 1A + Item 7 characters of the new filing
    tercile: str
    heading_score: float

    @property
    def era(self) -> str:
        return era_of(self.period_new)

    @property
    def stratum(self) -> str:
        return f"{self.division} | {self.era} | {self.tercile}"


@dataclass(frozen=True, slots=True)
class SamplePair:
    cik: int
    ticker: str
    old_accession: str
    new_accession: str
    fiscal_year: int
    stratum: str
    restructured: bool = False
    split: str = ""  # "dev", "test" or "" until assigned
    heading_change_score: float | None = None


@dataclass(frozen=True, slots=True)
class SampleFile:
    seed: int
    universe: str
    created: str
    parser_version: str
    pairs: tuple[SamplePair, ...]
    restructuring_candidates: tuple[SamplePair, ...] = ()
    exclude_universes: tuple[str, ...] = ()


def pair_of(c: Candidate) -> SamplePair:
    return SamplePair(
        cik=c.cik,
        ticker=c.ticker,
        old_accession=c.old_accession,
        new_accession=c.new_accession,
        fiscal_year=c.fiscal_year,
        stratum=c.stratum,
        heading_change_score=round(c.heading_score, 4),
    )


# ------------------------------------------------------------------------ pure helpers


def era_of(period: date) -> str:
    """Era of the new filing's period of report. Years before 2006 fall into the first era."""
    if period.year <= 2012:
        return ERAS[0]
    if period.year <= 2019:
        return ERAS[1]
    return ERAS[2]


def terciles(chars_by_key: Mapping[str, int]) -> dict[str, str]:
    """Length terciles by rank (ties broken by key), so each holds a third of the pairs."""
    ordered = sorted(chars_by_key, key=lambda k: (chars_by_key[k], k))
    n = len(ordered)
    return {key: TERCILES[min(2, i * 3 // n)] for i, key in enumerate(ordered)}


def headings_of(paths: Iterable[Sequence[str]]) -> list[str]:
    """Level-2 and level-3 heading texts, in order of first appearance.

    ``paragraph.heading_path`` keeps the heading texts of a paragraph from the outermost
    in (the Item's own heading is not included and levels are not stored), so the first
    two entries are the level-2 and level-3 headings.
    """
    seen: set[str] = set()
    out: list[str] = []
    for path in paths:
        for text in path[:2]:
            key = " ".join(text.split()).casefold()
            if key and key not in seen:
                seen.add(key)
                out.append(key)
    return out


def heading_change_score(old_headings: Sequence[str], new_headings: Sequence[str]) -> float:
    """``1 - SequenceMatcher ratio`` over two heading lists; 0 when both are empty."""
    if not old_headings and not new_headings:
        return 0.0
    return 1.0 - difflib.SequenceMatcher(None, old_headings, new_headings).ratio()


def draw_pairs(
    candidates: Sequence[Candidate],
    seed: int,
    n: int,
    max_per_company: int = MAX_PER_COMPANY,
) -> list[Candidate]:
    """Shuffle each stratum, then take one pair per stratum per round (strata sorted by name).

    At most ``max_per_company`` pairs per company. Stops at ``n`` pairs or when no stratum
    can supply another one. Deterministic for a seed.
    """
    rng = random.Random(seed)
    strata: dict[str, list[Candidate]] = defaultdict(list)
    for c in sorted(candidates, key=lambda c: (c.old_accession, c.new_accession)):
        strata[c.stratum].append(c)
    queues = {name: strata[name] for name in sorted(strata)}
    for name in queues:
        rng.shuffle(queues[name])
    taken: list[Candidate] = []
    per_company: dict[int, int] = defaultdict(int)
    while len(taken) < n:
        progressed = False
        for name in queues:
            queue = queues[name]
            while queue and per_company[queue[0].cik] >= max_per_company:
                queue.pop(0)
            if not queue:
                continue
            pick = queue.pop(0)
            taken.append(pick)
            per_company[pick.cik] += 1
            progressed = True
            if len(taken) >= n:
                break
        if not progressed:
            break
    return taken


def restructuring_candidates(
    candidates: Sequence[Candidate], drawn: Sequence[Candidate], limit: int = RESTRUCTURING_LISTED
) -> list[Candidate]:
    """The highest heading-change scores among pairs that were not drawn."""
    skip = {(c.old_accession, c.new_accession) for c in drawn}
    rest = [c for c in candidates if (c.old_accession, c.new_accession) not in skip]
    rest.sort(key=lambda c: (-c.heading_score, c.old_accession, c.new_accession))
    return rest[:limit]


def stratum_report(
    candidates: Sequence[Candidate], drawn: Sequence[Candidate]
) -> tuple[dict[str, tuple[int, int]], list[str], list[str]]:
    """``{stratum: (candidates, drawn)}``, the empty strata, and the eras with no candidate.

    The grid of strata is every division seen among the candidates times every era and
    length tercile, so a sparse universe is reported, not an error.
    """
    have: dict[str, int] = defaultdict(int)
    got: dict[str, int] = defaultdict(int)
    for c in candidates:
        have[c.stratum] += 1
    for c in drawn:
        got[c.stratum] += 1
    divisions = sorted({c.division for c in candidates})
    grid = [f"{d} | {e} | {t}" for d in divisions for e in ERAS for t in TERCILES]
    empty = [s for s in grid if s not in have]
    eras_empty = [e for e in ERAS if not any(c.era == e for c in candidates)]
    table = {s: (have[s], got.get(s, 0)) for s in sorted(have)}
    return table, empty, eras_empty


def assign_split(
    pairs: Sequence[SamplePair],
    seed: int,
    dev_size: int = 10,
    min_dev_restructured: int = 2,
    min_test_restructured: int = 4,
) -> list[SamplePair]:
    """Mark ``dev_size`` pairs ``dev`` and the rest ``test``; same seed, same split.

    Keeps at least ``min_dev_restructured`` restructured pairs in dev and
    ``min_test_restructured`` in test. Returns the pairs in their original order.
    """
    need = min_dev_restructured + min_test_restructured
    restructured = [p for p in pairs if p.restructured]
    if len(restructured) < need:
        raise SampleError(
            f"{len(restructured)} restructured pair(s) marked; at least {need} are needed "
            f"({min_dev_restructured} dev + {min_test_restructured} test)"
        )
    if not min_dev_restructured <= dev_size <= len(pairs) - min_test_restructured:
        raise SampleError(f"cannot take {dev_size} dev pairs out of {len(pairs)}")
    rng = random.Random(seed)

    def key(p: SamplePair) -> tuple[str, str]:
        return (p.old_accession, p.new_accession)

    restr = sorted(restructured, key=key)
    plain = sorted((p for p in pairs if not p.restructured), key=key)
    rng.shuffle(restr)
    rng.shuffle(plain)
    dev = restr[:min_dev_restructured]
    test = restr[min_dev_restructured:need]
    pool = restr[need:] + plain
    rng.shuffle(pool)
    more = dev_size - len(dev)
    dev += pool[:more]
    test += pool[more:]
    dev_keys = {key(p) for p in dev}
    return [replace(p, split="dev" if key(p) in dev_keys else "test") for p in pairs]


# ------------------------------------------------------------------------------ database


def companies_of(session: Session, universe: Universe) -> set[int]:
    """CIKs of the universe's companies, matched on the stored ticker or the explicit CIK."""
    rows = session.execute(sa.select(Company.cik, Company.ticker)).all()
    tickers = {t.upper() for t in universe.tickers}
    ciks = set(universe.ciks)
    return {r.cik for r in rows if r.cik in ciks or (r.ticker or "").upper() in tickers}


def collect_candidates(
    session: Session, universe: Universe, exclude: Iterable[Universe] = ()
) -> list[Candidate]:
    """Consecutive-year pairs of the universe with Items 1A and 7 ``ok`` on both sides."""
    excluded: set[int] = set()
    for other in exclude:
        excluded |= companies_of(session, other)
    ciks = sorted(companies_of(session, universe) - excluded)
    if not ciks:
        return []
    refs = filings_for(session, universe, ciks)
    by_cik: dict[int, list[FilingRef]] = defaultdict(list)
    for ref in refs:
        by_cik[ref.cik].append(ref)
    planned: list[tuple[FilingRef, FilingRef]] = []
    for filings in by_cik.values():
        for item in plan_pairs(filings):
            if not isinstance(item, Gap):
                planned.append(item)
    if not planned:
        return []

    ids = sorted({r.filing_id for pair in planned for r in pair})
    notes = dict(
        session.execute(sa.select(Filing.id, Filing.parse_notes).where(Filing.id.in_(ids))).all()
    )

    def usable(ref: FilingRef) -> bool:
        n = notes.get(ref.filing_id)
        return n is not None and all(item_status(n, i) == "ok" for i in ITEMS)

    planned = [(o, n) for o, n in planned if usable(o) and usable(n)]
    if not planned:
        return []

    ids = sorted({r.filing_id for pair in planned for r in pair})
    chars = dict(
        session.execute(
            sa.select(Paragraph.filing_id, sa.func.sum(sa.func.length(Paragraph.text)))
            .where(Paragraph.filing_id.in_(ids), Paragraph.item.in_(ITEMS))
            .group_by(Paragraph.filing_id)
        ).all()
    )
    paths: dict[tuple[int, str], list[list[str]]] = defaultdict(list)
    for row in session.execute(
        sa.select(Paragraph.filing_id, Paragraph.item, Paragraph.heading_path)
        .where(Paragraph.filing_id.in_(ids), Paragraph.item.in_(ITEMS))
        .order_by(Paragraph.filing_id, Paragraph.item, Paragraph.seq)
    ):
        paths[(row.filing_id, row.item)].append(list(row.heading_path))
    company_rows = {
        r.cik: r
        for r in session.execute(
            sa.select(Company.cik, Company.name, Company.ticker, Company.sic, Company.sector).where(
                Company.cik.in_(ciks)
            )
        )
    }

    def item_headings(filing_id: int) -> list[str]:
        out: list[str] = []
        for item in ITEMS:
            out += [f"{item}:{h}" for h in headings_of(paths[(filing_id, item)])]
        return out

    keyed = {f"{o.accession}|{n.accession}": int(chars.get(n.filing_id, 0)) for o, n in planned}
    tiers = terciles(keyed)
    out: list[Candidate] = []
    for old, new in planned:
        company = company_rows[new.cik]
        key = f"{old.accession}|{new.accession}"
        out.append(
            Candidate(
                cik=new.cik,
                ticker=(company.ticker or "").upper(),
                company=company.name,
                division=company.sector or sic_division(company.sic) or "Unknown",
                old_accession=old.accession,
                new_accession=new.accession,
                fiscal_year=new.fiscal_year,
                period_new=new.period_of_report,
                chars=keyed[key],
                tercile=tiers[key],
                heading_score=heading_change_score(
                    item_headings(old.filing_id), item_headings(new.filing_id)
                ),
            )
        )
    out.sort(key=lambda c: (c.cik, c.new_accession))
    return out


# ------------------------------------------------------------------------------ sample.toml


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(str(value))  # a JSON string is a valid TOML basic string


def _pair_block(name: str, pair: SamplePair) -> list[str]:
    lines = [
        "",
        f"[[{name}]]",
        f"cik = {pair.cik}",
        f"ticker = {_toml_value(pair.ticker)}",
        f"old_accession = {_toml_value(pair.old_accession)}",
        f"new_accession = {_toml_value(pair.new_accession)}",
        f"fiscal_year = {pair.fiscal_year}",
        f"stratum = {_toml_value(pair.stratum)}",
        f"restructured = {_toml_value(pair.restructured)}",
        f"split = {_toml_value(pair.split)}",
    ]
    if pair.heading_change_score is not None:
        lines.append(f"heading_change_score = {_toml_value(pair.heading_change_score)}")
    return lines


def dumps_sample(sample: SampleFile) -> str:
    lines = [
        f"seed = {sample.seed}",
        f"universe = {_toml_value(sample.universe)}",
        f"exclude_universes = {_toml_value(list(sample.exclude_universes))}",
        f"created = {_toml_value(sample.created)}",
        f"parser_version = {_toml_value(sample.parser_version)}",
    ]
    for pair in sample.pairs:
        lines += _pair_block("pairs", pair)
    for pair in sample.restructuring_candidates:
        lines += _pair_block("restructuring_candidates", pair)
    return "\n".join(lines) + "\n"


def _read_pair(raw: Mapping[str, Any], where: str) -> SamplePair:
    try:
        score = raw.get("heading_change_score")
        return SamplePair(
            cik=int(raw["cik"]),
            ticker=str(raw.get("ticker", "")),
            old_accession=str(raw["old_accession"]),
            new_accession=str(raw["new_accession"]),
            fiscal_year=int(raw["fiscal_year"]),
            stratum=str(raw.get("stratum", "")),
            restructured=bool(raw.get("restructured", False)),
            split=str(raw.get("split", "")),
            heading_change_score=float(score) if score is not None else None,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SampleError(f"{where}: bad pair entry: {_field_problem(exc)}") from exc


def read_sample(path: Path) -> SampleFile:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise SampleError(f"{path}: cannot be read") from exc
    except tomllib.TOMLDecodeError as exc:
        raise SampleError(f"{path}: invalid TOML") from exc
    pairs = tuple(_read_pair(p, str(path)) for p in data.get("pairs", []))
    cands = tuple(_read_pair(p, str(path)) for p in data.get("restructuring_candidates", []))
    for pair in pairs:
        if pair.split not in ("", "dev", "test"):
            raise SampleError(f"{path}: split must be dev, test or empty, got {pair.split!r}")
    try:
        return SampleFile(
            seed=int(data["seed"]),
            universe=str(data["universe"]),
            created=str(data.get("created", "")),
            parser_version=str(data.get("parser_version", "")),
            pairs=pairs,
            restructuring_candidates=cands,
            exclude_universes=tuple(str(u) for u in data.get("exclude_universes", [])),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SampleError(f"{path}: bad header: {_field_problem(exc)}") from exc
