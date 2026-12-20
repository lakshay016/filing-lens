from __future__ import annotations

import itertools
from collections import Counter
from pathlib import Path

import pytest

from filinglens.bench.manifest import (
    ManifestError,
    condition_orders,
    freeze_manifest,
    load_manifest,
)

from .synth import frozen_manifest, manifest_toml

EXAMPLE = Path(__file__).resolve().parents[3] / "eval" / "bench" / "example.synthetic.toml"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "m.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_example_manifest_is_valid_and_synthetic() -> None:
    m = load_manifest(EXAMPLE)
    assert m.synthetic
    assert not m.frozen
    assert all(q.id.startswith("SYN-") for q in m.questions)
    assert m.assistants["assistant_y"].available_conditions() == ("A",)
    assert "synthetic example" in m.assistants["assistant_y"].conditions["C"].reason


def test_capabilities_drive_availability(tmp_path: Path) -> None:
    m = load_manifest(write(tmp_path, manifest_toml(y_mcp="unknown")))
    y = m.assistants["syn_y"]
    assert y.available_conditions() == ("A",)
    assert y.conditions["B"].reason == "mcp capability is 'unknown'"
    assert m.assistants["syn_x"].available_conditions() == ("A", "B", "C")
    assert any("syn_y: model_version not configured" in w for w in m.warnings)


def test_tool_call_limit_below_budget_makes_bc_unavailable(tmp_path: Path) -> None:
    text = (
        manifest_toml(y_mcp="yes").replace(
            'mcp = "yes"\nfile_upload = "yes"\n\n', 'mcp = "yes"\nfile_upload = "yes"\n'
        )
        + "tool_call_limit = 2\n"
    )
    m = load_manifest(write(tmp_path, text))
    y = m.assistants["syn_y"]
    assert y.available_conditions() == ("A",)
    assert "below the shared B/C budget 3" in y.conditions["C"].reason


def test_declared_unavailable_needs_reason(tmp_path: Path) -> None:
    text = manifest_toml(y_mcp="yes", extra='\n[assistants.syn_y.unavailable]\nC = ""\n')
    with pytest.raises(ManifestError, match="give the reason"):
        load_manifest(write(tmp_path, text))


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            'tools = ["get_passage", "search_filings"]',
            'tools = ["get_passage", "compare_sections"]',
            "tools must be",
        ),
        ("synthetic = true", 'synthetic = "yes"', "synthetic"),
        ('task_type = "syn_add"', 'task_type = "other"', "not in study.task_types"),
        ("repeats = 2", "repeats = 0", "repeats"),
        ('mcp = "yes"', 'mcp = "maybe"', "must be one of"),
        ("ci_level = 0.9", "ci_level = 1.5", "ci_level"),
        ('snapshots = ["SYN-S1"]\n', 'snapshots = ["SYN-S9"]\n', "unknown snapshot"),
    ],
)
def test_invalid_manifests_are_refused(tmp_path: Path, old: str, new: str, message: str) -> None:
    text = manifest_toml()
    assert old in text
    with pytest.raises(ManifestError, match=message):
        load_manifest(write(tmp_path, text.replace(old, new, 1)))


def test_hash_ignores_comments_and_layout(tmp_path: Path) -> None:
    a = load_manifest(write(tmp_path, manifest_toml()))
    b_path = tmp_path / "b.toml"
    b_path.write_text("# a comment\n" + manifest_toml().replace("\n\n", "\n"), encoding="utf-8")
    assert load_manifest(b_path).manifest_hash == a.manifest_hash


def test_freeze_then_edit_is_refused(tmp_path: Path) -> None:
    path, m = frozen_manifest(tmp_path)
    assert m.frozen and m.frozen_at
    assert load_manifest(path, require_frozen=True).manifest_hash == m.manifest_hash
    with pytest.raises(ManifestError, match="already frozen"):
        freeze_manifest(path)
    path.write_text(
        path.read_text(encoding="utf-8").replace("tool_calls = 3", "tool_calls = 4"),
        encoding="utf-8",
    )
    with pytest.raises(ManifestError, match="changed after freezing"):
        load_manifest(path)


def test_unfrozen_manifest_refused_when_frozen_required(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="not frozen"):
        load_manifest(write(tmp_path, manifest_toml()), require_frozen=True)


def test_counterbalancing_is_deterministic_and_balanced(tmp_path: Path) -> None:
    m = load_manifest(write(tmp_path, manifest_toml(questions=7, repeats=2)))
    first = condition_orders(m)
    assert first == condition_orders(m)
    slots = first["syn_x"]
    assert len(slots) == 14
    assert [(s.question_id, s.repeat) for s in slots] == [
        (f"SYN-Q{i:02d}", r) for i in range(1, 8) for r in (1, 2)
    ]
    counts = Counter(s.order for s in slots)
    assert set(counts) <= set(itertools.permutations("ABC"))
    assert sum(counts.values()) == 14
    full = [counts.get(p, 0) for p in itertools.permutations("ABC")]
    assert max(full) - min(full) <= 1  # 14 slots over 6 orders: 2 or 3 each
    for position in range(3):
        per_pos = Counter(s.order[position] for s in slots)
        assert max(per_pos.values()) - min(per_pos.values()) <= 2
    # An assistant with only A available always runs A alone.
    assert {s.order for s in first["syn_y"]} == {("A",)}


def test_counterbalancing_exact_when_divisible(tmp_path: Path) -> None:
    m = load_manifest(write(tmp_path, manifest_toml(questions=6, repeats=2)))
    counts = Counter(s.order for s in condition_orders(m)["syn_x"])
    assert sorted(counts.values()) == [2] * 6


def test_order_seed_changes_schedule(tmp_path: Path) -> None:
    m1 = load_manifest(write(tmp_path, manifest_toml(questions=6)))
    text = manifest_toml(questions=6).replace("order_seed = 99", "order_seed = 100")
    m2 = load_manifest(write(tmp_path, text))
    assert condition_orders(m1)["syn_x"] != condition_orders(m2)["syn_x"]
