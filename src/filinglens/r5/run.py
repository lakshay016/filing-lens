"""Orchestration: questions + snapshot -> blinded packets, blank sheet, private key and traces."""

from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filinglens.r5 import lexical, packets
from filinglens.r5.assign import assign_sides
from filinglens.r5.corpus import Passage, Snapshot, load_snapshot
from filinglens.r5.methods import (
    BASELINE,
    BUDGET_WORDS,
    HISTORY,
    SEED_COUNT,
    LinkIndex,
    MethodResult,
    run_baseline,
    run_history,
)
from filinglens.r5.questions import Question, parse_questions

_REPO_ROOT = Path(__file__).resolve().parents[3]


class RunError(RuntimeError):
    """The run cannot proceed (nothing is written)."""


@dataclass(slots=True)
class Prepared:
    questions_path: Path
    questions_sha256: str
    snapshot: Snapshot
    ready: list[Question]
    held: list[tuple[str, str]]  # (question id, reason)


@dataclass(slots=True)
class RunSummary:
    run_id: str
    packet_dir: Path
    private_dir: Path
    n_packets: int
    held: list[tuple[str, str]]
    identical: list[str]  # questions whose two sides hold the same passages
    empty_sides: list[tuple[str, str]]  # (question id, side letter)
    files: dict[str, str] = field(default_factory=dict)  # packet file -> sha256


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def prepare(questions_path: Path, snapshot_path: Path) -> Prepared:
    """Parse and validate the inputs; questions the snapshot cannot answer are held."""
    try:
        raw = questions_path.read_bytes()
    except OSError as exc:
        raise RunError(f"cannot read questions {questions_path}: {exc}") from exc
    questions = parse_questions(raw.decode("utf-8"))
    snapshot = load_snapshot(snapshot_path)
    ready: list[Question] = []
    held: list[tuple[str, str]] = []
    for q in questions:
        years = snapshot.years_for(q.cik)
        if not years:
            held.append((q.id, f"company {q.ticker} is not in the snapshot"))
            continue
        absent = [y for y in q.years if y not in years]
        if absent:
            held.append(
                (
                    q.id,
                    f"fiscal year(s) {', '.join(map(str, absent))} not in snapshot for {q.ticker}",
                )
            )
            continue
        ready.append(q)
    return Prepared(questions_path, _sha256(raw), snapshot, ready, held)


def _git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(_REPO_ROOT), *args], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return out.stdout.strip()


def code_revision() -> dict[str, Any]:
    status = _git("status", "--porcelain")
    return {"commit": _git("rev-parse", "HEAD"), "dirty": status not in ("", "unknown")}


def _dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write(path: Path, text: str) -> bytes:
    data = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def _keys(passages: Sequence[Passage]) -> set[tuple[int, int, int]]:
    return {p.key for p in passages}


def execute(
    prep: Prepared,
    out_root: Path,
    seed: int | None = None,
    now: datetime | None = None,
    budget: int = BUDGET_WORDS,
) -> RunSummary:
    """Run both methods on every ready question and write packets and private files."""
    if not prep.ready:
        raise RunError("no question can be answered from the snapshot; nothing to run")
    if seed is None:
        seed = secrets.randbits(63)
    stamp = (now or datetime.now(UTC)).astimezone(UTC)
    run_id = f"r5-{stamp:%Y%m%dT%H%M%S}"
    packet_dir = out_root / "packets" / run_id
    private_dir = out_root / "private" / run_id
    staging = packet_dir.with_name(f".{run_id}.tmp")
    if packet_dir.exists() or private_dir.exists() or staging.exists():
        raise RunError(f"run {run_id} already exists; refusing to overwrite")

    passages = prep.snapshot.passages
    index = lexical.Bm25Index(passages)
    links = LinkIndex(passages)
    companies = {p.cik: f"{p.company} ({p.ticker})" for p in passages}
    key = assign_sides([q.id for q in prep.ready], seed)

    texts: dict[str, str] = {}  # packet file name -> text, written only after the private files
    traces: dict[str, str] = {}
    identical: list[str] = []
    empty_sides: list[tuple[str, str]] = []
    empty_by_method: list[dict[str, str]] = []
    for q in sorted(prep.ready, key=lambda x: x.id):
        pool = lexical.candidates(passages, q.cik, q.years)
        ranking = lexical.rank(index, q.text, pool)
        results: dict[str, MethodResult] = {
            BASELINE: run_baseline(ranking, budget),
            HISTORY: run_history(ranking, links, q.cik, q.years, budget),
        }
        sides = key[q.id]
        side_passages = {side: results[method].passages for side, method in sides.items()}
        text = packets.render_packet(q, companies[q.cik], side_passages["A"], side_passages["B"])
        texts[f"{q.id}.md"] = text
        same = _keys(side_passages["A"]) == _keys(side_passages["B"])
        if same:
            identical.append(q.id)
        for side, method in sides.items():
            if not side_passages[side]:
                empty_sides.append((q.id, side))
                empty_by_method.append({"question": q.id, "side": side, "method": method})
        trace = {
            "question": {
                "id": q.id,
                "ticker": q.ticker,
                "years": list(q.years),
                "text": q.text,
            },
            "sides": sides,
            "candidates": len(pool),
            "ranked": len(ranking),
            "identical_passages": same,
            "ranking": [
                {
                    "rank": r.rank,
                    "score": r.score,
                    "fiscal_year": r.passage.fiscal_year,
                    "seq": r.passage.seq,
                    "n": r.passage.n,
                }
                for r in ranking
            ],
            BASELINE: results[BASELINE].to_trace(),
            HISTORY: results[HISTORY].to_trace(),
        }
        traces[q.id] = _dumps(trace)

    texts[packets.SHEET_NAME] = packets.render_sheet([q.id for q in prep.ready])
    texts[packets.README_NAME] = packets.render_readme()
    files = {name: _sha256(text.encode("utf-8")) for name, text in texts.items()}

    manifest = {
        "run_id": run_id,
        "created_utc": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seed": seed,
        "code_revision": code_revision(),
        "questions": {
            "path": str(prep.questions_path.resolve()),
            "sha256": prep.questions_sha256,
            "ran": sorted(q.id for q in prep.ready),
            "held": [{"id": qid, "reason": reason} for qid, reason in prep.held],
        },
        "snapshot": {
            "path": str(prep.snapshot.path.resolve()) if prep.snapshot.path else None,
            "id": prep.snapshot.snapshot_id,
            "sha256": prep.snapshot.sha256,
            "paragraphs": len(passages),
        },
        "parameters": {
            "item": "1A",
            "budget_words": budget,
            "seed_count": SEED_COUNT,
            "bm25_k1": lexical.K1,
            "bm25_b": lexical.B,
            "stopwords_sha256": _sha256("\n".join(sorted(lexical.STOPWORDS)).encode()),
        },
        "identical_passages": identical,
        "empty_evidence": empty_by_method,
        "packet_files_sha256": files,
    }
    # Private files first, packets last: a crash can never leave packets without their key.
    _write(private_dir / "key.json", _dumps(key))
    for qid, trace_text in traces.items():
        _write(private_dir / "traces" / f"{qid}.json", trace_text)
    _write(private_dir / "manifest.json", _dumps(manifest))
    for name, text in texts.items():
        _write(staging / name, text)
    staging.rename(packet_dir)
    return RunSummary(
        run_id, packet_dir, private_dir, len(prep.ready), prep.held, identical, empty_sides, files
    )
