from __future__ import annotations

import pytest

from filinglens.r5.assign import assign_sides
from filinglens.r5.methods import BASELINE, HISTORY

IDS12 = [f"q{i:02d}" for i in range(1, 13)]


def baseline_sides(key: dict[str, dict[str, str]]) -> list[str]:
    return [next(s for s, m in sides.items() if m == BASELINE) for sides in key.values()]


@pytest.mark.parametrize("seed", [0, 1, 7, 2026, 10**12])
def test_twelve_questions_are_six_six(seed: int) -> None:
    key = assign_sides(IDS12, seed)
    assert list(key) == IDS12
    sides = baseline_sides(key)
    assert sides.count("A") == 6 and sides.count("B") == 6
    for entry in key.values():
        assert set(entry) == {"A", "B"} and set(entry.values()) == {BASELINE, HISTORY}


@pytest.mark.parametrize("n", [1, 3, 5, 11, 13])
def test_odd_counts_differ_by_one(n: int) -> None:
    for seed in range(20):
        sides = baseline_sides(assign_sides([f"q{i:02d}" for i in range(n)], seed))
        assert abs(sides.count("A") - sides.count("B")) == 1
        assert min(sides.count("A"), sides.count("B")) == n // 2


def test_deterministic_and_order_independent() -> None:
    assert assign_sides(IDS12, 5) == assign_sides(list(reversed(IDS12)), 5)
    assert assign_sides(IDS12, 5) == assign_sides(IDS12, 5)


def test_seed_changes_assignment() -> None:
    seen = {tuple(baseline_sides(assign_sides(IDS12, s))) for s in range(30)}
    assert len(seen) > 5
