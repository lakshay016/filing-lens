"""Blinding audit of a packet folder (R5 design: "Blinding audit").

Two kinds of check:

* leak check: no file name or structural line (headers, citation lines, README, sheet)
  contains a forbidden term or a term taken from the private folder;
* format check: every packet follows one fixed grammar on both sides, so the sides can only
  differ in passage content and ID prefix.

Verbatim passage text and the author's question text are exempt from the *generic* term list:
real filings say "supply chain" and "methods" and the question text is the author's own, so a
hit there says nothing about the experiment. Such hits are reported as notes, never findings.
The exemption is earned, not assumed: every passage must be byte-identical to the snapshot row
its citation names, and every question line identical to the questions file, both located
through the run's private ``manifest.json``. A truncated passage, an appended label or an
edited question therefore fails the audit instead of hiding in exempt text.
Method names and file names from the private folder are checked on every structural line.
The seed value is checked as a standalone number in file names, the README and the sheet only,
since a bare number is a legitimate paragraph or year number on a citation line.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from filinglens.r5 import packets as pk
from filinglens.r5.corpus import CorpusError, Passage, Snapshot, load_snapshot
from filinglens.r5.questions import Question, QuestionError, parse_questions

FORBIDDEN_TERMS = (
    "baseline",
    "history",
    "lexical",
    "bm25",
    "chain",
    "seed",
    "score",
    "trace",
    "method",
)
_PACKET_FILE = re.compile(r"^q\d{2,}\.md$")
_CITATION_LIKE = re.compile(r"^\[[AB]\d+\]")


@dataclass(slots=True)
class AuditReport:
    findings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings


def private_terms(private_dir: Path) -> tuple[list[str], list[str]]:
    """(words to look for case-insensitively, standalone numbers) from the private folder."""
    words: list[str] = []
    numbers: list[str] = []
    if not private_dir.is_dir():
        return words, numbers
    words += [entry.name for entry in private_dir.iterdir()]
    key_path = private_dir / "key.json"
    if key_path.is_file():
        key = json.loads(key_path.read_text(encoding="utf-8"))
        for sides in key.values():
            words += [str(v) for v in sides.values()]
    manifest = private_dir / "manifest.json"
    if manifest.is_file():
        seed = json.loads(manifest.read_text(encoding="utf-8")).get("seed")
        if isinstance(seed, int):
            numbers.append(str(seed))
    return sorted(set(words)), numbers


class _Scanner:
    def __init__(self, report: AuditReport, words: list[str], numbers: list[str]) -> None:
        self.report = report
        self.words = [w.lower() for w in (*FORBIDDEN_TERMS, *words)]
        self.numbers = [re.compile(rf"(?<!\w){re.escape(n)}(?!\w)") for n in numbers]

    def structure(self, where: str, line: str, *, numbers: bool = False) -> None:
        low = line.lower()
        for term in self.words:
            if term in low:
                self.report.findings.append(f"{where}: contains {term!r}")
        if numbers:  # only where a bare number cannot be a paragraph or year number
            for pattern in self.numbers:
                if pattern.search(line):
                    self.report.findings.append(f"{where}: contains the run seed")

    def verbatim(self, where: str, text: str, tally: dict[str, int]) -> None:
        low = text.lower()
        for term in FORBIDDEN_TERMS:
            if term in low:
                tally[term] = tally.get(term, 0) + low.count(term)
        # Only the generic terms are tallied here (as notes). The text itself has been
        # verified against the snapshot or questions file, so a hit is genuine source text.


@dataclass
class _Truth:
    """What the exempt text must match: the snapshot, the questions file and the budget."""

    snapshot: Snapshot
    questions: dict[str, Question]
    budget: int

    def __post_init__(self) -> None:
        self._index = {
            (p.company, p.fiscal_year, p.accession, p.n): p for p in self.snapshot.passages
        }

    def passage(self, company: str, year: int, accession: str, n: int) -> Passage | None:
        return self._index.get((company, year, accession, n))


def _load_truth(private_dir: Path, report: AuditReport) -> _Truth | None:
    """Read the run's manifest and the files it points at; any gap is a finding."""
    manifest_path = private_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        snapshot_path = Path(manifest["snapshot"]["path"])
        questions_path = Path(manifest["questions"]["path"])
        budget = int(manifest["parameters"]["budget_words"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report.findings.append(f"private manifest {manifest_path} unusable: {exc!r}")
        return None
    try:
        snapshot = load_snapshot(snapshot_path)
        raw = questions_path.read_bytes()
        questions = {q.id: q for q in parse_questions(raw.decode("utf-8"))}
    except (CorpusError, QuestionError, OSError, UnicodeDecodeError) as exc:
        report.findings.append(f"cannot load the files named in the manifest: {exc}")
        return None
    if snapshot.sha256 != manifest["snapshot"].get("sha256"):
        report.findings.append("snapshot file does not match the SHA-256 in the manifest")
    if hashlib.sha256(raw).hexdigest() != manifest["questions"].get("sha256"):
        report.findings.append("questions file does not match the SHA-256 in the manifest")
    return _Truth(snapshot, questions, budget)


def _audit_packet(
    name: str, text: str, scanner: _Scanner, truth: _Truth, report: AuditReport
) -> list[str]:
    """Check one packet; returns the question ID it claims to be for."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    tally: dict[str, int] = {}

    def bad(msg: str) -> None:
        report.findings.append(f"{name}: {msg}")

    i = 0
    m = pk.HEADER_RE.match(lines[0]) if lines else None
    if not m:
        bad("first line is not '# qNN'")
        return []
    qid = m.group(1)
    if f"{qid}.md" != name:
        bad(f"file name does not match its question ID {qid}")
    scanner.structure(f"{name}:1", lines[0])
    question = truth.questions.get(qid)
    if question is None:
        bad(f"question {qid} is not in the questions file")
    i = 1
    expected = [(pk.COMPANY_PREFIX, False), (pk.YEARS_PREFIX, False), (pk.QUESTION_PREFIX, True)]
    if i >= len(lines) or lines[i] != "":
        bad("line 2 must be blank")
        scanner.structure(f"{name}:2", lines[i] if i < len(lines) else "")
    i += 1
    for prefix, verbatim in expected:
        if i >= len(lines) or not lines[i].startswith(prefix):
            bad(f"expected line starting {prefix!r}")
            scanner.structure(f"{name}:{i + 1}", lines[i] if i < len(lines) else "")
            return [qid]
        scanner.structure(f"{name}:{i + 1}", prefix if verbatim else lines[i])
        value = lines[i][len(prefix) :]
        if verbatim:
            scanner.verbatim(f"{name}:{i + 1}", value, tally)
        if question is not None and prefix == pk.QUESTION_PREFIX and value != question.text:
            bad("question line differs from the questions file")
        if (
            question is not None
            and prefix == pk.YEARS_PREFIX
            and value != ", ".join(str(y) for y in question.years)
        ):
            bad("fiscal years line differs from the questions file")
        i += 1
    if i >= len(lines) or lines[i] != "":
        bad("a blank line must precede the evidence sections")
        scanner.structure(f"{name}:{i + 1}", lines[i] if i < len(lines) else "")
    i += 1

    for side in pk.SIDES:
        if i >= len(lines) or lines[i] != f"## Evidence {side}":
            bad(f"expected '## Evidence {side}'")
            scanner.structure(f"{name}:{i + 1}", lines[i] if i < len(lines) else "")
            return [qid]
        scanner.structure(f"{name}:{i + 1}", lines[i])
        i += 1
        if i >= len(lines) or lines[i] != "":
            bad(f"a blank line must follow '## Evidence {side}'")
            scanner.structure(f"{name}:{i + 1}", lines[i] if i < len(lines) else "")
        i += 1
        # body of the side: up to the next section heading or the end
        j = i
        while j < len(lines) and not pk.SECTION_RE.match(lines[j]):
            j += 1
        body = lines[i:j]
        if j < len(lines) and body and body[-1] == "":
            body.pop()  # the blank line separating the sections
        _check_side(name, side, body, i, scanner, tally, truth, question, report)
        i = j
    if i < len(lines):
        bad(f"unexpected content after Evidence B at line {i + 1}")
        for extra, line in enumerate(lines[i:], start=i + 1):
            scanner.structure(f"{name}:{extra}", line)
    for term, count in sorted(tally.items()):
        report.notes.append(f"{name}: {count} occurrence(s) of {term!r} inside verbatim text")
    return [qid]


def _check_side(
    name: str,
    side: str,
    body: list[str],
    first_line: int,
    scanner: _Scanner,
    tally: dict[str, int],
    truth: _Truth,
    question: Question | None,
    report: AuditReport,
) -> None:
    def bad(msg: str) -> None:
        report.findings.append(f"{name}: Evidence {side}: {msg}")

    if body == [pk.EMPTY_SIDE]:
        return
    if not body:
        bad("empty section without the '(no passages)' marker")
        return
    passages: list[tuple[int, Passage | None, list[str]]] = []  # (id, snapshot row, text lines)
    current: list[str] | None = None
    last_key: tuple[int, int] | None = None
    for offset, line in enumerate(body):
        where = f"{name}:{first_line + offset + 1}"
        cm = pk.CITATION_RE.match(line)
        if cm:
            if cm.group(1) != side:
                bad(f"citation {line[:6]!r} has the wrong side letter")
            scanner.structure(where, line)
            number, fy, para = int(cm.group(2)), int(cm.group(4)), int(cm.group(6))
            if number != len(passages) + 1:
                bad(f"passage IDs must run 1..n in order (saw {side}{number})")
            if last_key is not None and (fy, para) <= last_key:
                bad(f"{side}{number} is out of (fiscal year, position) order")
            last_key = (fy, para)
            current = []
            row = truth.passage(cm.group(3), fy, cm.group(5), para)
            if row is None:
                bad(f"{side}{number}: citation names no paragraph of the snapshot")
            elif question is not None and (
                row.ticker != question.ticker or fy not in question.years
            ):
                bad(f"{side}{number}: passage is outside the question's company or years")
            passages.append((number, row, current))
        elif current is None:
            bad(f"text before the first citation line at line {first_line + offset + 1}")
            scanner.structure(where, line)
        elif _CITATION_LIKE.match(line):
            bad(f"malformed citation line at line {first_line + offset + 1}")
            scanner.structure(where, line)
        else:
            current.append(line)
            scanner.verbatim(where, line, tally)
    words = 0
    for position, (number, row, text_lines) in enumerate(passages):
        # layout: citation, blank, text lines, blank (absent after the last passage of a side)
        if not text_lines or text_lines[0] != "":
            bad(f"{side}{number}: a blank line must follow the citation")
            body_lines = text_lines
        else:
            body_lines = text_lines[1:]
        if position < len(passages) - 1:
            if not body_lines or body_lines[-1] != "":
                bad(f"{side}{number}: a blank line must follow the passage")
            else:
                body_lines = body_lines[:-1]
        text = "\n".join(body_lines)
        if not text.strip():
            bad(f"{side}{number} has no text")
        if row is not None and text != row.text.strip("\n"):
            bad(f"{side}{number}: text differs from the snapshot paragraph it cites")
        words += len(text.split())
    if words > truth.budget:
        bad(f"{words} words of passage text exceeds the {truth.budget}-word budget")


def _audit_sheet(
    text: str, question_ids: list[str], scanner: _Scanner, report: AuditReport
) -> None:
    rows = list(csv.reader(io.StringIO(text)))
    for n, line in enumerate(text.splitlines(), start=1):
        scanner.structure(f"{pk.SHEET_NAME}:{n}", line, numbers=True)
    if not rows or tuple(rows[0]) != pk.SHEET_COLUMNS:
        report.findings.append(f"{pk.SHEET_NAME}: header is not the fixed column list")
        return
    expected = [[qid, side] for qid in sorted(question_ids) for side in pk.SIDES]
    got = [r[:2] for r in rows[1:]]
    if got != expected:
        report.findings.append(f"{pk.SHEET_NAME}: rows do not match one A and one B per packet")
    if any(len(r) != len(pk.SHEET_COLUMNS) for r in rows[1:]):
        report.findings.append(f"{pk.SHEET_NAME}: a row has the wrong number of columns")


def audit_packets(packet_dir: Path, private_dir: Path) -> AuditReport:
    """Audit ``packet_dir``; fails if the private folder, manifest or named files are missing."""
    report = AuditReport()
    if not packet_dir.is_dir():
        report.findings.append(f"{packet_dir}: not a directory")
        return report
    if not private_dir.is_dir():
        report.findings.append(f"{private_dir}: private folder missing")
        return report
    truth = _load_truth(private_dir, report)
    if truth is None:
        return report
    words, numbers = private_terms(private_dir)
    scanner = _Scanner(report, words, numbers)

    entries = sorted(packet_dir.iterdir(), key=lambda p: p.name)
    packet_files = []
    for entry in entries:
        scanner.structure(f"file name {entry.name}", entry.name, numbers=True)
        if entry.is_dir():
            report.findings.append(f"{entry.name}: unexpected folder")
        elif _PACKET_FILE.match(entry.name):
            packet_files.append(entry)
        elif entry.name not in (pk.SHEET_NAME, pk.README_NAME):
            report.findings.append(f"{entry.name}: unexpected file")

    question_ids: list[str] = []
    for entry in packet_files:
        question_ids += _audit_packet(
            entry.name, entry.read_text(encoding="utf-8"), scanner, truth, report
        )

    sheet = packet_dir / pk.SHEET_NAME
    if sheet.is_file():
        _audit_sheet(sheet.read_text(encoding="utf-8"), question_ids, scanner, report)
    else:
        report.findings.append(f"{pk.SHEET_NAME}: missing")
    readme = packet_dir / pk.README_NAME
    if readme.is_file():
        for n, line in enumerate(readme.read_text(encoding="utf-8").splitlines(), start=1):
            scanner.structure(f"{pk.README_NAME}:{n}", line, numbers=True)
    else:
        report.findings.append(f"{pk.README_NAME}: missing")
    if not packet_files:
        report.findings.append("no packet files found")
    return report
