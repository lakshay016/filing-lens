"""Synthetic manifests, runs and scored rows for the bench tests. No real material."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from filinglens.bench.blind import UnblindedRow
from filinglens.bench.manifest import Manifest, freeze_manifest

PROMPT = "SYNTHETIC task prompt for testing only."


def manifest_toml(
    *,
    questions: int = 4,
    repeats: int = 2,
    task_types: tuple[str, ...] = ("syn_add", "syn_control"),
    y_mcp: str = "no",
    extra: str = "",
) -> str:
    qs = "\n".join(
        f'[[questions]]\nid = "SYN-Q{i:02d}"\ntask_type = "{task_types[i % len(task_types)]}"\n'
        f'snapshots = ["SYN-S1"]\n'
        for i in range(1, questions + 1)
    )
    types = ", ".join(f'"{t}"' for t in task_types)
    return f"""
[study]
id = "syn-study"
synthetic = true
task_types = [{types}]

[snapshots]
ids = ["SYN-S1", "SYN-S2"]

{qs}
[conditions.A]
name = "Direct"
evidence = "filings"
tools = []

[conditions.B]
name = "Extraction"
evidence = "passages"
tools = ["get_passage", "search_filings"]

[conditions.C]
name = "Full MCP"
evidence = "all tools"
tools = ["search_filings", "get_passage", "compare_sections", "get_paragraph_history"]

[budgets]
time_limit_s = 600
tool_calls = 3

[protocol]
repeats = {repeats}
order_seed = 99

[blinding]
seed = 5

[analysis]
bootstrap_seed = 1
bootstrap_resamples = 500
ci_level = 0.9

[assistants.syn_x]
client = "SynClientX"
provider_label = "SynProviderX"
model_version = "syn-model-x-1"

[assistants.syn_x.capabilities]
mcp = "yes"
file_upload = "yes"
verified_on = "2026-12-20"

[assistants.syn_y]
client = "SynClientY"
provider_label = "SynProviderY"

[assistants.syn_y.capabilities]
mcp = "{y_mcp}"
file_upload = "yes"
{extra}
"""


def frozen_manifest(tmp_path: Path, **kwargs: Any) -> tuple[Path, Manifest]:
    path = tmp_path / "manifest.toml"
    path.write_text(manifest_toml(**kwargs), encoding="utf-8")
    return path, freeze_manifest(path)


def run(**overrides: Any) -> dict[str, Any]:
    """A valid live A run for syn_x; override fields as needed."""
    base: dict[str, Any] = {
        "synthetic": True,
        "assistant": "syn_x",
        "condition": "A",
        "question_id": "SYN-Q01",
        "repeat": 1,
        "run_type": "live_no_tools",
        "date": "2026-12-20",
        "client": "SynClientX",
        "visible_model_version": "syn-model-x-1",
        "settings": {"temperature": "default"},
        "prompt_text": PROMPT,
        "inputs": ["SYN-S1"],
        "output": "SYNTHETIC answer.",
        "tool_trace": [],
        "fresh_chat": True,
        "web_access": False,
        "unrelated_tools_disabled": True,
        "tokens_input": None,
        "tokens_output": None,
        "cost_usd": None,
        "elapsed_s": 120.0,
        "preparation_s": 30.0,
        "recorder": "synthetic-test",
    }
    base.update(overrides)
    return base


def mcp_run(condition: str = "C", tools: tuple[str, ...] = ("search_filings",), **kw: Any) -> Any:
    trace = [
        {"tool": t, "arguments": {"q": "x"}, "result_chars": 100, "latency_ms": 5.0, "error": None}
        for t in tools
    ]
    kw.setdefault("run_type", "live_mcp")
    return run(condition=condition, tool_trace=trace, **kw)


def row(
    condition: str,
    question_id: str,
    repeat: int = 1,
    *,
    assistant: str = "syn_x",
    task_type: str = "syn_add",
    run_type: str | None = None,
    valid: bool = True,
    status: str = "scored",
    **metrics: float | str,
) -> UnblindedRow:
    if run_type is None:
        run_type = "live_no_tools" if condition == "A" else "live_mcp"
    return UnblindedRow(
        run_id=f"run-{assistant}-{condition}-{question_id}-{repeat}-{run_type}",
        code="CODE",
        assistant=assistant,
        condition=condition,
        question_id=question_id,
        task_type=task_type,
        repeat=repeat,
        run_type=run_type,
        run_class="static_replay" if run_type == "static_replay" else "live",
        valid=valid,
        deviations=() if valid else ("synthetic deviation",),
        status=status,
        metrics=dict(metrics),
    )
