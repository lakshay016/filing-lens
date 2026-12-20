"""``fl bench`` commands for the R3b paired assistant benchmark (SPEC §9.6).

Nothing here calls a model or the network. Default paths sit under
``<data_dir>/bench/<study_id>/``; the key and unblinded rows go to ``private/``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from filinglens.bench import blind as blind_mod
from filinglens.bench.compare import ALL_TASKS, RUN_CLASSES, CompareError, compare, format_report
from filinglens.bench.manifest import (
    Manifest,
    ManifestError,
    condition_orders,
    describe,
    freeze_manifest,
    load_manifest,
)
from filinglens.bench.records import RecordError, append_record, build_record, read_records
from filinglens.config import get_settings

app = typer.Typer(no_args_is_help=True, help="R3b paired assistant benchmark (files only).")

ManifestOpt = Annotated[Path, typer.Option("--manifest", help="Experiment manifest TOML.")]
RecordsOpt = Annotated[
    Path | None, typer.Option("--records", help="Run-record JSONL (default under data dir).")
]
SheetOpt = Annotated[Path | None, typer.Option("--sheet", help="Blinded scoring sheet JSON.")]
KeyOpt = Annotated[Path | None, typer.Option("--key", help="Private blinding key JSON.")]


def study_dir(manifest: Manifest) -> Path:
    return get_settings().data_dir / "bench" / manifest.study_id


def _fail(exc: Exception, code: int = 1) -> typer.Exit:
    typer.echo(f"error: {exc}", err=True)
    return typer.Exit(code)


def _frozen(path: Path) -> Manifest:
    try:
        return load_manifest(path, require_frozen=True)
    except ManifestError as exc:
        raise _fail(exc, 2) from exc


def _records(manifest: Manifest, path: Path | None) -> tuple[Path, list[Any]]:
    path = path or study_dir(manifest) / "runs.jsonl"
    try:
        return path, read_records(path)
    except RecordError as exc:
        raise _fail(exc) from exc


@app.command("validate-manifest")
def validate_manifest(
    path: Annotated[Path, typer.Argument(help="Manifest TOML.")],
    schedule: Annotated[
        bool, typer.Option("--schedule", help="Also print the condition order per session.")
    ] = False,
) -> None:
    """Validate a manifest and print its hash, availability and warnings."""
    try:
        manifest = load_manifest(path)
    except ManifestError as exc:
        raise _fail(exc, 2) from exc
    for line in describe(manifest):
        typer.echo(line)
    if schedule:
        for aid, slots in condition_orders(manifest).items():
            typer.echo(f"\nschedule for {aid}:")
            for s in slots:
                typer.echo(f"  {s.question_id} repeat {s.repeat}: {' -> '.join(s.order)}")


@app.command("freeze-manifest")
def freeze_manifest_cmd(path: Annotated[Path, typer.Argument(help="Manifest TOML.")]) -> None:
    """Append the manifest hash; later edits make the manifest unloadable."""
    try:
        manifest = freeze_manifest(path)
    except ManifestError as exc:
        raise _fail(exc, 2) from exc
    typer.echo(f"frozen {path}: {manifest.manifest_hash}")


@app.command("record")
def record(
    manifest_path: ManifestOpt,
    run: Annotated[Path, typer.Option("--run", help="JSON file: one run object or a list.")],
    records: RecordsOpt = None,
) -> None:
    """Append human-entered or replayed runs to the append-only record file."""
    manifest = _frozen(manifest_path)
    records_path = records or study_dir(manifest) / "runs.jsonl"
    try:
        raw = json.loads(run.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise _fail(exc, 2) from exc
    items = raw if isinstance(raw, list) else [raw]
    try:
        built = [build_record(item, manifest) for item in items]
        for rec in built:
            seq = append_record(records_path, rec)
            note = f" ({len(rec.protocol_deviations)} protocol deviations)" if not rec.valid else ""
            mcp = "counts as MCP run" if rec.counts_as_mcp_run else "not an MCP run"
            typer.echo(f"#{seq} {rec.run_id} {rec.run_type}, {mcp}{note}")
            for d in rec.protocol_deviations:
                typer.echo(f"  deviation: {d}")
    except RecordError as exc:
        raise _fail(exc) from exc
    typer.echo(f"records: {records_path}")


@app.command("blind")
def blind(
    manifest_path: ManifestOpt,
    records: RecordsOpt = None,
    must_see: Annotated[
        Path | None,
        typer.Option("--must-see", help="JSON {question_id: [reference ids]} from the frozen set."),
    ] = None,
    sheet: SheetOpt = None,
    key: KeyOpt = None,
) -> None:
    """Write a blinded scoring sheet and, separately, its private key."""
    manifest = _frozen(manifest_path)
    _, recs = _records(manifest, records)
    refs: dict[str, list[str]] | None = None
    if must_see is not None:
        try:
            refs = json.loads(must_see.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise _fail(exc, 2) from exc
        if not isinstance(refs, dict) or not all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in refs.values()
        ):
            raise _fail(ValueError("--must-see must map question ids to lists of strings"), 2)
    sheet_path = sheet or study_dir(manifest) / "sheets" / "sheet.json"
    key_path = key or study_dir(manifest) / "private" / "key.json"
    try:
        sheet_data, key_data = blind_mod.make_sheet(manifest, recs, refs)
        blind_mod.write_sheet_and_key(sheet_data, key_data, sheet_path, key_path)
    except blind_mod.BlindError as exc:
        raise _fail(exc) from exc
    typer.echo(f"sheet ({len(sheet_data['items'])} answers): {sheet_path}")
    typer.echo(f"key (keep away from reviewers): {key_path}")


@app.command("freeze-scores")
def freeze_scores(sheet: Annotated[Path, typer.Option("--sheet", help="Filled sheet.")]) -> None:
    """Validate a filled sheet and record its hash; required before unblinding."""
    try:
        frozen = blind_mod.freeze_scores(sheet)
    except blind_mod.BlindError as exc:
        raise _fail(exc) from exc
    typer.echo(f"scores frozen: {frozen}")


@app.command("unblind")
def unblind(
    manifest_path: ManifestOpt,
    records: RecordsOpt = None,
    sheet: SheetOpt = None,
    key: KeyOpt = None,
    out: Annotated[Path | None, typer.Option("--out", help="Unblinded rows JSONL.")] = None,
) -> None:
    """Join frozen scores to their runs through the key."""
    manifest = _frozen(manifest_path)
    _, recs = _records(manifest, records)
    base = study_dir(manifest)
    out_path = out or base / "private" / "unblinded.jsonl"
    try:
        rows = blind_mod.unblind(
            manifest,
            recs,
            sheet or base / "sheets" / "sheet.json",
            key or base / "private" / "key.json",
        )
        blind_mod.write_rows(out_path, rows)
    except blind_mod.BlindError as exc:
        raise _fail(exc) from exc
    typer.echo(f"unblinded {len(rows)} scored answers: {out_path}")


@app.command("compare")
def compare_cmd(
    manifest_path: ManifestOpt,
    rows: Annotated[Path | None, typer.Option("--rows", help="Unblinded rows JSONL.")] = None,
    run_class: Annotated[
        str, typer.Option("--run-class", help="live (default) or static_replay (diagnostic).")
    ] = "live",
    task_type: Annotated[
        str, typer.Option("--task-type", help="Task type to print, or 'all'.")
    ] = ALL_TASKS,
    out: Annotated[Path | None, typer.Option("--out", help="Write the full report JSON.")] = None,
) -> None:
    """Paired differences C-A, B-A and C-B per assistant with bootstrap intervals."""
    manifest = _frozen(manifest_path)
    if run_class not in RUN_CLASSES:
        raise _fail(ValueError(f"--run-class must be one of {RUN_CLASSES}"), 2)
    if task_type != ALL_TASKS and task_type not in manifest.task_types:
        raise _fail(ValueError(f"unknown task type {task_type!r}"), 2)
    rows_path = rows or study_dir(manifest) / "private" / "unblinded.jsonl"
    try:
        report = compare(manifest, blind_mod.read_rows(rows_path), run_class)
    except (blind_mod.BlindError, CompareError) as exc:
        raise _fail(exc) from exc
    for line in format_report(report, task_type=task_type):
        typer.echo(line)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report.to_json(), indent=2) + "\n", encoding="utf-8")
        typer.echo(f"report: {out}")
