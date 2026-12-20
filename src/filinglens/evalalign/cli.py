"""``fl eval alignment sample | status | run | tune`` and ``fl label align`` (tasks 1.9, 1.10)."""

from __future__ import annotations

import importlib
import sys
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from sqlalchemy.orm import Session

from filinglens.align.tfidf import TfidfModel
from filinglens.align.types import AlignConfig
from filinglens.config import get_settings
from filinglens.db.session import make_engine, session_factory
from filinglens.edgar.universe import UniverseError, load_universe
from filinglens.evalalign import gold, run, sample
from filinglens.evalalign.baselines import METHODS
from filinglens.evalalign.metrics import DEFAULT_RESAMPLES, DEFAULT_SEED
from filinglens.report import render_alignment, update_section
from filinglens.versions import PARSER_VERSION

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SAMPLE = _REPO_ROOT / "eval" / "alignment" / "sample.toml"
DEFAULT_GOLD = _REPO_ROOT / "eval" / "alignment" / "gold"
DEFAULT_RESULTS = _REPO_ROOT / "eval" / "alignment" / "results"
DEFAULT_CONFIG = _REPO_ROOT / "config" / "align.toml"
DEFAULT_RESULTS_MD = _REPO_ROOT / "docs" / "RESULTS.md"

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


# ------------------------------------------------------------------ run and tune (1.10)


@contextmanager
def _open_session() -> Iterator[Session]:
    """A session on the development database (tests replace this function)."""
    engine = make_engine()
    try:
        with session_factory(engine)() as session:
            yield session
    finally:
        engine.dispose()


def _default_idf() -> Path:
    return get_settings().data_dir / "models" / "idf_v1.npz"


SampleOpt = Annotated[Path, typer.Option("--sample", help="The sample file.")]
GoldOpt = Annotated[Path, typer.Option("--gold-root", help="Directory of gold files.")]
IdfOpt = Annotated[
    Path | None, typer.Option("--idf", help="IDF model (default data/models/idf_v1.npz).")
]
ConfigOpt = Annotated[Path, typer.Option("--config", help="Aligner thresholds (TOML).")]
ResultsOpt = Annotated[Path, typer.Option("--results-dir", help="Where result files go.")]


def _prepare(
    split: str, sample_path: Path, config: Path, idf: Path | None, write: bool
) -> tuple[sample.SampleFile, list[sample.SamplePair], run.GitState, AlignConfig, TfidfModel]:
    """Everything checked before the database is opened; raises ``run.EvalError``."""
    try:
        current = sample.read_sample(sample_path)
    except sample.SampleError as exc:
        raise run.EvalError(f"cannot read the sample file: {exc}") from exc
    pairs = run.select_pairs(current.pairs, split)
    git = run.git_state()
    if write:
        run.require_clean_src(git)
    try:
        cfg = AlignConfig.from_toml(config)
    except (OSError, ValueError) as exc:
        raise run.EvalError(f"cannot read the aligner config: {exc}") from exc
    model_path = idf or _default_idf()
    if not model_path.exists():
        raise run.EvalError(
            f"no IDF model at {model_path}: run `fl align fit-idf --universe t1_rag` first"
        )
    return current, pairs, git, cfg, TfidfModel.load(model_path)


def _print_disagreements(found: list[Mapping[str, Any]]) -> None:
    worst = run.worst_disagreements(found, 10)
    typer.echo(
        f"\nfull algorithm: {len(found)} gold edge(s) not reproduced; the largest {len(worst)}:"
    )
    for d in worst:
        g = d["gold"]
        preds = "; ".join(f"{p['label']} {p['old']}->{p['new']}" for p in d["pred"]) or "none"
        typer.echo(f"- {d['pair']} Item {d['item']}: gold {g['label']} {g['old']}->{g['new']}")
        typer.echo(f"    predicted: {preds}")
        typer.echo(f"    old: {d['old_text'] or '-'}")
        typer.echo(f"    new: {d['new_text'] or '-'}")


@alignment_app.command("run")
def run_command(
    split: Annotated[str, typer.Option("--split", help="Only dev in this task.")] = "dev",
    method: Annotated[
        str, typer.Option("--method", help=f"One of {', '.join(METHODS)}, or all.")
    ] = "all",
    write: Annotated[
        bool, typer.Option("--write", help="Also regenerate the docs/RESULTS.md section.")
    ] = False,
    sample_path: SampleOpt = DEFAULT_SAMPLE,
    gold_root: GoldOpt = DEFAULT_GOLD,
    idf: IdfOpt = None,
    config: ConfigOpt = DEFAULT_CONFIG,
    results_dir: ResultsOpt = DEFAULT_RESULTS,
    results_md: Annotated[
        Path, typer.Option("--results-md", help="The results page --write updates.")
    ] = DEFAULT_RESULTS_MD,
) -> None:
    """Score the aligner, its ablations and the baselines on the gold files of a split."""
    methods = list(METHODS) if method == "all" else [method]
    try:
        if method != "all" and method not in METHODS:
            raise run.EvalError(
                f"unknown method {method!r}; expected one of {', '.join(METHODS)} or all"
            )
        current, pairs, git, cfg, model = _prepare(split, sample_path, config, idf, write)
        with _open_session() as session:
            datas = run.load_pair_data(session, pairs, gold_root)
        results = run.evaluate(datas, methods, model.sim_matrix, cfg)
        now = datetime.now(UTC)
        record = run.base_record(
            kind="run",
            run_id=run.make_run_id(now, split, git.short),
            now=now,
            split=split,
            methods=methods,
            cfg=cfg,
            config_path=config,
            idf_version=model.version,
            git=git,
            sample_path=sample_path,
            sample_seed=current.seed,
            sample_universe=current.universe,
            pairs=pairs,
            n_resamples=DEFAULT_RESAMPLES,
            seed=DEFAULT_SEED,
        )
        record["results"] = results
        path = run.write_result(results_dir, record)
    except run.EvalError as exc:
        raise _fail(str(exc)) from exc

    typer.echo(render_alignment(record))
    if "full" in results:
        typer.echo("\nfull algorithm, per pair: non-identical F1 (all-edge F1)")
        for row in results["full"]["per_pair"]:
            typer.echo(
                f"  {row['old_accession']} -> {row['new_accession']}: "
                f"{row['f1_ni']:.3f} ({row['f1']:.3f})"
            )
        _print_disagreements(results["full"]["disagreements"])
    typer.echo(f"\nwrote {path}")
    if write:
        update_section(results_md, f"alignment-{split}", render_alignment(record))
        typer.echo(f"updated the alignment-{split} section of {results_md}")


@alignment_app.command("tune")
def tune_command(
    write: Annotated[
        bool, typer.Option("--write", help="Store the chosen thresholds in the config file.")
    ] = False,
    sample_path: SampleOpt = DEFAULT_SAMPLE,
    gold_root: GoldOpt = DEFAULT_GOLD,
    idf: IdfOpt = None,
    config: ConfigOpt = DEFAULT_CONFIG,
    results_dir: ResultsOpt = DEFAULT_RESULTS,
) -> None:
    """Grid-search tau, move_threshold and split_gain on the dev split (full algorithm)."""
    split = "dev"
    try:
        current, pairs, git, cfg, model = _prepare(split, sample_path, config, idf, write)
        with _open_session() as session:
            datas = run.load_pair_data(session, pairs, gold_root)
        outcome = run.tune(
            datas, model.sim_matrix, cfg, on_pair=lambda name: typer.echo(f"tuned {name}")
        )
        now = datetime.now(UTC)
        run_id = run.make_run_id(now, split, git.short)
        record = run.base_record(
            kind="tune",
            run_id=run_id,
            now=now,
            split=split,
            methods=["full"],
            cfg=cfg,
            config_path=config,
            idf_version=model.version,
            git=git,
            sample_path=sample_path,
            sample_seed=current.seed,
            sample_universe=current.universe,
            pairs=pairs,
            n_resamples=DEFAULT_RESAMPLES,
            seed=DEFAULT_SEED,
        )
        record["tune"] = outcome.as_dict()
        path = run.write_result(results_dir, record)
    except run.EvalError as exc:
        raise _fail(str(exc)) from exc

    combos = [(m, g) for m in run.MOVE_GRID for g in run.GAIN_GRID]
    f1 = {(r["tau"], r["move_threshold"], r["split_gain"]): r["f1_ni"] for r in outcome.grid}
    typer.echo("non-identical F1 on dev; columns are move_threshold/split_gain")
    typer.echo("tau   " + " ".join(f"{m:.2f}/{g:.2f}" for m, g in combos))
    for tau in run.TAU_GRID:
        typer.echo(f"{tau:.2f}  " + " ".join(f"{f1[(tau, m, g)]:9.4f}" for m, g in combos))
    d = outcome.default
    typer.echo(
        f"\ndefaults {run.SPEC_DEFAULTS}: F1 {d['f1_ni']:.4f} "
        f"(95% CI {d['ci_f1_ni'][0]:.4f}-{d['ci_f1_ni'][1]:.4f}, half-width {d['half_width']:.4f})"
    )
    b = outcome.best
    typer.echo(f"best ({b['tau']}, {b['move_threshold']}, {b['split_gain']}): F1 {b['f1_ni']:.4f}")
    typer.echo(outcome.reason)
    typer.echo(f"chosen: {outcome.chosen}")
    typer.echo(f"\nwrote {path}")
    if write:
        config.write_text(run.render_config(outcome.chosen, run_id), encoding="utf-8")
        typer.echo(f"wrote {config}")
        if outcome.chosen != (cfg.tau, cfg.move_threshold, cfg.split_gain):
            typer.echo(
                "thresholds changed: bump ALIGNER_VERSION and run `fl align run --force` "
                "for the universe before any later task uses stored edges"
            )
