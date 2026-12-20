"""Gold alignment files (SPEC §6.5, task 1.9).

One JSONL file per (pair, Item). Paragraphs are identified by ``seq`` plus ``exact_hash``,
never by database id, so a gold file survives a re-parse that does not change the text
and is rejected when it does.

This module must never import the aligner package or anything that scores similarity:
the labelling tool may pre-fill exact-hash matches only (see ``prefill``). A test reads
the source of every module of the tool and fails on such an import.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.db.models import Filing, Paragraph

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
LABELS: tuple[str, ...] = get_args(Label)

# (number of old paragraphs, number of new paragraphs) allowed for each label (SPEC §6.1)
SHAPES: dict[str, tuple[int, int]] = {
    "unchanged": (1, 1),
    "rollforward": (1, 1),
    "modified": (1, 1),
    "moved": (1, 1),
    "split": (1, 2),
    "merged": (2, 1),
    "added": (0, 1),
    "deleted": (1, 0),
}

ITEMS: tuple[str, ...] = ("1A", "7")  # SPEC §6.5: the gold data covers these Items only


class GoldError(ValueError):
    """A gold file is malformed, or links that the labelling rules do not allow.

    ``problems`` holds the message(s) as plain strings built from data (paths, line
    numbers, counts), never from another exception's text, so callers such as the
    labelling server can return them without exposing exception internals.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.problems: list[str] = [message]


@dataclass(frozen=True, slots=True)
class ParaView:
    """One paragraph as the labelling tool and the evaluator see it."""

    seq: int
    text: str
    heading_path: tuple[str, ...]
    is_table: bool
    exact_hash: str
    masked_hash: str


@dataclass(frozen=True, slots=True)
class GoldRef:
    seq: int
    hash: str


@dataclass(frozen=True, slots=True)
class GoldEdge:
    label: Label
    old: tuple[GoldRef, ...]
    new: tuple[GoldRef, ...]
    prefilled: bool = False


@dataclass(frozen=True, slots=True)
class GoldHeader:
    old_accession: str
    new_accession: str
    item: str
    parser_version: str
    n_old: int
    n_new: int
    complete: bool
    labelled_at: str  # ISO 8601, UTC, "Z" suffix
    seconds_spent: int


@dataclass(frozen=True, slots=True)
class GoldFile:
    header: GoldHeader
    edges: tuple[GoldEdge, ...]


def gold_path(root: Path, old_accession: str, new_accession: str, item: str) -> Path:
    return root / f"{old_accession}__{new_accession}__{item}.jsonl"


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- file I/O


def _ref_json(ref: GoldRef) -> dict[str, Any]:
    return {"seq": ref.seq, "hash": ref.hash}


def dumps_gold(gold: GoldFile) -> str:
    h = gold.header
    header: dict[str, Any] = {
        "type": "header",
        "old_accession": h.old_accession,
        "new_accession": h.new_accession,
        "item": h.item,
        "parser_version": h.parser_version,
        "n_old": h.n_old,
        "n_new": h.n_new,
        "complete": h.complete,
        "labelled_at": h.labelled_at,
        "seconds_spent": h.seconds_spent,
    }
    lines = [json.dumps(header)]
    for e in gold.edges:
        lines.append(
            json.dumps(
                {
                    "type": "edge",
                    "label": e.label,
                    "old": [_ref_json(r) for r in e.old],
                    "new": [_ref_json(r) for r in e.new],
                    "prefilled": e.prefilled,
                }
            )
        )
    return "\n".join(lines) + "\n"


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def save_gold(path: Path, gold: GoldFile) -> None:
    """Write atomically: a temporary file in the same directory, fsync, then ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(dumps_gold(gold))
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o666 & ~_umask())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _refs(raw: Any, where: str) -> tuple[GoldRef, ...]:
    try:
        return tuple(GoldRef(seq=int(r["seq"]), hash=str(r["hash"])) for r in raw)
    except (KeyError, TypeError, ValueError) as exc:
        raise GoldError(f"{where}: bad paragraph reference") from exc


def load_gold(path: Path) -> GoldFile:
    try:
        raw_lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError as exc:
        raise GoldError(f"{path}: cannot be read") from exc
    if not raw_lines:
        raise GoldError(f"{path}: empty file")
    try:
        records = [json.loads(ln) for ln in raw_lines]
    except json.JSONDecodeError as exc:
        raise GoldError(f"{path}: invalid JSON at line {exc.lineno}, column {exc.colno}") from exc
    head = records[0]
    if not isinstance(head, dict) or head.get("type") != "header":
        raise GoldError(f"{path}: first line is not a header")
    try:
        header = GoldHeader(
            old_accession=str(head["old_accession"]),
            new_accession=str(head["new_accession"]),
            item=str(head["item"]),
            parser_version=str(head["parser_version"]),
            n_old=int(head["n_old"]),
            n_new=int(head["n_new"]),
            complete=bool(head["complete"]),
            labelled_at=str(head["labelled_at"]),
            seconds_spent=int(head["seconds_spent"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise GoldError(f"{path}: bad header") from exc
    edges: list[GoldEdge] = []
    for number, rec in enumerate(records[1:], start=2):
        if not isinstance(rec, dict) or rec.get("type") != "edge":
            raise GoldError(f"{path}:{number}: not an edge record")
        label = rec.get("label")
        if label not in LABELS:
            raise GoldError(f"{path}:{number}: unknown label {label!r}")
        edges.append(
            GoldEdge(
                label=label,
                old=_refs(rec.get("old", []), f"{path}:{number}"),
                new=_refs(rec.get("new", []), f"{path}:{number}"),
                prefilled=bool(rec.get("prefilled", False)),
            )
        )
    return GoldFile(header=header, edges=tuple(edges))


# ------------------------------------------------------------------- database access


def load_paraviews(session: Session, accession: str, item: str) -> list[ParaView]:
    """Paragraphs of one Item of one filing, in order, from the ``paragraph`` table."""
    rows = session.execute(
        sa.select(
            Paragraph.seq,
            Paragraph.text,
            Paragraph.heading_path,
            Paragraph.is_table,
            Paragraph.exact_hash,
            Paragraph.masked_hash,
        )
        .join(Filing, Filing.id == Paragraph.filing_id)
        .where(Filing.accession == accession, Paragraph.item == item)
        .order_by(Paragraph.seq)
    ).all()
    return [
        ParaView(
            seq=r.seq,
            text=r.text,
            heading_path=tuple(r.heading_path),
            is_table=r.is_table,
            exact_hash=r.exact_hash,
            masked_hash=r.masked_hash,
        )
        for r in rows
    ]


def parser_version_of(session: Session, accession: str) -> str:
    return (
        session.scalar(sa.select(Filing.parser_version).where(Filing.accession == accession)) or ""
    )


# --------------------------------------------------------------------------- labelling


def _adjacent(paras: Sequence[ParaView]) -> bool:
    """Two paragraphs side by side in the Item: consecutive ``seq`` values."""
    ordered = sorted(p.seq for p in paras)
    return ordered[1] - ordered[0] == 1


def derive_label(old: Sequence[ParaView], new: Sequence[ParaView], moved: bool = False) -> Label:
    """The label that follows from the links the author drew (never typed by the author).

    1 old + 1 new: ``moved`` when the author ticked it, else ``unchanged`` / ``rollforward``
    / ``modified`` by hash. 1 + 2 is ``split`` and 2 + 1 is ``merged``, only when the two
    paragraphs are adjacent. 0 + 1 is ``added``, 1 + 0 is ``deleted``. Anything else raises
    ``GoldError``.
    """
    shape = (len(old), len(new))
    if shape == (1, 1):
        if moved:
            return "moved"
        if old[0].exact_hash == new[0].exact_hash:
            return "unchanged"
        if old[0].masked_hash == new[0].masked_hash:
            return "rollforward"
        return "modified"
    if moved:
        raise GoldError("'moved' applies to one-to-one links only")
    if shape == (1, 2):
        if not _adjacent(new):
            raise GoldError("a split must produce two adjacent paragraphs")
        return "split"
    if shape == (2, 1):
        if not _adjacent(old):
            raise GoldError("a merge must join two adjacent paragraphs")
        return "merged"
    if shape == (0, 1):
        return "added"
    if shape == (1, 0):
        return "deleted"
    raise GoldError(f"a link of {shape[0]} old and {shape[1]} new paragraphs is not allowed")


def prefill(old: Sequence[ParaView], new: Sequence[ParaView]) -> list[GoldEdge]:
    """Exact-hash matches only: ``exact_hash`` occurs exactly once on each side.

    Nothing else may guide the author (SPEC §6.5). No similarity, no aligner output.
    """
    old_counts = Counter(p.exact_hash for p in old)
    new_counts = Counter(p.exact_hash for p in new)
    new_by_hash = {p.exact_hash: p for p in new if new_counts[p.exact_hash] == 1}
    edges: list[GoldEdge] = []
    for a in old:
        if old_counts[a.exact_hash] != 1:
            continue
        b = new_by_hash.get(a.exact_hash)
        if b is None:
            continue
        edges.append(
            GoldEdge(
                label="unchanged",
                old=(GoldRef(a.seq, a.exact_hash),),
                new=(GoldRef(b.seq, b.exact_hash),),
                prefilled=True,
            )
        )
    return edges


def sort_edges(edges: Iterable[GoldEdge]) -> tuple[GoldEdge, ...]:
    """Document order: by the first old paragraph, then the first new one."""
    big = 1 << 60
    return tuple(
        sorted(
            edges,
            key=lambda e: (
                e.old[0].seq if e.old else big,
                e.new[0].seq if e.new else big,
                e.label,
            ),
        )
    )


# -------------------------------------------------------------------------- validation


def validate_gold(gold: GoldFile, old: Sequence[ParaView], new: Sequence[ParaView]) -> list[str]:
    """Problems found (an empty list means valid)."""
    problems: list[str] = []
    old_by_seq = {p.seq: p for p in old}
    new_by_seq = {p.seq: p for p in new}
    h = gold.header
    if h.n_old != len(old) or h.n_new != len(new):
        problems.append(
            f"paragraph counts changed since labelling: file has {h.n_old} old / {h.n_new} new, "
            f"database has {len(old)} / {len(new)} (the parser changed?)"
        )

    seen_old: dict[int, int] = {}
    seen_new: dict[int, int] = {}
    for number, edge in enumerate(gold.edges, start=1):
        where = f"edge {number} ({edge.label})"
        shape = SHAPES.get(edge.label)
        if shape is None:
            problems.append(f"{where}: unknown label")
            continue
        if (len(edge.old), len(edge.new)) != shape:
            problems.append(
                f"{where}: shape {len(edge.old)}+{len(edge.new)} does not fit the label "
                f"(needs {shape[0]}+{shape[1]})"
            )
        resolved_old: list[ParaView] = []
        resolved_new: list[ParaView] = []
        for side, refs, by_seq, seen, resolved in (
            ("old", edge.old, old_by_seq, seen_old, resolved_old),
            ("new", edge.new, new_by_seq, seen_new, resolved_new),
        ):
            for ref in refs:
                para = by_seq.get(ref.seq)
                if para is None:
                    problems.append(f"{where}: {side} seq {ref.seq} does not exist")
                    continue
                if para.exact_hash != ref.hash:
                    problems.append(
                        f"{where}: {side} seq {ref.seq} hash does not match the database "
                        "(the parser changed?)"
                    )
                    continue
                resolved.append(para)
                if ref.seq in seen:
                    problems.append(
                        f"{side} seq {ref.seq} is in two edges (edge {seen[ref.seq]} and {number})"
                    )
                else:
                    seen[ref.seq] = number
        if (
            (len(resolved_old), len(resolved_new)) == shape
            and len(resolved_old) == len(edge.old)
            and len(resolved_new) == len(edge.new)
        ):
            try:
                derived = derive_label(resolved_old, resolved_new, edge.label == "moved")
            except GoldError as exc:
                problems.extend(f"{where}: {m}" for m in exc.problems)
            else:
                if derived != edge.label:
                    problems.append(f"{where}: labelled {edge.label} but the links give {derived}")

    if h.complete:
        missing_old = sorted(set(old_by_seq) - set(seen_old))
        missing_new = sorted(set(new_by_seq) - set(seen_new))
        if missing_old:
            problems.append(f"complete, but {len(missing_old)} old paragraph(s) are in no edge")
        if missing_new:
            problems.append(f"complete, but {len(missing_new)} new paragraph(s) are in no edge")
    return problems
