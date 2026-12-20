from filinglens.align import find_anchors, longest_increasing, unique_matches


# E12
def test_lis_example() -> None:
    assert longest_increasing([3, 0, 1, 4, 2]) == [1, 2, 4]


def test_lis_edges() -> None:
    assert longest_increasing([]) == []
    assert longest_increasing([5]) == [0]
    assert longest_increasing([2, 1, 0]) == [2]


def test_lis_increasing() -> None:
    assert longest_increasing([0, 1, 2, 3]) == [0, 1, 2, 3]


def test_unique_matches_needs_once_on_both_sides() -> None:
    old = ["a", "b", "c", "b", "d"]
    new = ["c", "a", "d", "d", "e"]
    # b twice in old, d twice in new, e not in old
    assert unique_matches(old, new) == [(0, 1), (2, 0)]


def test_unique_matches_sorted_by_old_index() -> None:
    assert unique_matches(["x", "y", "z"], ["z", "y", "x"]) == [(0, 2), (1, 1), (2, 0)]


def test_find_anchors_splits_lis_and_candidates() -> None:
    old = ["a", "b", "c", "d"]
    new = ["b", "c", "a", "d"]
    anchors, candidates = find_anchors(old, new)
    assert anchors == [(1, 0), (2, 1), (3, 3)]
    assert candidates == [(0, 2)]


def test_find_anchors_empty() -> None:
    assert find_anchors([], []) == ([], [])
    assert find_anchors(["a"], []) == ([], [])
