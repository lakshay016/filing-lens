"""Document-level measures of a filing pair (SPEC §6.4, §16 2026-11-15)."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence

from filinglens.align.types import Edge, Para
from filinglens.parse.normalize import norm_exact

# labels whose new-side tokens count as changed text; moved and rollforward do not
_CHANGED = ("added", "modified", "split", "merged")


def _counts(texts: Sequence[str]) -> Counter[str]:
    out: Counter[str] = Counter()
    for text in texts:
        out.update(norm_exact(text).split())
    return out


def cosine_and_jaccard(old_texts: Sequence[str], new_texts: Sequence[str]) -> tuple[float, float]:
    """``(sim_cosine, sim_jaccard)`` of the two sides' ``norm_exact`` tokens, 6 decimals.

    Cosine of raw term-count vectors (no IDF); Jaccard of the term sets. Both 0.0 when
    either side has no tokens. Integer arithmetic until the final division, so the result
    does not depend on token order.
    """
    old, new = _counts(old_texts), _counts(new_texts)
    if not old or not new:
        return 0.0, 0.0
    dot = sum(count * new[tok] for tok, count in old.items() if tok in new)
    norm_old = sum(c * c for c in old.values())
    norm_new = sum(c * c for c in new.values())
    cosine = dot / math.sqrt(norm_old * norm_new)
    shared = sum(1 for tok in old if tok in new)
    jaccard = shared / (len(old) + len(new) - shared)
    return round(min(cosine, 1.0), 6), round(jaccard, 6)


def change_intensity_raw(edges: Iterable[Edge], new: Sequence[Para]) -> float:
    """Share of ``new``'s tokens in ``added``, ``modified``, ``split`` or ``merged`` edges.

    Cosmetic changes are not removed (that is ``change_intensity``, after the
    classifier). 0.0 when ``new`` has no tokens; rounded to 6 decimals.
    """
    tokens = {p.key: p.n_tokens for p in new}
    total = sum(tokens.values())
    changed = 0
    for edge in edges:
        if edge.label in _CHANGED:
            for key in edge.new:
                if key not in tokens:
                    raise ValueError(f"new key {key} of {edge} is not in the new paragraphs")
                changed += tokens[key]
    if total == 0:
        return 0.0
    return round(changed / total, 6)
