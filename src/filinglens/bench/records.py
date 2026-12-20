"""Run records for the R3b benchmark: validation and append-only JSONL (SPEC §9.6).

A run record describes one answer: performed by a person in a fresh chat and entered
by hand, or replayed from a stored response. Nothing here calls a model.

Run types:

- ``live_mcp``: a person ran condition B or C with live tool use through MCP. Only
  these count as MCP runs.
- ``live_no_tools``: a person ran condition A with the filings supplied and no tools.
- ``static_replay``: a stored or mocked response replayed for any condition. Reported
  separately as a diagnostic, never mixed with live runs.

Unknown values (tokens, cost, timings, truncation) are ``null``, never zero.

Structural problems (unknown ids, wrong run type for the condition, an unavailable
condition, a manifest mismatch) reject the record. Protocol problems that a person can
truthfully report (a tool outside the condition, budget exceeded, web access on, not a
fresh chat) are kept as ``protocol_deviations``; such a run is stored but is not a valid
run for comparisons.

Storage is append-only: each line carries ``seq`` and ``chain``, where ``chain`` is the
SHA-256 of the previous line's chain and this record's canonical JSON. Editing or
deleting an earlier line breaks the chain and :func:`read_records` refuses the file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from filinglens.bench.manifest import CONDITION_TOOLS, Manifest

RUN_TYPES = ("live_mcp", "live_no_tools", "static_replay")
LIVE_RUN_TYPES = ("live_mcp", "live_no_tools")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
GENESIS = "0" * 64


class RecordError(Exception):
    """A run record or record file is invalid."""


@dataclass(frozen=True, slots=True)
class ToolCall:
    tool: str
    arguments: dict[str, Any]
    result_chars: int | None
    latency_ms: float | None
    error: str | None


@dataclass(frozen=True, slots=True)
class RunRecord:
    run_id: str
    study_id: str
    manifest_hash: str
    synthetic: bool
    assistant: str
    condition: str
    question_id: str
    repeat: int
    run_type: str
    date: str
    client: str
    visible_model_version: str | None
    settings: dict[str, Any]
    prompt_hash: str
    inputs: tuple[str, ...]
    output: str
    tool_trace: tuple[ToolCall, ...]
    failures: tuple[str, ...]
    truncated: bool | None
    truncation_details: str
    limits_hit: tuple[str, ...]
    fresh_chat: bool | None
    web_access: bool | None
    unrelated_tools_disabled: bool | None
    tokens_input: int | None
    tokens_output: int | None
    cost_usd: float | None
    elapsed_s: float | None
    preparation_s: float | None
    recorder: str
    notes: str
    protocol_deviations: tuple[str, ...]

    @property
    def counts_as_mcp_run(self) -> bool:
        """SPEC §9.6: only live tool use counts as an MCP run."""
        return self.run_type == "live_mcp"

    @property
    def run_class(self) -> str:
        """``live`` or ``static_replay``; the two are never compared with each other."""
        return "live" if self.run_type in LIVE_RUN_TYPES else "static_replay"

    @property
    def valid(self) -> bool:
        return not self.protocol_deviations

    @property
    def tokens_total(self) -> int | None:
        if self.tokens_input is None or self.tokens_output is None:
            return None
        return self.tokens_input + self.tokens_output

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("inputs", "failures", "limits_hit", "protocol_deviations"):
            data[key] = list(data[key])
        data["tool_trace"] = [dict(t) for t in data["tool_trace"]]
        return data


def prompt_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# --- field helpers -----------------------------------------------------------------


def _opt_num(raw: dict[str, Any], key: str, *, integer: bool = False) -> Any:
    value = raw.get(key)
    if value is None:
        return None
    ok_type = (int,) if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, ok_type) or value < 0:
        kind = "a non-negative integer" if integer else "a non-negative number"
        raise RecordError(f"'{key}' must be {kind} or null (unknown)")
    return value if integer else float(value)


def _opt_bool(raw: dict[str, Any], key: str) -> bool | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, bool):
        raise RecordError(f"'{key}' must be true, false or null (unknown)")
    return value


def _string(raw: dict[str, Any], key: str, *, required: bool = True) -> str:
    value = raw.get(key, None if required else "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise RecordError(f"'{key}' must be a {'non-empty ' if required else ''}string")
    return value


def _str_list(raw: dict[str, Any], key: str) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RecordError(f"'{key}' must be a list of strings")
    return tuple(value)


def _tool_trace(raw: dict[str, Any]) -> tuple[ToolCall, ...]:
    items = raw.get("tool_trace", [])
    if not isinstance(items, list):
        raise RecordError("'tool_trace' must be a list")
    out: list[ToolCall] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise RecordError(f"tool_trace[{i}] must be an object")
        args = item.get("arguments", {})
        if not isinstance(args, dict):
            raise RecordError(f"tool_trace[{i}].arguments must be an object")
        error = item.get("error")
        if error is not None and not isinstance(error, str):
            raise RecordError(f"tool_trace[{i}].error must be a string or null")
        try:
            out.append(
                ToolCall(
                    tool=_string(item, "tool"),
                    arguments=args,
                    result_chars=_opt_num(item, "result_chars", integer=True),
                    latency_ms=_opt_num(item, "latency_ms"),
                    error=error,
                )
            )
        except RecordError as exc:
            raise RecordError(f"tool_trace[{i}]: {exc}") from exc
    return tuple(out)


# --- validation --------------------------------------------------------------------


def build_record(raw: dict[str, Any], manifest: Manifest) -> RunRecord:
    """Validate one entered or replayed run against a frozen manifest."""
    if not manifest.frozen:
        raise RecordError("the manifest must be frozen before runs are recorded")
    if not isinstance(raw, dict):
        raise RecordError("a run must be a JSON object")
    if raw.get("manifest_hash", manifest.manifest_hash) != manifest.manifest_hash:
        raise RecordError("record's manifest_hash does not match the frozen manifest")
    if raw.get("study_id", manifest.study_id) != manifest.study_id:
        raise RecordError("record's study_id does not match the manifest")
    synthetic = raw.get("synthetic")
    if synthetic is not manifest.synthetic:
        raise RecordError(
            f"'synthetic' must be {str(manifest.synthetic).lower()} to match the manifest"
        )

    assistant_id = _string(raw, "assistant")
    if assistant_id not in manifest.assistants:
        raise RecordError(f"unknown assistant {assistant_id!r}")
    assistant = manifest.assistants[assistant_id]
    condition = _string(raw, "condition")
    if condition not in CONDITION_TOOLS:
        raise RecordError(f"unknown condition {condition!r}")
    if not assistant.conditions[condition].available:
        raise RecordError(
            f"condition {condition} is unavailable for {assistant_id}: "
            f"{assistant.conditions[condition].reason}"
        )
    question_id = _string(raw, "question_id")
    try:
        question = manifest.question(question_id)
    except KeyError as exc:
        raise RecordError(f"unknown question id {question_id!r}") from exc
    repeat = raw.get("repeat")
    if (
        isinstance(repeat, bool)
        or not isinstance(repeat, int)
        or not (1 <= repeat <= manifest.repeats)
    ):
        raise RecordError(f"'repeat' must be an integer from 1 to {manifest.repeats}")

    run_type = _string(raw, "run_type")
    if run_type not in RUN_TYPES:
        raise RecordError(f"'run_type' must be one of {RUN_TYPES}")
    trace = _tool_trace(raw)
    if run_type == "live_mcp" and condition == "A":
        raise RecordError("condition A has no tools; a live run of A is 'live_no_tools'")
    if run_type == "live_no_tools":
        if condition != "A":
            raise RecordError(
                f"condition {condition} uses MCP tools; a live run of it is 'live_mcp'"
            )
        if trace:
            raise RecordError("a 'live_no_tools' run cannot have a tool trace")

    run_date = _string(raw, "date")
    try:
        date.fromisoformat(run_date)
    except ValueError as exc:
        raise RecordError(f"'date' must be YYYY-MM-DD, got {run_date!r}") from exc

    prompt_text = raw.get("prompt_text")
    prompt_hash = raw.get("prompt_hash")
    if prompt_text is not None:
        if not isinstance(prompt_text, str):
            raise RecordError("'prompt_text' must be a string")
        computed = prompt_sha256(prompt_text)
        if prompt_hash is not None and prompt_hash != computed:
            raise RecordError("'prompt_hash' does not match 'prompt_text'")
        prompt_hash = computed
    if not isinstance(prompt_hash, str) or not _HEX64.match(prompt_hash):
        raise RecordError("give 'prompt_hash' (64 hex chars, SHA-256) or 'prompt_text'")

    settings = raw.get("settings", {})
    if not isinstance(settings, dict):
        raise RecordError("'settings' must be an object")
    visible = raw.get("visible_model_version")
    if visible is not None and (not isinstance(visible, str) or not visible.strip()):
        raise RecordError("'visible_model_version' must be a non-empty string or null")
    inputs = _str_list(raw, "inputs")
    unknown_inputs = [s for s in inputs if s not in question.snapshots]
    if unknown_inputs:
        raise RecordError(f"inputs {unknown_inputs} are not snapshots of {question_id}")

    fresh_chat = _opt_bool(raw, "fresh_chat")
    web_access = _opt_bool(raw, "web_access")
    unrelated_off = _opt_bool(raw, "unrelated_tools_disabled")
    deviations: list[str] = []
    allowed = set(CONDITION_TOOLS[condition])
    stray = sorted({t.tool for t in trace if t.tool not in allowed})
    if stray:
        deviations.append(f"tools outside condition {condition}: {stray}")
    budget = assistant.budgets.tool_calls
    if len(trace) > budget:
        deviations.append(f"tool calls {len(trace)} exceed the budget {budget}")
    elapsed = _opt_num(raw, "elapsed_s")
    if elapsed is not None and elapsed > assistant.budgets.time_limit_s:
        deviations.append(
            f"elapsed {elapsed:g}s exceeds the time limit {assistant.budgets.time_limit_s}s"
        )
    if run_type in LIVE_RUN_TYPES:
        if fresh_chat is False:
            deviations.append("not a fresh isolated chat")
        if web_access is True:
            deviations.append("web access was enabled")
        if unrelated_off is False:
            deviations.append("unrelated tools were not disabled")

    body = {
        "assistant": assistant_id,
        "condition": condition,
        "question_id": question_id,
        "repeat": repeat,
        "run_type": run_type,
        "date": run_date,
        "prompt_hash": prompt_hash,
        "output": raw.get("output"),
    }
    run_id = raw.get("run_id") or "run-" + hashlib.sha256(canonical(body).encode()).hexdigest()[:12]
    if not isinstance(run_id, str):
        raise RecordError("'run_id' must be a string")

    return RunRecord(
        run_id=run_id,
        study_id=manifest.study_id,
        manifest_hash=manifest.manifest_hash,
        synthetic=manifest.synthetic,
        assistant=assistant_id,
        condition=condition,
        question_id=question_id,
        repeat=repeat,
        run_type=run_type,
        date=run_date,
        client=_string(raw, "client"),
        visible_model_version=visible,
        settings=settings,
        prompt_hash=prompt_hash,
        inputs=inputs,
        output=_string(raw, "output", required=False),
        tool_trace=trace,
        failures=_str_list(raw, "failures"),
        truncated=_opt_bool(raw, "truncated"),
        truncation_details=_string(raw, "truncation_details", required=False),
        limits_hit=_str_list(raw, "limits_hit"),
        fresh_chat=fresh_chat,
        web_access=web_access,
        unrelated_tools_disabled=unrelated_off,
        tokens_input=_opt_num(raw, "tokens_input", integer=True),
        tokens_output=_opt_num(raw, "tokens_output", integer=True),
        cost_usd=_opt_num(raw, "cost_usd"),
        elapsed_s=elapsed,
        preparation_s=_opt_num(raw, "preparation_s"),
        recorder=_string(raw, "recorder"),
        notes=_string(raw, "notes", required=False),
        protocol_deviations=tuple(deviations),
    )


def _record_from_json(data: dict[str, Any]) -> RunRecord:
    data = dict(data)
    data["tool_trace"] = tuple(ToolCall(**t) for t in data["tool_trace"])
    for key in ("inputs", "failures", "limits_hit", "protocol_deviations"):
        data[key] = tuple(data[key])
    return RunRecord(**data)


# --- storage -----------------------------------------------------------------------


def _chain(prev: str, record_json: dict[str, Any]) -> str:
    return hashlib.sha256((prev + canonical(record_json)).encode("utf-8")).hexdigest()


def read_records(path: Path) -> list[RunRecord]:
    """Read a run-record file, verifying sequence numbers and the hash chain."""
    if not path.exists():
        return []
    out: list[RunRecord] = []
    prev = GENESIS
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            seq, chain, record_json = entry["seq"], entry["chain"], entry["record"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise RecordError(f"{path}:{lineno}: malformed line") from exc
        if seq != len(out) + 1:
            raise RecordError(f"{path}:{lineno}: expected seq {len(out) + 1}, found {seq}")
        if chain != _chain(prev, record_json):
            raise RecordError(f"{path}:{lineno}: hash chain broken; the file was edited")
        try:
            out.append(_record_from_json(record_json))
        except TypeError as exc:
            raise RecordError(f"{path}:{lineno}: record fields do not match: {exc}") from exc
        prev = chain
    return out


def append_record(path: Path, record: RunRecord) -> int:
    """Append one record; refuse duplicate run ids and duplicate run slots.

    A run slot is (assistant, condition, question, repeat, run type). Returns the new
    record's sequence number.
    """
    existing = read_records(path)
    if existing and existing[0].manifest_hash != record.manifest_hash:
        raise RecordError(f"{path} belongs to a different manifest")
    slot = (record.assistant, record.condition, record.question_id, record.repeat, record.run_type)
    for other in existing:
        if other.run_id == record.run_id:
            raise RecordError(f"run id {record.run_id} is already recorded")
        if (other.assistant, other.condition, other.question_id, other.repeat, other.run_type) == (
            slot
        ):
            raise RecordError(f"run slot {slot} is already recorded as {other.run_id}")
    prev = GENESIS
    if existing:
        last = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()][-1]
        prev = json.loads(last)["chain"]
    record_json = record.to_json()
    entry = {"seq": len(existing) + 1, "chain": _chain(prev, record_json), "record": record_json}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(canonical(entry) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return len(existing) + 1
