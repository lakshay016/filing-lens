"""``fl eval alignment sample | status`` and ``fl label align`` (task 1.9)."""

from __future__ import annotations

import importlib
import sys
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from filinglens.db.session import make_engine, session_factory
from filinglens.edgar.universe import UniverseError, load_universe
from filinglens.evalalign import gold, sample
from filinglens.versions import PARSER_VERSION

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SAMPLE = _REPO_ROOT / "eval" / "alignment" / "sample.toml"
DEFAULT_GOLD = _REPO_ROOT / "eval" / "alignment" / "gold"

eval_app = typer.Typer(no_args_is_help=True, help="Evaluation of the pipeline.")
alignment_app = typer.Typer(no_args_is_help=True, help="Alignment gold data (SPEC 6.5).")
eval_app.add_typer(alignment_app, name="alignment")

label_app = typer.Typer(no_args_is_help=True, help="Local labelling tools.")


@label_app.callback()
def _label() -> None:
    """Local labelling tools."""


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(2)


@alignment_app.command("sample")
def sample_command(
    universe: Annotated[str, typer.Option("--universe", help="Universe name or TOML path.")] = (
        "t1_rag"
    ),
    seed: Annotated[int, typer.Option("--seed")] = sample.DEFAULT_SEED,
    n: Annotated[int, typer.Option("--n", help="Pairs in the whole sample.")] = 30,
    exclude_universe: Annotated[
        list[str] | None,
        typer.Option(
            "--exclude-universe",
            help="Drop companies of this universe (repeatable; default t0_dev).",
        ),
    ] = None,
    restructuring_slots: Annotated[
        int, typer.Option("--restructuring-slots", help="Slots the author fills by hand.")
    ] = 6,
    write: Annotated[bool, typer.Option("--write", help="Write sample.toml.")] = False,
    assign_split: Annotated[
        bool, typer.Option("--assign-split", help="Mark 10 dev and 20 test pairs in sample.toml.")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="With --assign-split: redo an existing split.")
    ] = False,
    path: Annotated[Path, typer.Option("--sample", help="The sample file.")] = DEFAULT_SAMPLE,
) -> None:
    """Draw the stratified sample of pairs, or (--assign-split) split the chosen 30."""
    if assign_split:
        _assign_split(path, force)
        return

    excluded_names = exclude_universe if exclude_universe is not None else ["t0_dev"]
    try:
        uni = load_universe(universe)
        excluded = [load_universe(name) for name in excluded_names]
    except UniverseError as exc:
        raise _fail(str(exc)) from exc

    engine = make_engine()
    try:
        with session_factory(engine)() as session:
            candidates = sample.collect_candidates(session, uni, excluded)
    finally:
        engine.dispose()

    typer.echo(
        f"{len(candidates)} candidate pair(s) in {uni.name} "
        f"(excluding {', '.join(excluded_names) or 'nothing'}); Items 1A and 7 ok on both sides"
    )
    if not candidates:
        typer.echo("nothing to draw: ingest and parse the universe first")
        raise typer.Exit(1)

    n_draw = max(n - restructuring_slots, 0)
    drawn = sample.draw_pairs(candidates, seed, n_draw)
    table, empty, eras_empty = sample.stratum_report(candidates, drawn)
    typer.echo(f"\ndrew {len(drawn)} of {n_draw} requested (+{restructuring_slots} left to you)")
    typer.echo("\nstratum (division | era | length): candidates / drawn")
    for stratum, (have, got) in table.items():
        typer.echo(f"  {stratum}: {have} / {got}")
    if eras_empty:
        typer.echo(f"\neras with no candidate pair: {', '.join(eras_empty)}")
    if empty:
        typer.echo(f"{len(empty)} empty stratum(s) among the divisions seen; none can be drawn")
    if len(drawn) < n_draw:
        typer.echo(f"warning: only {len(drawn)} pairs could be drawn (company cap or empty strata)")

    typer.echo("\nheading-change score of every candidate pair (highest first)")
    for c in sorted(candidates, key=lambda c: (-c.heading_score, c.old_accession)):
        mark = "*" if c in drawn else " "
        typer.echo(
            f" {mark} {c.heading_score:.3f}  {c.ticker or c.cik}  FY{c.fiscal_year}  "
            f"{c.old_accession} -> {c.new_accession}"
        )

    if not write:
        typer.echo("\n(dry run: add --write to write the sample file)")
        return
    picks = sample.restructuring_candidates(candidates, drawn)
    out = sample.SampleFile(
        seed=seed,
        universe=uni.name,
        created=date.today().isoformat(),
        parser_version=PARSER_VERSION,
        pairs=tuple(sample.pair_of(c) for c in drawn),
        restructuring_candidates=tuple(sample.pair_of(c) for c in picks),
        exclude_universes=tuple(excluded_names),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sample.dumps_sample(out), encoding="utf-8")
    typer.echo(f"\nwrote {path}")


def _assign_split(path: Path, force: bool) -> None:
    try:
        current = sample.read_sample(path)
        if any(p.split for p in current.pairs) and not force:
            raise _fail("a split already exists; --force would redo it (and reshuffle dev/test)")
        pairs = sample.assign_split(current.pairs, current.seed)
    except sample.SampleError as exc:
        raise _fail(str(exc)) from exc
    out = replace(current, pairs=tuple(pairs))
    path.write_text(sample.dumps_sample(out), encoding="utf-8")
    counts = Counter(p.split for p in pairs)
    typer.echo(f"split {len(pairs)} pairs: {counts['dev']} dev, {counts['test']} test -> {path}")


@alignment_app.command("status")
def status_command(
    path: Annotated[Path, typer.Option("--sample", help="The sample file.")] = DEFAULT_SAMPLE,
    gold_root: Annotated[Path, typer.Option("--gold-root")] = DEFAULT_GOLD,
) -> None:
    """Per pair and Item: does a gold file exist, is it complete and valid, labels, time."""
    try:
        current = sample.read_sample(path)
    except sample.SampleError as exc:
        raise _fail(str(exc)) from exc
    engine = make_engine()
    factory = session_factory(engine)
    todo = 0
    try:
        with factory() as session:
            for pair in current.pairs:
                typer.echo(
                    f"{pair.ticker or pair.cik} FY{pair.fiscal_year} "
                    f"[{pair.split or 'no split'}] {pair.old_accession} -> {pair.new_accession}"
                )
                for item in gold.ITEMS:
                    file = gold.gold_path(gold_root, pair.old_accession, pair.new_accession, item)
                    if not file.exists():
                        typer.echo(f"  Item {item}: no gold file")
                        todo += 1
                        continue
                    try:
                        data = gold.load_gold(file)
                    except gold.GoldError as exc:
                        typer.echo(f"  Item {item}: unreadable ({exc})")
                        todo += 1
                        continue
                    old = gold.load_paraviews(session, pair.old_accession, item)
                    new = gold.load_paraviews(session, pair.new_accession, item)
                    problems = gold.validate_gold(data, old, new)
                    counts: Counter[str] = Counter(e.label for e in data.edges)
                    labels = ", ".join(f"{k} {counts[k]}" for k in gold.LABELS if counts[k])
                    state = "complete" if data.header.complete else "in progress"
                    state += ", valid" if not problems else f", {len(problems)} problem(s)"
                    minutes = data.header.seconds_spent / 60
                    typer.echo(f"  Item {item}: {state}; {minutes:.0f} min; {labels or 'no edges'}")
                    for problem in problems[:5]:
                        typer.echo(f"    - {problem}")
                    if problems or not data.header.complete:
                        todo += 1
    finally:
        engine.dispose()
    typer.echo(f"\n{todo} Item file(s) still to finish")


@label_app.command("align")
def align_command(
    port: Annotated[int, typer.Option("--port")] = 8765,
    path: Annotated[Path, typer.Option("--sample", help="The sample file.")] = DEFAULT_SAMPLE,
    gold_root: Annotated[Path, typer.Option("--gold-root")] = DEFAULT_GOLD,
    include_test: Annotated[
        bool,
        typer.Option("--include-test", help="Also open pairs marked test (task 1.11 only)."),
    ] = False,
) -> None:
    """Start the alignment labelling tool on 127.0.0.1."""
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
    try:
        import uvicorn

        server = importlib.import_module("tools.labeler.server")
    except ImportError as exc:
        raise _fail(f"the labelling tool needs the 'tools' dependency group ({exc})") from exc
    app = server.create_app(sample_path=path, gold_root=gold_root, include_test=include_test)
    typer.echo(f"Labelling tool: http://127.0.0.1:{port}/  (Ctrl-C to stop)")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
