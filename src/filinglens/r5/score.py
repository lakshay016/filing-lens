"""R5 freeze-and-score step.

The author judges each evidence side (A or B) in a CSV scoring sheet. The sheet is
frozen first (its SHA-256 is recorded); only then is the private A/B key joined to the
judgments to produce descriptive paired counts. No significance tests.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from filinglens.r5.packets import SHEET_COLUMNS, SIDES

FROZEN_NAME = "sheet.frozen"
KEY_NAME = "key.json"
# Ordinal: higher is better.
RANK = {"insufficient": 0, "partial": 1, "sufficient": 2}
LEVELS = ("sufficient", "partial", "insufficient")


class ScoreError(Exception):
    """The sheet, freeze file or key is missing, inconsistent or malformed."""


@dataclass(frozen=True)
class QuestionRow:
    """One scored question: judgments and outcome per method (private record)."""

    question_id: str
    judgments: dict[str, str]
    wrong_year: dict[str, bool]
    outcomes: dict[str, str]  # method -> "win" | "tie" | "loss"


@dataclass(frozen=True)
class ScoreSummary:
    methods: list[str]
    sufficiency: dict[str, dict[str, int]]  # method -> level -> count
    paired: dict[str, dict[str, int]]  # method -> wins/ties/losses
    wrong_year: dict[str, int]  # method -> count of 'y'
    wrong_year_blank: dict[str, int]  # method -> scored sides whose wrong_year cell is blank
    scored: list[str]
    unscored: list[tuple[str, str]]  # (question_id, reason)
    rows: list[QuestionRow]


def _digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise ScoreError(f"cannot read sheet {path}: {exc}") from exc


@dataclass(frozen=True)
class SheetCheck:
    """Cells of a scoring sheet that are wrong (``invalid``) or not yet filled (``blank``)."""

    invalid: list[str] = field(default_factory=list)
    blank: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.invalid and not self.blank

    def lines(self) -> list[str]:
        return [f"invalid: {m}" for m in self.invalid] + [f"blank: {m}" for m in self.blank]


def check_sheet(sheet_path: Path) -> SheetCheck:
    """Validate the sheet's own cells without reading the key.

    Header, side values, and the allowed values of ``sufficiency`` and ``wrong_year``.
    Blank ``sufficiency`` or ``wrong_year`` cells are reported as blank (incomplete).
    Values are normalised the way ``score_run`` reads them (strip, case-insensitive).
    """
    try:
        text = sheet_path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ScoreError(f"cannot read sheet {sheet_path}: {exc}") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    check = SheetCheck()
    if tuple(reader.fieldnames or ()) != SHEET_COLUMNS:
        check.invalid.append(f"header must be exactly: {','.join(SHEET_COLUMNS)}")
        return check
    seen: set[tuple[str, str]] = set()
    for lineno, row in enumerate(reader, start=2):
        if None in row:
            check.invalid.append(f"line {lineno}: more fields than the header")
            continue
        qid = (row["question_id"] or "").strip()
        side = (row["side"] or "").strip().upper()
        where = f"line {lineno} ({qid or '?'} {side or '?'})"
        if not qid:
            check.invalid.append(f"{where}: question_id is empty")
        if side not in SIDES:
            check.invalid.append(f"{where}: side must be A or B, got {row['side']!r}")
        elif qid:
            if (qid, side) in seen:
                check.invalid.append(f"{where}: duplicate row")
            seen.add((qid, side))
        suff = (row["sufficiency"] or "").strip().lower()
        if not suff:
            check.blank.append(f"{where}: sufficiency")
        elif suff not in RANK:
            check.invalid.append(
                f"{where}: sufficiency {row['sufficiency']!r} is not one of {', '.join(LEVELS)}"
            )
        wy = (row["wrong_year"] or "").strip().lower()
        if not wy:
            check.blank.append(f"{where}: wrong_year")
        elif wy not in ("y", "n"):
            check.invalid.append(f"{where}: wrong_year {row['wrong_year']!r} is not y or n")
    return check


def freeze_sheet(sheet_path: Path, private_dir: Path, *, allow_incomplete: bool = False) -> str:
    """Record the sheet's SHA-256 in ``private_dir/sheet.frozen``; return the digest.

    Refuses a sheet with invalid cells (typos are never frozen) and, unless
    ``allow_incomplete``, one with blank ``sufficiency`` or ``wrong_year`` cells. The key is
    not read. Once frozen, a changed sheet cannot be frozen again.
    """
    digest = _digest(sheet_path)
    frozen = private_dir / FROZEN_NAME
    if frozen.exists():
        existing = frozen.read_text(encoding="utf-8").strip()
        if existing != digest:
            raise ScoreError("sheet already frozen with a different digest; refusing to re-freeze")
        return digest
    check = check_sheet(sheet_path)
    if check.invalid or (check.blank and not allow_incomplete):
        problems = check.invalid + ([] if allow_incomplete else check.blank)
        shown = [f"invalid: {m}" for m in check.invalid]
        if not allow_incomplete:
            shown += [f"blank: {m}" for m in check.blank]
        hint = "" if check.invalid else "; fix them or freeze with --allow-incomplete"
        raise ScoreError(
            f"sheet not frozen: {len(problems)} problem cell(s){hint}\n" + "\n".join(shown)
        )
    frozen.write_text(digest + "\n", encoding="utf-8")
    return digest


def _load_key(private_dir: Path) -> dict[str, dict[str, str]]:
    path = private_dir / KEY_NAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScoreError(f"cannot read key {path}: {exc}") from exc
    if not isinstance(raw, dict) or not raw:
        raise ScoreError("key must be a non-empty JSON object")
    key: dict[str, dict[str, str]] = {}
    for qid, sides in raw.items():
        if (
            not isinstance(sides, dict)
            or set(sides) != set(SIDES)
            or not all(isinstance(v, str) and v for v in sides.values())
            or sides["A"] == sides["B"]
        ):
            raise ScoreError(f"key entry for {qid!r} must map A and B to two distinct methods")
        key[str(qid)] = {"A": sides["A"], "B": sides["B"]}
    if len({frozenset(v.values()) for v in key.values()}) != 1:
        raise ScoreError("key uses different method pairs across questions")
    return key


def _read_rows(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if tuple(reader.fieldnames or ()) != SHEET_COLUMNS:
        raise ScoreError(f"sheet header must be exactly: {','.join(SHEET_COLUMNS)}")
    rows: list[dict[str, str]] = []
    for row in reader:
        if None in row:
            raise ScoreError("sheet row has more fields than the header")
        rows.append({k: (v or "") for k, v in row.items()})
    return rows


def score_run(sheet_path: Path, private_dir: Path) -> ScoreSummary:
    """Join the frozen sheet with the key. Raises ScoreError unless the freeze matches."""
    frozen = private_dir / FROZEN_NAME
    if not frozen.exists():
        raise ScoreError("sheet is not frozen; run freeze first")
    sheet_bytes = sheet_path.read_bytes() if sheet_path.exists() else None
    if sheet_bytes is None:
        raise ScoreError(f"cannot read sheet {sheet_path}")
    if hashlib.sha256(sheet_bytes).hexdigest() != frozen.read_text(encoding="utf-8").strip():
        raise ScoreError("sheet changed since it was frozen")

    key = _load_key(private_dir)
    rows = _read_rows(sheet_bytes.decode("utf-8-sig"))

    # (question, side) -> (sufficiency or None-with-reason, wrong_year)
    seen: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        qid = row["question_id"].strip()
        side = row["side"].strip().upper()
        if qid not in key:
            raise ScoreError(f"sheet row for question {qid!r} which is not in the key")
        if side not in SIDES:
            raise ScoreError(f"question {qid}: side must be A or B, got {row['side']!r}")
        if (qid, side) in seen:
            raise ScoreError(f"duplicate row for question {qid} side {side}")
        wy = row["wrong_year"].strip().lower()
        if wy not in ("", "y", "n"):
            raise ScoreError(f"question {qid} side {side}: wrong_year must be y, n or blank")
        seen[(qid, side)] = {"suff": row["sufficiency"].strip().lower(), "wy": wy}

    methods = sorted(set(next(iter(key.values())).values()))
    sufficiency = {m: dict.fromkeys(LEVELS, 0) for m in methods}
    paired = {m: {"wins": 0, "ties": 0, "losses": 0} for m in methods}
    wrong_year = dict.fromkeys(methods, 0)
    wrong_year_blank = dict.fromkeys(methods, 0)
    scored: list[str] = []
    unscored: list[tuple[str, str]] = []
    out_rows: list[QuestionRow] = []

    for qid in sorted(key):
        problems: list[str] = []
        for side in SIDES:
            entry = seen.get((qid, side))
            if entry is None:
                problems.append(f"side {side}: no row")
            elif entry["suff"] == "":
                problems.append(f"side {side}: blank sufficiency")
            elif entry["suff"] not in RANK:
                problems.append(f"side {side}: invalid sufficiency {entry['suff']!r}")
        if problems:
            unscored.append((qid, "; ".join(problems)))
            continue
        judg = {key[qid][s]: seen[(qid, s)]["suff"] for s in SIDES}
        flags = {key[qid][s]: seen[(qid, s)]["wy"] == "y" for s in SIDES}
        blanks = {key[qid][s]: seen[(qid, s)]["wy"] == "" for s in SIDES}
        outcomes: dict[str, str] = {}
        for m in methods:
            other = next(o for o in methods if o != m)
            diff = RANK[judg[m]] - RANK[judg[other]]
            outcome = "win" if diff > 0 else "loss" if diff < 0 else "tie"
            outcomes[m] = outcome
            paired[m][{"win": "wins", "tie": "ties", "loss": "losses"}[outcome]] += 1
            sufficiency[m][judg[m]] += 1
            wrong_year[m] += flags[m]
            wrong_year_blank[m] += blanks[m]
        scored.append(qid)
        out_rows.append(QuestionRow(qid, judg, flags, outcomes))

    return ScoreSummary(
        methods, sufficiency, paired, wrong_year, wrong_year_blank, scored, unscored, out_rows
    )


def format_summary(summary: ScoreSummary) -> str:
    """Plain-text, descriptive report. No significance tests."""
    n_scored = len(summary.scored)
    total = n_scored + len(summary.unscored)
    lines = [
        "R5 scoring summary (descriptive only; no significance tests)",
        f"Questions scored: {n_scored} of {total}",
        f"Unscored questions: {len(summary.unscored)}",
    ]
    for qid, reason in summary.unscored:
        lines.append(f"  {qid}: {reason}")
    lines.append("")
    lines.append("Paired outcomes per method (scored questions):")
    for m in summary.methods:
        p = summary.paired[m]
        lines.append(f"  {m}: wins {p['wins']}, ties {p['ties']}, losses {p['losses']}")
    lines.append("")
    lines.append("Sufficiency counts per method (scored questions):")
    for m in summary.methods:
        s = summary.sufficiency[m]
        parts = ", ".join(f"{lvl} {s[lvl]}" for lvl in LEVELS)
        lines.append(f"  {m}: {parts}")
    lines.append("")
    lines.append("Wrong-year evidence (y) per method (scored questions):")
    for m in summary.methods:
        lines.append(
            f"  {m}: {summary.wrong_year[m]} (blank wrong_year: {summary.wrong_year_blank[m]})"
        )
    return "\n".join(lines) + "\n"
