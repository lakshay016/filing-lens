"""Blinded scoring sheets and unblinding (SPEC §9.6: blind reviewers to condition and
provider).

:func:`make_sheet` turns run records into a sheet that shows only an opaque code, the
question id, the task type, the answer text (with names that reveal provider or
condition redacted) and an empty score template. Condition, assistant, run type, dates,
model versions, tool traces, timings, tokens and costs stay out. Codes are drawn from
``random.Random(f"{blinding.seed}:{manifest_hash}")``, so a sheet is reproducible. The
code-to-run key is written to a separate file that reviewers must not see.

Scores are frozen first (:func:`freeze_scores` records the sheet's SHA-256); only then
does :func:`unblind` join the key, refusing a sheet that changed after freezing.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filinglens.bench.manifest import CONDITIONS, FULL_TOOLS, Manifest
from filinglens.bench.records import RunRecord
from filinglens.bench.score import (
    UNKNOWN,
    Metric,
    ScoreFormatError,
    empty_score,
    score_metrics,
    validate_score,
)

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
REDACTED = "[redacted]"
# Names that reveal a provider, a client or the tools of a condition. Manifest values
# (assistant ids, clients, provider labels, model versions) and
# ``blinding.extra_redact`` are added per study.
BASE_REDACT = ("MCP", "ChatGPT", "OpenAI", "GPT", "Claude", "Anthropic", *FULL_TOOLS)
FROZEN_SUFFIX = ".frozen.json"


class BlindError(Exception):
    """The sheet, key or freeze record is missing, inconsistent or changed."""


@dataclass(frozen=True, slots=True)
class UnblindedRow:
    """One scored run after unblinding: identity, validity and metrics."""

    run_id: str
    code: str
    assistant: str
    condition: str
    question_id: str
    task_type: str
    repeat: int
    run_type: str
    run_class: str
    valid: bool
    deviations: tuple[str, ...]
    status: str
    metrics: dict[str, Metric]

    def to_json(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "code": self.code,
            "assistant": self.assistant,
            "condition": self.condition,
            "question_id": self.question_id,
            "task_type": self.task_type,
            "repeat": self.repeat,
            "run_type": self.run_type,
            "run_class": self.run_class,
            "valid": self.valid,
            "deviations": list(self.deviations),
            "status": self.status,
            "metrics": self.metrics,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> UnblindedRow:
        data = dict(data)
        data["deviations"] = tuple(data["deviations"])
        return cls(**data)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def redaction_terms(manifest: Manifest, records: list[RunRecord]) -> list[str]:
    terms: set[str] = set(BASE_REDACT) | set(manifest.blinding.extra_redact)
    for aid, a in manifest.assistants.items():
        terms.update({aid, a.client, a.provider_label})
        if a.model_version:
            terms.add(a.model_version)
    for r in records:
        terms.add(r.client)
        if r.visible_model_version:
            terms.add(r.visible_model_version)
    # Longest first so "Full MCP" is redacted before "MCP".
    return sorted((t for t in terms if t.strip()), key=lambda t: (-len(t), t))


def redact(text: str, terms: list[str]) -> tuple[str, int]:
    if not terms:
        return text, 0
    pattern = re.compile(
        "|".join(rf"(?<!\w){re.escape(t)}(?!\w)" for t in terms), flags=re.IGNORECASE
    )
    return pattern.subn(REDACTED, text)


def _codes(manifest: Manifest, n: int) -> list[str]:
    rng = random.Random(f"{manifest.blinding.seed}:{manifest.manifest_hash}")
    seen: set[str] = set()
    out: list[str] = []
    while len(out) < n:
        code = "".join(rng.choice(CODE_ALPHABET) for _ in range(manifest.blinding.code_length))
        if code not in seen:
            seen.add(code)
            out.append(code)
    return out


def make_sheet(
    manifest: Manifest,
    records: list[RunRecord],
    must_see: dict[str, list[str]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return ``(sheet, key)`` for every recorded run of the manifest.

    ``must_see`` maps question id to the reference ids of its must-see changes, taken
    from the author's frozen reference set (synthetic in tests). Questions without an
    entry get an empty must-see list.
    """
    if not manifest.frozen:
        raise BlindError("the manifest must be frozen before blinding")
    if not records:
        raise BlindError("no run records to blind")
    for r in records:
        if r.manifest_hash != manifest.manifest_hash:
            raise BlindError(f"run {r.run_id} belongs to a different manifest")
    must_see = must_see or {}
    unknown_q = sorted(set(must_see) - {q.id for q in manifest.questions})
    if unknown_q:
        raise BlindError(f"must-see file names unknown questions {unknown_q}")
    terms = redaction_terms(manifest, records)
    ordered = sorted(records, key=lambda r: r.run_id)
    codes = _codes(manifest, len(ordered))
    items: list[dict[str, Any]] = []
    key_codes: dict[str, str] = {}
    redactions: dict[str, int] = {}
    for code, record in zip(codes, ordered, strict=True):
        answer, n = redact(record.output, terms)
        refs = list(must_see.get(record.question_id, []))
        items.append(
            {
                "code": code,
                "question_id": record.question_id,
                "task_type": manifest.question(record.question_id).task_type,
                "answer": answer,
                "score": empty_score(refs),
            }
        )
        key_codes[code] = record.run_id
        redactions[code] = n
    items.sort(key=lambda it: (it["question_id"], it["code"]))
    sheet = {
        "format": "fl-bench-sheet/1",
        "study_id": manifest.study_id,
        "synthetic": manifest.synthetic,
        "manifest_hash": manifest.manifest_hash,
        "must_see": {q: list(v) for q, v in sorted(must_see.items())},
        "items": items,
    }
    key = {
        "format": "fl-bench-key/1",
        "study_id": manifest.study_id,
        "manifest_hash": manifest.manifest_hash,
        "codes": key_codes,
        "redactions": redactions,
    }
    return sheet, key


def write_json(path: Path, data: dict[str, Any], *, overwrite: bool = False) -> None:
    if path.exists() and not overwrite:
        raise BlindError(f"{path} already exists; refusing to overwrite")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_sheet_and_key(
    sheet: dict[str, Any], key: dict[str, Any], sheet_path: Path, key_path: Path
) -> None:
    """Write the sheet and key; the key may not sit in the sheet's folder."""
    if key_path.resolve().parent == sheet_path.resolve().parent:
        raise BlindError("store the key outside the sheet's folder so reviewers never see it")
    write_json(sheet_path, sheet)
    write_json(key_path, key)


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BlindError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BlindError(f"{path} must hold a JSON object")
    return data


def validate_sheet(sheet: dict[str, Any]) -> list[str]:
    """Every problem that blocks freezing (empty list = complete)."""
    problems: list[str] = []
    must_see = sheet.get("must_see", {})
    for item in sheet.get("items", []):
        refs = list(must_see.get(item.get("question_id"), []))
        try:
            validate_score(item.get("score"), refs, f"item {item.get('code')}")
        except ScoreFormatError as exc:
            problems.append(str(exc))
    if not sheet.get("items"):
        problems.append("sheet has no items")
    return problems


def freeze_scores(sheet_path: Path, *, now: datetime | None = None) -> Path:
    """Validate a filled sheet and record its SHA-256 next to it. Refuses a second freeze."""
    frozen_path = sheet_path.with_name(sheet_path.name + FROZEN_SUFFIX)
    if frozen_path.exists():
        raise BlindError(f"scores already frozen: {frozen_path}")
    problems = validate_sheet(_load(sheet_path))
    if problems:
        raise BlindError("sheet is not complete:\n  " + "\n  ".join(problems))
    stamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    write_json(frozen_path, {"sheet_sha256": sha256_file(sheet_path), "frozen_at": stamp})
    return frozen_path


def _run_metrics(record: RunRecord) -> dict[str, Metric]:
    def known(value: float | int | None) -> Metric:
        return UNKNOWN if value is None else float(value)

    return {
        "elapsed_s": known(record.elapsed_s),
        "tool_calls": float(len(record.tool_trace)),
        "tokens_total": known(record.tokens_total),
        "cost_usd": known(record.cost_usd),
    }


def unblind(
    manifest: Manifest, records: list[RunRecord], sheet_path: Path, key_path: Path
) -> list[UnblindedRow]:
    """Join frozen scores to their runs. Refuses unfrozen or changed sheets."""
    frozen_path = sheet_path.with_name(sheet_path.name + FROZEN_SUFFIX)
    if not frozen_path.exists():
        raise BlindError("scores are not frozen; run `fl bench freeze-scores` first")
    if _load(frozen_path).get("sheet_sha256") != sha256_file(sheet_path):
        raise BlindError("the sheet changed after its scores were frozen")
    sheet = _load(sheet_path)
    key = _load(key_path)
    if sheet.get("manifest_hash") != manifest.manifest_hash:
        raise BlindError("sheet belongs to a different manifest")
    if key.get("manifest_hash") != manifest.manifest_hash:
        raise BlindError("key belongs to a different manifest")
    codes: dict[str, str] = key.get("codes", {})
    sheet_codes = [it["code"] for it in sheet["items"]]
    if sorted(sheet_codes) != sorted(codes):
        raise BlindError("sheet codes and key codes differ")
    by_id = {r.run_id: r for r in records}
    rows: list[UnblindedRow] = []
    for item in sheet["items"]:
        run_id = codes[item["code"]]
        if run_id not in by_id:
            raise BlindError(f"key names run {run_id}, which is not in the records")
        record = by_id[run_id]
        if record.question_id != item["question_id"]:
            raise BlindError(f"code {item['code']}: question differs between sheet and run")
        score = item["score"]
        if score["status"] == "scored":
            metrics: dict[str, Metric] = {**score_metrics(score), **_run_metrics(record)}
        else:
            metrics = {}
        rows.append(
            UnblindedRow(
                run_id=run_id,
                code=item["code"],
                assistant=record.assistant,
                condition=record.condition,
                question_id=record.question_id,
                task_type=manifest.question(record.question_id).task_type,
                repeat=record.repeat,
                run_type=record.run_type,
                run_class=record.run_class,
                valid=record.valid,
                deviations=record.protocol_deviations,
                status=score["status"],
                metrics=metrics,
            )
        )
    rows.sort(key=lambda r: (r.assistant, r.question_id, CONDITIONS.index(r.condition), r.repeat))
    return rows


def write_rows(path: Path, rows: list[UnblindedRow]) -> None:
    if path.exists():
        raise BlindError(f"{path} already exists; refusing to overwrite")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r.to_json(), sort_keys=True) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8")


def read_rows(path: Path) -> list[UnblindedRow]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        return [UnblindedRow.from_json(json.loads(ln)) for ln in lines if ln.strip()]
    except (OSError, json.JSONDecodeError, TypeError, KeyError) as exc:
        raise BlindError(f"cannot read unblinded rows {path}: {exc}") from exc
