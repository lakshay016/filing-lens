"""Word-level diff summary of a matched edge (SPEC §6.3 output, §16 2026-11-15)."""

from __future__ import annotations

from difflib import SequenceMatcher

from filinglens.parse.normalize import norm_exact


def diff_stats(old_text: str, new_text: str) -> tuple[int, int, float]:
    """``(n_ins, n_del, changed_ratio)`` over ``norm_exact`` tokens."""
    old_toks = norm_exact(old_text).split()
    new_toks = norm_exact(new_text).split()
    n_ins = 0
    n_del = 0
    matcher = SequenceMatcher(None, old_toks, new_toks, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            n_del += i2 - i1
        if tag in ("replace", "insert"):
            n_ins += j2 - j1
    total = len(old_toks) + len(new_toks)
    if total == 0:
        return 0, 0, 0.0
    return n_ins, n_del, round((n_ins + n_del) / total, 6)
