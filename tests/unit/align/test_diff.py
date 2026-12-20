from filinglens.align import diff_stats


def test_equal_texts() -> None:
    assert diff_stats("The quick brown fox.", "the quick brown fox") == (0, 0, 0.0)


def test_one_word_replaced_in_ten() -> None:
    old = "one two three four five six seven eight nine ten"
    new = "one two three four five six seven EIGHTY nine ten"
    assert diff_stats(old, new) == (1, 1, 0.1)


def test_empty_vs_five_words() -> None:
    assert diff_stats("", "a b c d e") == (5, 0, 1.0)
    assert diff_stats("a b c d e", "") == (0, 5, 1.0)


def test_both_empty() -> None:
    assert diff_stats("", "  ") == (0, 0, 0.0)


def test_ratio_rounded_to_six_decimals() -> None:
    n_ins, n_del, ratio = diff_stats("a b c", "a b d")
    assert (n_ins, n_del) == (1, 1)
    assert ratio == round(2 / 6, 6)
