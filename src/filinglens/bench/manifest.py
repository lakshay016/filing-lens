"""Frozen experiment manifest for the R3b benchmark (SPEC §9.6).

The manifest is a TOML file. :func:`load_manifest` validates it into frozen dataclasses
and computes a manifest hash: SHA-256 over the canonical JSON of the parsed TOML with
the ``[freeze]`` table removed, so comments and layout do not change it. Freezing
appends ``[freeze] manifest_hash = ...``; afterwards a manifest whose content no longer
hashes to the recorded value is refused.

Provider capabilities are configurable data. A condition the configured capabilities
cannot support is recorded as unavailable with the reason; nothing here asserts what a
provider can do.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
import re
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CONDITIONS = ("A", "B", "C")
SEARCH_TOOLS = ("search_filings", "get_passage")
FULL_TOOLS = ("search_filings", "get_passage", "compare_sections", "get_paragraph_history")
# SPEC §9.6: the evidence each condition may use. B and C reach it through MCP.
CONDITION_TOOLS: dict[str, tuple[str, ...]] = {"A": (), "B": SEARCH_TOOLS, "C": FULL_TOOLS}
CAPABILITY_VALUES = ("yes", "no", "unknown")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ManifestError(Exception):
    """The manifest is malformed, inconsistent or changed after freezing."""


@dataclass(frozen=True, slots=True)
class Condition:
    id: str
    name: str
    evidence: str
    tools: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Budgets:
    """Per-run limits. ``tool_calls`` is one number shared by conditions B and C."""

    time_limit_s: int
    tool_calls: int
    context_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What the author configured for one assistant account; claims to verify, not facts."""

    mcp: str  # yes | no | unknown
    file_upload: str  # yes | no | unknown
    context_limit_tokens: int | None
    tool_call_limit: int | None
    verified_on: str | None


@dataclass(frozen=True, slots=True)
class Availability:
    available: bool
    reason: str


@dataclass(frozen=True, slots=True)
class Assistant:
    id: str
    client: str
    provider_label: str
    model_version: str | None
    capabilities: Capabilities
    budgets: Budgets
    conditions: dict[str, Availability]

    def available_conditions(self) -> tuple[str, ...]:
        return tuple(c for c in CONDITIONS if self.conditions[c].available)


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    task_type: str
    snapshots: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Blinding:
    seed: int
    code_length: int
    extra_redact: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Analysis:
    bootstrap_seed: int
    bootstrap_resamples: int
    ci_level: float


@dataclass(frozen=True, slots=True)
class Manifest:
    study_id: str
    synthetic: bool
    description: str
    snapshots: tuple[str, ...]
    task_types: tuple[str, ...]
    questions: tuple[Question, ...]
    conditions: dict[str, Condition]
    budgets: Budgets
    repeats: int
    order_seed: int
    assistants: dict[str, Assistant]
    blinding: Blinding
    analysis: Analysis
    manifest_hash: str
    frozen: bool
    frozen_at: str | None
    warnings: tuple[str, ...]

    def question(self, question_id: str) -> Question:
        for q in self.questions:
            if q.id == question_id:
                return q
        raise KeyError(question_id)


@dataclass(frozen=True, slots=True)
class Slot:
    """One (question, repeat) session: its conditions run in fresh chats in this order."""

    question_id: str
    repeat: int
    order: tuple[str, ...]


# --- hashing -----------------------------------------------------------------------


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def content_hash(raw: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON of the parsed TOML, without the ``freeze`` table."""
    body = {k: v for k, v in raw.items() if k != "freeze"}
    text = json.dumps(_jsonable(body), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- field helpers -----------------------------------------------------------------


def _table(raw: dict[str, Any], key: str, where: str) -> dict[str, Any]:
    value = raw.get(key)
    if not isinstance(value, dict):
        raise ManifestError(f"{where}: missing table [{key}]")
    return value


def _str(raw: dict[str, Any], key: str, where: str, *, required: bool = True) -> str | None:
    value = raw.get(key)
    if value is None:
        if required:
            raise ManifestError(f"{where}: missing string '{key}'")
        return None
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}: '{key}' must be a non-empty string")
    return value


def _req_str(raw: dict[str, Any], key: str, where: str) -> str:
    value = _str(raw, key, where)
    assert value is not None
    return value


def _int(
    raw: dict[str, Any], key: str, where: str, *, required: bool = True, minimum: int = 0
) -> int | None:
    value = raw.get(key)
    if value is None:
        if required:
            raise ManifestError(f"{where}: missing integer '{key}'")
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ManifestError(f"{where}: '{key}' must be an integer >= {minimum}")
    return value


def _req_int(raw: dict[str, Any], key: str, where: str, *, minimum: int = 0) -> int:
    value = _int(raw, key, where, minimum=minimum)
    assert value is not None
    return value


def _ids(raw: Any, where: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw:
        raise ManifestError(f"{where}: must be a non-empty list of ids")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not _ID.match(item):
            raise ManifestError(f"{where}: invalid id {item!r}")
        if item in out:
            raise ManifestError(f"{where}: duplicate id {item!r}")
        out.append(item)
    return tuple(out)


def _strings(raw: Any, where: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(s, str) and s.strip() for s in raw):
        raise ManifestError(f"{where}: must be a list of non-empty strings")
    return tuple(raw)


# --- sections ----------------------------------------------------------------------


def _budgets(raw: dict[str, Any], where: str, base: Budgets | None = None) -> Budgets:
    def pick(key: str, required: bool, minimum: int) -> int | None:
        if key in raw:
            return _int(raw, key, where, minimum=minimum)
        if base is not None:
            value: int | None = getattr(base, key)
            return value
        return _int(raw, key, where, required=required, minimum=minimum)

    time_limit = pick("time_limit_s", True, 1)
    tool_calls = pick("tool_calls", True, 1)
    assert time_limit is not None and tool_calls is not None
    return Budgets(
        time_limit_s=time_limit,
        tool_calls=tool_calls,
        context_tokens=pick("context_tokens", False, 1),
        output_tokens=pick("output_tokens", False, 1),
    )


def _conditions(raw: dict[str, Any]) -> dict[str, Condition]:
    table = _table(raw, "conditions", "manifest")
    if sorted(table) != list(CONDITIONS):
        raise ManifestError(f"[conditions] must define exactly A, B and C, got {sorted(table)}")
    out: dict[str, Condition] = {}
    for cid in CONDITIONS:
        where = f"[conditions.{cid}]"
        body = table[cid]
        if not isinstance(body, dict):
            raise ManifestError(f"{where}: must be a table")
        tools = _strings(body.get("tools", []), f"{where}.tools")
        if tuple(sorted(tools)) != tuple(sorted(CONDITION_TOOLS[cid])):
            raise ManifestError(
                f"{where}: tools must be {list(CONDITION_TOOLS[cid])} (SPEC §9.6), "
                f"got {list(tools)}"
            )
        out[cid] = Condition(
            id=cid,
            name=_req_str(body, "name", where),
            evidence=_req_str(body, "evidence", where),
            tools=CONDITION_TOOLS[cid],
        )
    return out


def _capability(raw: dict[str, Any], key: str, where: str) -> str:
    value = raw.get(key, "unknown")
    if value not in CAPABILITY_VALUES:
        raise ManifestError(f"{where}: '{key}' must be one of {CAPABILITY_VALUES}, got {value!r}")
    return str(value)


def _availability(
    cid: str, caps: Capabilities, budgets: Budgets, declared: dict[str, Any], where: str
) -> Availability:
    reasons: list[str] = []
    if cid in declared:
        reason = declared[cid]
        if not isinstance(reason, str) or not reason.strip():
            raise ManifestError(f"{where}.unavailable.{cid}: give the reason as a string")
        reasons.append(reason)
    if cid == "A" and caps.file_upload != "yes":
        reasons.append(f"file_upload capability is '{caps.file_upload}'")
    if cid in ("B", "C"):
        if caps.mcp != "yes":
            reasons.append(f"mcp capability is '{caps.mcp}'")
        if caps.tool_call_limit is not None and caps.tool_call_limit < budgets.tool_calls:
            reasons.append(
                f"configured tool-call limit {caps.tool_call_limit} is below the shared "
                f"B/C budget {budgets.tool_calls}"
            )
    if (
        caps.context_limit_tokens is not None
        and budgets.context_tokens is not None
        and caps.context_limit_tokens < budgets.context_tokens
    ):
        reasons.append(
            f"configured context limit {caps.context_limit_tokens} is below the context "
            f"budget {budgets.context_tokens}"
        )
    if reasons:
        return Availability(False, "; ".join(reasons))
    return Availability(True, "")


def _assistants(raw: dict[str, Any], budgets: Budgets) -> tuple[dict[str, Assistant], list[str]]:
    table = _table(raw, "assistants", "manifest")
    if not table:
        raise ManifestError("[assistants] must define at least one assistant")
    out: dict[str, Assistant] = {}
    warnings: list[str] = []
    for aid in sorted(table):
        where = f"[assistants.{aid}]"
        if not _ID.match(aid):
            raise ManifestError(f"{where}: invalid assistant id")
        body = table[aid]
        if not isinstance(body, dict):
            raise ManifestError(f"{where}: must be a table")
        cap_raw = body.get("capabilities", {})
        if not isinstance(cap_raw, dict):
            raise ManifestError(f"{where}.capabilities: must be a table")
        cwhere = f"{where}.capabilities"
        caps = Capabilities(
            mcp=_capability(cap_raw, "mcp", cwhere),
            file_upload=_capability(cap_raw, "file_upload", cwhere),
            context_limit_tokens=_int(cap_raw, "context_limit_tokens", cwhere, required=False),
            tool_call_limit=_int(cap_raw, "tool_call_limit", cwhere, required=False),
            verified_on=_str(cap_raw, "verified_on", cwhere, required=False),
        )
        if caps.verified_on is None:
            warnings.append(f"{aid}: capabilities are not marked verified (verified_on missing)")
        own_budgets = body.get("budgets")
        if own_budgets is not None and not isinstance(own_budgets, dict):
            raise ManifestError(f"{where}.budgets: must be a table")
        a_budgets = (
            _budgets(own_budgets, f"{where}.budgets", base=budgets) if own_budgets else budgets
        )
        declared = body.get("unavailable", {})
        if not isinstance(declared, dict) or not set(declared) <= set(CONDITIONS):
            raise ManifestError(f"{where}.unavailable: keys must be conditions A, B or C")
        conditions = {
            cid: _availability(cid, caps, a_budgets, declared, where) for cid in CONDITIONS
        }
        model_version = _str(body, "model_version", where, required=False)
        if model_version is None:
            warnings.append(f"{aid}: model_version not configured; record the visible version")
        out[aid] = Assistant(
            id=aid,
            client=_req_str(body, "client", where),
            provider_label=_req_str(body, "provider_label", where),
            model_version=model_version,
            capabilities=caps,
            budgets=a_budgets,
            conditions=conditions,
        )
        for cid in CONDITIONS:
            if not conditions[cid].available:
                warnings.append(f"{aid}: condition {cid} unavailable ({conditions[cid].reason})")
    return out, warnings


def _questions(
    raw: dict[str, Any], task_types: tuple[str, ...], snapshots: tuple[str, ...]
) -> tuple[Question, ...]:
    items = raw.get("questions")
    if not isinstance(items, list) or not items:
        raise ManifestError("manifest: [[questions]] must list at least one question")
    out: list[Question] = []
    seen: set[str] = set()
    for i, body in enumerate(items):
        where = f"[[questions]] #{i + 1}"
        if not isinstance(body, dict):
            raise ManifestError(f"{where}: must be a table")
        qid = _req_str(body, "id", where)
        if not _ID.match(qid) or qid in seen:
            raise ManifestError(f"{where}: invalid or duplicate question id {qid!r}")
        seen.add(qid)
        task_type = _req_str(body, "task_type", where)
        if task_type not in task_types:
            raise ManifestError(f"{where}: task_type {task_type!r} not in study.task_types")
        q_snaps = _ids(body.get("snapshots"), f"{where}.snapshots")
        unknown = [s for s in q_snaps if s not in snapshots]
        if unknown:
            raise ManifestError(f"{where}: unknown snapshot ids {unknown}")
        out.append(Question(id=qid, task_type=task_type, snapshots=q_snaps))
    return tuple(out)


def parse_manifest(raw: dict[str, Any]) -> Manifest:
    """Validate a parsed manifest TOML document."""
    study = _table(raw, "study", "manifest")
    study_id = _req_str(study, "id", "[study]")
    if not _ID.match(study_id):
        raise ManifestError("[study]: invalid id")
    synthetic = study.get("synthetic")
    if not isinstance(synthetic, bool):
        raise ManifestError("[study]: 'synthetic' must be true or false")
    task_types = _ids(study.get("task_types"), "[study].task_types")
    snapshots = _ids(_table(raw, "snapshots", "manifest").get("ids"), "[snapshots].ids")
    budgets = _budgets(_table(raw, "budgets", "manifest"), "[budgets]")
    protocol = _table(raw, "protocol", "manifest")
    blinding_raw = _table(raw, "blinding", "manifest")
    analysis_raw = _table(raw, "analysis", "manifest")
    ci_level = analysis_raw.get("ci_level")
    if not isinstance(ci_level, float) or not 0.5 <= ci_level < 1.0:
        raise ManifestError("[analysis]: 'ci_level' must be a float in [0.5, 1.0)")
    assistants, warnings = _assistants(raw, budgets)

    freeze = raw.get("freeze")
    digest = content_hash(raw)
    frozen = False
    frozen_at: str | None = None
    if freeze is not None:
        if not isinstance(freeze, dict) or not isinstance(freeze.get("manifest_hash"), str):
            raise ManifestError("[freeze]: must hold the string 'manifest_hash'")
        if freeze["manifest_hash"] != digest:
            raise ManifestError(
                "manifest changed after freezing: recorded hash "
                f"{freeze['manifest_hash'][:12]}..., content hashes to {digest[:12]}..."
            )
        frozen = True
        frozen_at = str(freeze.get("frozen_at")) if freeze.get("frozen_at") else None
    if not synthetic:
        warnings.append("study.synthetic is false: this manifest describes a real study")

    return Manifest(
        study_id=study_id,
        synthetic=synthetic,
        description=_str(study, "description", "[study]", required=False) or "",
        snapshots=snapshots,
        task_types=task_types,
        questions=_questions(raw, task_types, snapshots),
        conditions=_conditions(raw),
        budgets=budgets,
        repeats=_req_int(protocol, "repeats", "[protocol]", minimum=1),
        order_seed=_req_int(protocol, "order_seed", "[protocol]"),
        assistants=assistants,
        blinding=Blinding(
            seed=_req_int(blinding_raw, "seed", "[blinding]"),
            code_length=_int(blinding_raw, "code_length", "[blinding]", required=False, minimum=4)
            or 6,
            extra_redact=_strings(blinding_raw.get("extra_redact"), "[blinding].extra_redact"),
        ),
        analysis=Analysis(
            bootstrap_seed=_req_int(analysis_raw, "bootstrap_seed", "[analysis]"),
            bootstrap_resamples=_req_int(
                analysis_raw, "bootstrap_resamples", "[analysis]", minimum=100
            ),
            ci_level=ci_level,
        ),
        manifest_hash=digest,
        frozen=frozen,
        frozen_at=frozen_at,
        warnings=tuple(warnings),
    )


def load_manifest(path: Path, *, require_frozen: bool = False) -> Manifest:
    """Load and validate a manifest; refuse one changed after freezing."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    manifest = parse_manifest(raw)
    if require_frozen and not manifest.frozen:
        raise ManifestError(f"manifest {path} is not frozen; run `fl bench freeze-manifest` first")
    return manifest


def freeze_manifest(path: Path, *, now: datetime | None = None) -> Manifest:
    """Append a ``[freeze]`` table with the manifest hash. Refuses a frozen manifest."""
    manifest = load_manifest(path)
    if manifest.frozen:
        raise ManifestError(f"manifest {path} is already frozen")
    stamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    text = path.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    text += f'\n[freeze]\nmanifest_hash = "{manifest.manifest_hash}"\nfrozen_at = "{stamp}"\n'
    path.write_text(text, encoding="utf-8")
    frozen = load_manifest(path, require_frozen=True)
    assert frozen.manifest_hash == manifest.manifest_hash
    return frozen


# --- counterbalancing --------------------------------------------------------------


def condition_orders(manifest: Manifest) -> dict[str, list[Slot]]:
    """Counterbalanced condition order per assistant, deterministic for the order seed.

    For each assistant, every (question, repeat) slot gets one permutation of the
    assistant's available conditions. Permutation counts differ by at most one; which
    permutations take the remainder and the assignment to slots are drawn from
    ``random.Random(f"{order_seed}:{assistant_id}")``, so each assistant's schedule is
    independent of the others.
    """
    out: dict[str, list[Slot]] = {}
    slots = [(q.id, r) for q in manifest.questions for r in range(1, manifest.repeats + 1)]
    for aid in sorted(manifest.assistants):
        available = manifest.assistants[aid].available_conditions()
        if not available:
            out[aid] = []
            continue
        perms = list(itertools.permutations(available))
        rng = random.Random(f"{manifest.order_seed}:{aid}")
        base, extra = divmod(len(slots), len(perms))
        extras = set(rng.sample(range(len(perms)), extra))
        pool = [p for i, p in enumerate(perms) for _ in range(base + (1 if i in extras else 0))]
        rng.shuffle(pool)
        out[aid] = [Slot(q, r, order) for (q, r), order in zip(slots, pool, strict=True)]
    return out


def describe(manifest: Manifest) -> list[str]:
    """Human-readable summary lines for ``fl bench validate-manifest``."""
    lines = [
        f"study: {manifest.study_id}{' (SYNTHETIC)' if manifest.synthetic else ''}",
        f"manifest hash: {manifest.manifest_hash}",
        f"frozen: {'yes, at ' + str(manifest.frozen_at) if manifest.frozen else 'no'}",
        f"questions: {len(manifest.questions)}  repeats: {manifest.repeats}  "
        f"snapshots: {len(manifest.snapshots)}",
        f"budgets: time {manifest.budgets.time_limit_s}s, tool calls (B and C) "
        f"{manifest.budgets.tool_calls}, context {manifest.budgets.context_tokens or 'unset'}, "
        f"output {manifest.budgets.output_tokens or 'unset'}",
    ]
    for aid, a in manifest.assistants.items():
        conds = ", ".join(
            f"{c}={'available' if a.conditions[c].available else 'unavailable'}" for c in CONDITIONS
        )
        lines.append(f"assistant {aid} ({a.client}): {conds}")
    lines.extend(f"warning: {w}" for w in manifest.warnings)
    return lines
