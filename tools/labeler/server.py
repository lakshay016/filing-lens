"""Local alignment labelling tool (SPEC §6.5, task 1.9).

FastAPI app served on 127.0.0.1 only. It pre-fills exact-hash matches and nothing else:
no similarity, no aligner output. The browser sends the links the author drew; this
server resolves them against the database, derives every label itself and validates the
result before an atomic write.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from filinglens.db.session import make_engine
from filinglens.db.session import session_factory as make_session_factory
from filinglens.evalalign import gold, sample

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# The page loads nothing from any other origin; the header makes the browser enforce it.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

SessionOpener = Callable[[], AbstractContextManager[Session]]


class EdgeIn(BaseModel):
    model_config = ConfigDict(extra="ignore")  # a label sent by the client is never read

    old: list[int] = Field(default_factory=list, max_length=2)
    new: list[int] = Field(default_factory=list, max_length=2)
    moved: bool = False


class PairIn(BaseModel):
    edges: list[EdgeIn]
    complete: bool = False
    seconds_spent: int = Field(default=0, ge=0)


def _para_json(p: gold.ParaView) -> dict[str, Any]:
    return {
        "seq": p.seq,
        "text": p.text,
        "heading_path": list(p.heading_path),
        "is_table": p.is_table,
        "exact_hash": p.exact_hash,
        "masked_hash": p.masked_hash,
    }


def _edge_json(e: gold.GoldEdge) -> dict[str, Any]:
    return {
        "old": [r.seq for r in e.old],
        "new": [r.seq for r in e.new],
        "label": e.label,
        "moved": e.label == "moved",
        "prefilled": e.prefilled,
    }


def _problem(status: int, problems: list[str]) -> JSONResponse:
    return JSONResponse(status_code=status, content={"problems": problems})


def create_app(
    sample_path: Path,
    gold_root: Path,
    include_test: bool = False,
    open_session: SessionOpener | None = None,
) -> FastAPI:
    """Build the app. ``open_session`` is a test seam; by default one engine is created."""
    if open_session is None:
        engine = make_engine()
        factory = make_session_factory(engine)
        open_session = factory

    app = FastAPI(title="Filing Lens alignment labeller", docs_url=None, redoc_url=None)
    lock = threading.Lock()  # autosaves can overlap; one write at a time

    @app.middleware("http")
    async def headers(request: Request, call_next: Callable[[Request], Any]) -> Response:
        response: Response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["Cache-Control"] = "no-store"
        return response

    def find_pair(old: str, new: str, item: str) -> sample.SamplePair:
        if item not in gold.ITEMS:
            raise HTTPException(404, f"Item {item} is not part of the gold data")
        try:
            current = sample.read_sample(sample_path)
        except sample.SampleError as exc:
            logger.warning("sample file unreadable: %s", exc)
            raise HTTPException(404, "the sample file cannot be read") from exc
        for pair in current.pairs:
            if pair.old_accession == old and pair.new_accession == new:
                if pair.split == "test" and not include_test:
                    raise HTTPException(
                        403, "test pairs are closed until task 1.11 (start with --include-test)"
                    )
                return pair
        raise HTTPException(404, "pair is not in the sample file")

    def item_status(session: Session, pair: sample.SamplePair, item: str) -> dict[str, Any]:
        path = gold.gold_path(gold_root, pair.old_accession, pair.new_accession, item)
        if not path.exists():
            return {"item": item, "status": "none", "edges": 0, "seconds_spent": 0}
        try:
            data = gold.load_gold(path)
        except gold.GoldError as exc:
            return {"item": item, "status": "invalid", "problems": list(exc.problems)}
        old = gold.load_paraviews(session, pair.old_accession, item)
        new = gold.load_paraviews(session, pair.new_accession, item)
        problems = gold.validate_gold(data, old, new)
        status = "invalid" if problems else ("complete" if data.header.complete else "in_progress")
        return {
            "item": item,
            "status": status,
            "edges": len(data.edges),
            "seconds_spent": data.header.seconds_spent,
            "problems": problems,
        }

    @app.get("/api/pairs")
    def list_pairs() -> dict[str, Any]:
        try:
            current = sample.read_sample(sample_path)
        except sample.SampleError as exc:
            logger.warning("sample file unreadable: %s", exc)
            raise HTTPException(404, "the sample file cannot be read") from exc
        out: list[dict[str, Any]] = []
        with open_session() as session:
            for pair in current.pairs:
                closed = pair.split == "test" and not include_test
                out.append(
                    {
                        "cik": pair.cik,
                        "ticker": pair.ticker,
                        "fiscal_year": pair.fiscal_year,
                        "old_accession": pair.old_accession,
                        "new_accession": pair.new_accession,
                        "split": pair.split,
                        "restructured": pair.restructured,
                        "closed": closed,
                        "items": []
                        if closed
                        else [item_status(session, pair, i) for i in gold.ITEMS],
                    }
                )
        return {"pairs": out, "items": list(gold.ITEMS)}

    @app.get("/api/pair/{old}/{new}/{item}")
    def get_pair(old: str, new: str, item: str) -> dict[str, Any]:
        pair = find_pair(old, new, item)
        with open_session() as session:
            old_paras = gold.load_paraviews(session, pair.old_accession, item)
            new_paras = gold.load_paraviews(session, pair.new_accession, item)
            if not old_paras or not new_paras:
                raise HTTPException(404, f"Item {item} has no paragraphs on one side")
            path = gold.gold_path(gold_root, old, new, item)
            problems: list[str] = []
            if path.exists():
                try:
                    data = gold.load_gold(path)
                except gold.GoldError as exc:
                    raise HTTPException(500, "; ".join(exc.problems)) from exc
                problems = gold.validate_gold(data, old_paras, new_paras)
                edges = list(data.edges)
                source = "gold"
                complete, seconds = data.header.complete, data.header.seconds_spent
            else:
                edges = gold.prefill(old_paras, new_paras)
                source = "prefill"
                complete, seconds = False, 0
        return {
            "old_accession": old,
            "new_accession": new,
            "item": item,
            "ticker": pair.ticker,
            "fiscal_year": pair.fiscal_year,
            "old": [_para_json(p) for p in old_paras],
            "new": [_para_json(p) for p in new_paras],
            "edges": [_edge_json(e) for e in edges],
            "source": source,
            "complete": complete,
            "seconds_spent": seconds,
            "problems": problems,
        }

    @app.put("/api/pair/{old}/{new}/{item}", response_model=None)
    def put_pair(old: str, new: str, item: str, body: PairIn) -> Any:
        pair = find_pair(old, new, item)
        with lock, open_session() as session:
            old_paras = gold.load_paraviews(session, pair.old_accession, item)
            new_paras = gold.load_paraviews(session, pair.new_accession, item)
            if not old_paras or not new_paras:
                raise HTTPException(404, f"Item {item} has no paragraphs on one side")
            parser_version = gold.parser_version_of(session, pair.new_accession)
        old_by_seq = {p.seq: p for p in old_paras}
        new_by_seq = {p.seq: p for p in new_paras}
        exact_matches = {(e.old[0].seq, e.new[0].seq) for e in gold.prefill(old_paras, new_paras)}

        problems: list[str] = []
        edges: list[gold.GoldEdge] = []
        for number, e in enumerate(body.edges, start=1):
            olds = [old_by_seq.get(s) for s in e.old]
            news = [new_by_seq.get(s) for s in e.new]
            if None in olds or None in news:
                problems.append(f"edge {number}: a paragraph does not exist in this Item")
                continue
            old_list = sorted((p for p in olds if p is not None), key=lambda p: p.seq)
            new_list = sorted((p for p in news if p is not None), key=lambda p: p.seq)
            try:
                label = gold.derive_label(old_list, new_list, e.moved)
            except gold.GoldError as exc:
                problems.extend(f"edge {number}: {m}" for m in exc.problems)
                continue
            prefilled = (
                label == "unchanged"
                and len(old_list) == len(new_list) == 1
                and (old_list[0].seq, new_list[0].seq) in exact_matches
            )
            edges.append(
                gold.GoldEdge(
                    label=label,
                    old=tuple(gold.GoldRef(p.seq, p.exact_hash) for p in old_list),
                    new=tuple(gold.GoldRef(p.seq, p.exact_hash) for p in new_list),
                    prefilled=prefilled,
                )
            )
        if problems:
            return _problem(422, problems)

        path = gold.gold_path(gold_root, old, new, item)
        seconds = body.seconds_spent
        with lock:
            if path.exists():
                with contextlib.suppress(gold.GoldError):  # an unreadable file is replaced
                    seconds = max(seconds, gold.load_gold(path).header.seconds_spent)
            header = gold.GoldHeader(
                old_accession=old,
                new_accession=new,
                item=item,
                parser_version=parser_version,
                n_old=len(old_paras),
                n_new=len(new_paras),
                complete=body.complete,
                labelled_at=gold.utc_now(),
                seconds_spent=seconds,
            )
            data = gold.GoldFile(header=header, edges=gold.sort_edges(edges))
            problems = gold.validate_gold(data, old_paras, new_paras)
            if problems:
                return _problem(422, problems)
            gold.save_gold(path, data)
        return {
            "saved": True,
            "labelled_at": header.labelled_at,
            "complete": header.complete,
            "seconds_spent": header.seconds_spent,
            "edges": [_edge_json(e) for e in data.edges],
        }

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
