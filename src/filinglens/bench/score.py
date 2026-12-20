"""Blinded scoring format for one answer (SPEC §9.6 "Score and decide").

A reviewer fills one ``score`` object per blinded sheet item::

    {
      "status": "scored" | "unscorable",
      "must_see": {"<reference id>": "recovered" | "missed" | "unknown", ...},
      "unsupported_claims": <int >= 0> | "unknown",
      "wrong_year_answers": <int >= 0> | "unknown",
      "citations": [{"ref": "<as cited>", "resolves": true | false | "unknown",
                     "supports": true | false | "unknown"}, ...],
      "scorer": "<reviewer id>",
      "notes": "<free text; required for unscorable>"
    }

``null`` means "not filled in yet"; a sheet cannot be frozen with nulls. ``"unknown"``
is an explicit answer: the reviewer could not tell. Derived metrics keep unknown as
unknown (:data:`UNKNOWN`) and mark undefined ratios as not applicable (:data:`NA`), for
example recall on a question with no must-see changes. Neither is ever turned into 0.
"""

from __future__ import annotations

from typing import Any

UNKNOWN = "unknown"
NA = "n/a"
MUST_SEE_VALUES = ("recovered", "missed", "unknown")
STATUSES = ("scored", "unscorable")

Metric = float | str  # a number, UNKNOWN or NA

# name -> True when higher is better. Score metrics come from the blinded sheet; run
# metrics come from the run record (they are objective and never shown to reviewers).
SCORE_METRICS: dict[str, bool] = {
    "must_see_recall": True,
    "must_see_missed": False,
    "unsupported_claims": False,
    "wrong_year_answers": False,
    "citation_resolve_rate": True,
    "citation_support_rate": True,
}
RUN_METRICS: dict[str, bool] = {
    "elapsed_s": False,
    "tool_calls": False,
    "tokens_total": False,
    "cost_usd": False,
}
METRICS: dict[str, bool] = {**SCORE_METRICS, **RUN_METRICS}


class ScoreFormatError(Exception):
    """A score object is incomplete or malformed."""


def empty_score(must_see_refs: list[str]) -> dict[str, Any]:
    """Template placed in each sheet item; every value starts unfilled (null)."""
    return {
        "status": None,
        "must_see": dict.fromkeys(must_see_refs),
        "unsupported_claims": None,
        "wrong_year_answers": None,
        "citations": [],
        "scorer": None,
        "notes": "",
    }


def _count(score: dict[str, Any], key: str, where: str) -> None:
    value = score.get(key)
    if value == UNKNOWN:
        return
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ScoreFormatError(f"{where}: '{key}' must be an integer >= 0 or \"unknown\"")


def validate_score(score: Any, must_see_refs: list[str], where: str) -> None:
    """Raise :class:`ScoreFormatError` unless ``score`` is complete and well-formed."""
    if not isinstance(score, dict):
        raise ScoreFormatError(f"{where}: score must be an object")
    status = score.get("status")
    if status not in STATUSES:
        raise ScoreFormatError(f"{where}: 'status' must be one of {STATUSES}")
    scorer = score.get("scorer")
    if not isinstance(scorer, str) or not scorer.strip():
        raise ScoreFormatError(f"{where}: 'scorer' must name the reviewer")
    notes = score.get("notes", "")
    if not isinstance(notes, str):
        raise ScoreFormatError(f"{where}: 'notes' must be a string")
    if status == "unscorable":
        if not notes.strip():
            raise ScoreFormatError(f"{where}: an unscorable answer needs a reason in 'notes'")
        return
    must_see = score.get("must_see")
    if not isinstance(must_see, dict) or sorted(must_see) != sorted(must_see_refs):
        raise ScoreFormatError(
            f"{where}: 'must_see' must have exactly the reference ids {sorted(must_see_refs)}"
        )
    for ref, value in must_see.items():
        if value not in MUST_SEE_VALUES:
            raise ScoreFormatError(f"{where}: must_see[{ref!r}] must be one of {MUST_SEE_VALUES}")
    _count(score, "unsupported_claims", where)
    _count(score, "wrong_year_answers", where)
    citations = score.get("citations")
    if not isinstance(citations, list):
        raise ScoreFormatError(f"{where}: 'citations' must be a list")
    for i, cite in enumerate(citations):
        cw = f"{where}: citations[{i}]"
        if not isinstance(cite, dict) or not isinstance(cite.get("ref"), str):
            raise ScoreFormatError(f"{cw} must be an object with a string 'ref'")
        for key in ("resolves", "supports"):
            if cite.get(key) not in (True, False, UNKNOWN):
                raise ScoreFormatError(f'{cw}.{key} must be true, false or "unknown"')
        if cite["resolves"] is False and cite["supports"] is True:
            raise ScoreFormatError(f"{cw}: a citation that does not resolve cannot support")


def _rate(values: list[Any]) -> Metric:
    if not values:
        return NA
    if any(v == UNKNOWN for v in values):
        return UNKNOWN
    return sum(1 for v in values if v is True) / len(values)


def score_metrics(score: dict[str, Any]) -> dict[str, Metric]:
    """Derived per-answer metrics from a validated, scored (not unscorable) score."""
    must = list(score["must_see"].values())
    if not must:
        recall: Metric = NA
        missed: Metric = NA
    elif UNKNOWN in must:
        recall = missed = UNKNOWN
    else:
        recall = must.count("recovered") / len(must)
        missed = float(must.count("missed"))
    out: dict[str, Metric] = {"must_see_recall": recall, "must_see_missed": missed}
    for key in ("unsupported_claims", "wrong_year_answers"):
        value = score[key]
        out[key] = UNKNOWN if value == UNKNOWN else float(value)
    out["citation_resolve_rate"] = _rate([c["resolves"] for c in score["citations"]])
    out["citation_support_rate"] = _rate([c["supports"] for c in score["citations"]])
    return out
