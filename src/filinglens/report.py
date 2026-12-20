"""Generate recorded filing coverage from the local manifest, without reading raw filings."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.db.models import Filing
from filinglens.versions import PARSER_VERSION

_HEADER = (
    "# Results\n\nEvery number here is written by a command from a recorded run. "
    "Do not edit by hand.\n"
)


def update_section(path: Path, name: str, body: str) -> None:
    """Keep unrelated sections intact, including their original line endings."""
    begin, end = f"<!-- BEGIN {name} -->", f"<!-- END {name} -->"
    text = path.read_bytes().decode() if path.exists() else _HEADER
    section = f"{begin}\n{body.rstrip()}\n{end}"
    if begin not in text and end not in text:
        text += ("\n" if text.endswith("\n") else "\n\n") + section + "\n"
    elif text.count(begin) == text.count(end) == 1 and text.index(begin) < text.index(end):
        text = text[: text.index(begin)] + section + text[text.index(end) + len(end) :]
    else:
        raise ValueError(f"ambiguous or incomplete {name} markers in {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def write_run_record(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(payload), sort_keys=True, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True, slots=True)
class RunMeta:
    universe: str
    companies: int
    date_utc: str
    commit: str
    parser_version: str = PARSER_VERSION


@dataclass(frozen=True, slots=True)
class CoverageRow:
    fiscal_year: int
    filings: int
    fetched: int
    ok: int
    partial: int
    failed: int


@dataclass
class CoverageReport:
    rows: list[CoverageRow] = field(default_factory=list)
    reasons: Counter[str] = field(default_factory=Counter)
    excluded: Counter[str] = field(default_factory=Counter)
    examples: dict[str, list[str]] = field(default_factory=dict)


def collect_coverage(
    session: Session,
    ciks: Sequence[int],
    forms: Sequence[str],
    *,
    fiscal_year_min: int | None = None,
    fiscal_year_max: int | None = None,
) -> CoverageReport:
    """Account for discovered filings only. Unknown years are never inferred from filing dates."""
    originals = {"10-K", "10-K405"}.intersection(forms)
    if not originals:
        raise ValueError("coverage requires 10-K or 10-K405 in universe forms")
    scope = originals | {f"{form}/A" for form in originals} | {"10-KT", "10-KT/A"}
    query = sa.select(Filing).where(Filing.cik.in_(ciks), Filing.form.in_(scope))
    year = Filing.fiscal_year
    if fiscal_year_min is not None:
        query = query.where(sa.or_(year.is_(None), year >= fiscal_year_min))
    if fiscal_year_max is not None:
        query = query.where(sa.or_(year.is_(None), year <= fiscal_year_max))
    counts: dict[int, Counter[str]] = defaultdict(Counter)
    report = CoverageReport()
    for f in session.scalars(query.order_by(year, Filing.accession)):
        if f.form not in originals:
            report.excluded[f.form] += 1
            continue
        if f.fetch_status == "skipped":
            report.excluded["skipped"] += 1
            continue
        if f.fiscal_year is None:
            report.excluded["unknown_year"] += 1
            continue

        c = counts[f.fiscal_year]
        c["filings"] += 1
        c["fetched"] += int(f.fetch_status == "ok")
        if f.fetch_status != "ok":
            reasons = [f"fetch_{f.fetch_status}"]
        elif f.parse_status is None:
            reasons = ["unparsed"]
        elif f.parser_version != PARSER_VERSION:
            reasons = ["stale_parser"]
        else:
            c[f.parse_status] += 1
            if f.parse_status == "ok":
                continue
            reasons = (f.parse_notes or {}).get("status_reasons") or [f"{f.parse_status}:unknown"]
        for reason in dict.fromkeys(reasons):
            report.reasons[reason] += 1
            examples = report.examples.setdefault(reason, [])
            if len(examples) < 5:
                examples.append(f.accession)

    for fy, c in sorted(counts.items()):
        report.rows.append(
            CoverageRow(fy, c["filings"], c["fetched"], c["ok"], c["partial"], c["failed"])
        )
    return report


def coverage(
    session: Session,
    ciks: Sequence[int],
    forms: Sequence[str],
    *,
    fiscal_year_min: int | None = None,
    fiscal_year_max: int | None = None,
) -> list[CoverageRow]:
    return collect_coverage(
        session, ciks, forms, fiscal_year_min=fiscal_year_min, fiscal_year_max=fiscal_year_max
    ).rows


def _table_line(label: str, rows: Sequence[CoverageRow]) -> str:
    n = sum(r.filings for r in rows)
    ok = sum(r.ok for r in rows)
    percent = f"{100 * ok / n:.1f}%" if n else "—"
    return (
        f"| {label} | {n} | {sum(r.fetched for r in rows)} | {ok} | "
        f"{sum(r.partial for r in rows)} | {sum(r.failed for r in rows)} | {percent} |"
    )


def render_coverage(
    rows: Sequence[CoverageRow],
    reasons: Mapping[str, int],
    meta: RunMeta,
    *,
    excluded: Mapping[str, int] | None = None,
) -> str:
    lines = [
        "## Filing coverage",
        "",
        f"`{meta.universe}` · {meta.companies} companies · {meta.date_utc} UTC · "
        f"commit `{meta.commit}` · parser v{meta.parser_version}",
        "",
        "| Fiscal year | Filings | Fetched | ok | partial | failed | % ok |",
        "|---|---:|---:|---:|---:|---:|---:|",
        *(_table_line(str(r.fiscal_year), [r]) for r in rows),
        _table_line("Total", rows),
        _table_line("Fiscal 2010 and later", [r for r in rows if r.fiscal_year >= 2010]),
        "",
        "Percentages use all eligible originals in the manifest. The three parse columns "
        "count only fetched filings processed by the current parser.",
        "",
        "### Why filings are not `ok`",
        "",
    ]
    if reasons:
        lines.extend(["Each filing counts once per reason and can have multiple reasons.", ""])
        for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"- `{reason}` ({count})")
    else:
        lines.append("No reasons recorded.")
    skipped = excluded or {}
    detail = ", ".join(f"{key} ({value})" for key, value in sorted(skipped.items()))
    suffix = f" — {detail}" if detail else ""
    lines.extend(
        [
            "",
            f"Excluded filings (counted, never guessed at) — {sum(skipped.values())}{suffix}.",
        ]
    )
    return "\n".join(lines)


ALIGNMENT_METHOD_NAMES: dict[str, str] = {
    "full": "Full algorithm",
    "difflib": "Baseline: difflib",
    "greedy": "Baseline: greedy best match",
    "no_moves": "Ablation: no Stage 3 (moves)",
    "no_splitmerge": "Ablation: no Stage 4 (split/merge)",
    "stages12": "Ablation: Stages 1-2 only",
}


def _with_ci(value: float, ci: Sequence[float]) -> str:
    return f"{value:.3f} [{ci[0]:.3f}, {ci[1]:.3f}]"


def render_alignment(record: Mapping[str, Any]) -> str:
    """The ``alignment-dev`` section of ``docs/RESULTS.md`` from a result file of
    ``fl eval alignment run`` (task 1.10): one row per method."""
    versions, git, boot = record["versions"], record["git"], record["bootstrap"]
    lines = [
        f"## Alignment on the {record['split']} split",
        "",
        f"Run `{record['run_id']}` · {record['sample']['n_pairs']} {record['split']} pairs · "
        f"Items {' and '.join(record['items'])} · {record['created_utc']} · "
        f"commit `{git['short']}` · parser v{versions['parser']} · "
        f"aligner v{versions['aligner']} · IDF `{versions['idf']}`",
        "",
        "Development pairs are the data the thresholds are tuned on; these are not "
        "held-out results. The headline is the non-identical columns (edges not labelled "
        f"`unchanged`). Intervals: 95% bootstrap over {boot['unit']}s, "
        f"{boot['n_resamples']} resamples, seed {boot['seed']}.",
        "",
        "| Method | Non-identical precision | Non-identical recall | Non-identical F1 "
        "| All-edge F1 | Label accuracy |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for method, res in record["results"].items():
        ni, all_ = res["non_identical"], res["all"]
        lines.append(
            f"| {ALIGNMENT_METHOD_NAMES.get(method, method)} "
            f"| {_with_ci(ni['precision'], ni['ci']['precision'])} "
            f"| {_with_ci(ni['recall'], ni['ci']['recall'])} "
            f"| {_with_ci(ni['f1'], ni['ci']['f1'])} "
            f"| {all_['f1']:.3f} | {res['label_accuracy']:.3f} |"
        )
    return "\n".join(lines)
