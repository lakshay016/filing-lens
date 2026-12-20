"""The labelling tool's HTTP API on synthetic pairs (task 1.9). Never touches real gold files."""

from __future__ import annotations

import hashlib
import re
from contextlib import nullcontext
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient
from tools.labeler.server import STATIC_DIR, create_app

from filinglens.db.models import Company, Filing, Paragraph
from filinglens.evalalign import gold, sample

pytestmark = pytest.mark.db

OLD_ACC = "0000999001-22-000001"
NEW_ACC = "0000999001-23-000001"
TEST_OLD = "0000999002-22-000001"
TEST_NEW = "0000999002-23-000001"

# (text, masked key). Masked equal + text different gives a rollforward.
OLD_1A = [
    ("Risk one text.", "r1"),
    ("Revenue was 5 million in 2022.", "rev"),
    ("Duplicate paragraph.", "dup"),
    ("Duplicate paragraph.", "dup"),
    ("Removed paragraph.", "gone"),
    ("Joined first half.", "j1"),
    ("Joined second half.", "j2"),
]
NEW_1A = [
    ("Risk one text.", "r1"),
    ("Revenue was 7 million in 2023.", "rev"),
    ("Duplicate paragraph.", "dup"),
    ("Duplicate paragraph.", "dup"),
    ("Brand new paragraph.", "fresh"),
    ("Joined first half. Joined second half.", "joined"),
    ("Spare.", "spare"),
]


def sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def add_filing(session: Session, cik: int, accession: str, year: int, rows: list) -> None:
    if session.get(Company, cik) is None:
        session.add(Company(cik=cik, name=f"Synthetic {cik}", ticker=f"SYN{cik % 1000}"))
    filing = Filing(
        cik=cik,
        accession=accession,
        form="10-K",
        period_of_report=date(year, 12, 31),
        fiscal_year=year,
        filed_date=date(year + 1, 2, 20),
        primary_document="x.htm",
        fetch_status="ok",
        parse_status="ok",
        parser_version="6",
        parse_notes={"items": {"1A": {"status": "ok"}, "7": {"status": "ok"}}},
    )
    session.add(filing)
    session.flush()
    for item, paragraphs in rows:
        for i, (text, masked) in enumerate(paragraphs):
            session.add(
                Paragraph(
                    filing_id=filing.id,
                    item=item,
                    seq=(0 if item == "1A" else 100) + i,
                    heading_path=["RISKS"],
                    text=text,
                    is_table=False,
                    n_tokens=len(text.split()),
                    exact_hash=sha(text),
                    masked_hash=sha("m:" + masked),
                )
            )
    session.flush()


@pytest.fixture
def client(db_session: Session, tmp_path: Path) -> TestClient:
    add_filing(db_session, 999001, OLD_ACC, 2022, [("1A", OLD_1A), ("7", [("Old MD&A.", "md")])])
    add_filing(db_session, 999001, NEW_ACC, 2023, [("1A", NEW_1A), ("7", [("New MD&A.", "md")])])
    add_filing(db_session, 999002, TEST_OLD, 2022, [("1A", OLD_1A), ("7", OLD_1A)])
    add_filing(db_session, 999002, TEST_NEW, 2023, [("1A", NEW_1A), ("7", NEW_1A)])
    pairs = (
        sample.SamplePair(999001, "SYN1", OLD_ACC, NEW_ACC, 2023, "s", split="dev"),
        sample.SamplePair(999002, "SYN2", TEST_OLD, TEST_NEW, 2023, "s", split="test"),
    )
    sample_path = tmp_path / "sample.toml"
    sample_path.write_text(
        sample.dumps_sample(sample.SampleFile(1, "synthetic", "2026-12-20", "6", pairs)),
        encoding="utf-8",
    )
    app = create_app(
        sample_path=sample_path,
        gold_root=tmp_path / "gold",
        open_session=lambda: nullcontext(db_session),
    )
    return TestClient(app)


URL = f"/api/pair/{OLD_ACC}/{NEW_ACC}/1A"


def full_edges() -> list[dict]:
    """A complete labelling of the synthetic pair."""
    return [
        {"old": [0], "new": [0]},  # unchanged
        {"old": [1], "new": [1]},  # rollforward
        {"old": [2], "new": [2]},  # duplicates: author links them in order
        {"old": [3], "new": [3]},
        {"old": [4], "new": []},  # deleted
        {"old": [], "new": [4]},  # added
        {"old": [5, 6], "new": [5]},  # merged
        {"old": [], "new": [6]},  # added
    ]


def gold_files(tmp_path: Path) -> list[Path]:
    root = tmp_path / "gold"
    return sorted(root.glob("*.jsonl")) if root.exists() else []


def test_pairs_list_marks_missing_files_and_closes_test_pairs(client: TestClient) -> None:
    body = client.get("/api/pairs").json()
    dev, test = body["pairs"]
    assert [i["status"] for i in dev["items"]] == ["none", "none"]
    assert test["closed"] is True and test["items"] == []
    assert client.get(f"/api/pair/{TEST_OLD}/{TEST_NEW}/1A").status_code == 403


def test_get_prefills_exact_matches_only(client: TestClient, tmp_path: Path) -> None:
    data = client.get(URL).json()
    assert data["source"] == "prefill" and data["complete"] is False
    assert len(data["old"]) == 7 and len(data["new"]) == 7
    # only the unique identical paragraph: the duplicates, the rollforward and the rest are not
    assert data["edges"] == [
        {"old": [0], "new": [0], "label": "unchanged", "moved": False, "prefilled": True}
    ]
    assert gold_files(tmp_path) == []  # a GET never writes


def test_put_saves_and_get_returns_the_saved_edges(client: TestClient, tmp_path: Path) -> None:
    res = client.put(URL, json={"edges": full_edges()[:2], "complete": False, "seconds_spent": 42})
    assert res.status_code == 200, res.text
    assert [e["label"] for e in res.json()["edges"]] == ["unchanged", "rollforward"]

    again = client.get(URL).json()
    assert again["source"] == "gold" and again["problems"] == []
    assert again["seconds_spent"] == 42 and again["complete"] is False
    assert [(e["old"], e["new"], e["label"]) for e in again["edges"]] == [
        ([0], [0], "unchanged"),
        ([1], [1], "rollforward"),
    ]
    (path,) = gold_files(tmp_path)
    saved = gold.load_gold(path)
    assert saved.header.n_old == 7 and saved.header.parser_version == "6"
    assert saved.edges[0].prefilled is True and saved.edges[1].prefilled is False
    assert saved.edges[0].old[0].hash == sha("Risk one text.")


def test_label_in_the_file_is_server_derived(client: TestClient, tmp_path: Path) -> None:
    edges = [
        {"old": [1], "new": [1], "label": "added", "prefilled": True},
        {"old": [0], "new": [0], "moved": True, "label": "unchanged"},
    ]
    assert client.put(URL, json={"edges": edges, "complete": False}).status_code == 200
    (path,) = gold_files(tmp_path)
    labels = {e.old[0].seq: e.label for e in gold.load_gold(path).edges}
    assert labels == {0: "moved", 1: "rollforward"}
    assert all(e.prefilled is False for e in gold.load_gold(path).edges if e.label == "moved")


def test_incomplete_item_cannot_be_finished(client: TestClient, tmp_path: Path) -> None:
    res = client.put(URL, json={"edges": full_edges()[:-1], "complete": True})
    assert res.status_code == 422
    assert any("1 new paragraph(s) are in no edge" in p for p in res.json()["problems"])
    assert gold_files(tmp_path) == []


def test_complete_item_is_saved_and_reported_complete(
    client: TestClient, tmp_path: Path, db_session: Session
) -> None:
    res = client.put(URL, json={"edges": full_edges(), "complete": True, "seconds_spent": 5})
    assert res.status_code == 200, res.text
    labels = [e["label"] for e in res.json()["edges"]]
    assert sorted(labels) == sorted(
        [
            "unchanged",
            "rollforward",
            "unchanged",
            "unchanged",
            "deleted",
            "added",
            "merged",
            "added",
        ]
    )
    item = client.get("/api/pairs").json()["pairs"][0]["items"][0]
    assert item["status"] == "complete" and item["edges"] == 8
    (path,) = gold_files(tmp_path)
    old = gold.load_paraviews(db_session, OLD_ACC, "1A")
    new = gold.load_paraviews(db_session, NEW_ACC, "1A")
    assert gold.validate_gold(gold.load_gold(path), old, new) == []


@pytest.mark.parametrize(
    "edges",
    [
        [{"old": [0, 1], "new": [0, 1]}],  # two on two
        [{"old": [0], "new": [4, 6]}],  # split into non-adjacent paragraphs
        [{"old": [4, 6], "new": [0]}],  # merge of non-adjacent paragraphs
        [{"old": [0], "new": [0]}, {"old": [0], "new": [1]}],  # one paragraph in two edges
        [{"old": [99], "new": [0]}],  # unknown paragraph
        [{"old": [], "new": []}],  # empty edge
        [{"old": [0], "new": [4, 5], "moved": True}],  # moved on a split
    ],
)
def test_invalid_shapes_are_rejected_and_nothing_is_written(
    client: TestClient, tmp_path: Path, edges: list[dict]
) -> None:
    res = client.put(URL, json={"edges": edges, "complete": False})
    assert res.status_code == 422
    assert res.json()["problems"]
    assert gold_files(tmp_path) == []


def test_seconds_never_go_backwards(client: TestClient) -> None:
    client.put(URL, json={"edges": [], "complete": False, "seconds_spent": 100})
    client.put(URL, json={"edges": [], "complete": False, "seconds_spent": 30})
    assert client.get(URL).json()["seconds_spent"] == 100


def test_stale_gold_is_reported_not_hidden(client: TestClient, tmp_path: Path) -> None:
    client.put(URL, json={"edges": full_edges()[:2], "complete": False})
    (path,) = gold_files(tmp_path)
    path.write_text(path.read_text().replace(sha("Risk one text."), "0" * 40))
    data = client.get(URL).json()
    assert any("hash does not match" in p for p in data["problems"])
    item = client.get("/api/pairs").json()["pairs"][0]["items"][0]
    assert item["status"] == "invalid"


def test_other_items_and_pairs_are_refused(client: TestClient) -> None:
    assert client.get(f"/api/pair/{OLD_ACC}/{NEW_ACC}/8").status_code == 404
    assert client.get(f"/api/pair/{OLD_ACC}/{TEST_NEW}/1A").status_code == 404
    assert client.put(f"/api/pair/{OLD_ACC}/{TEST_NEW}/1A", json={"edges": []}).status_code == 404


def test_page_loads_nothing_from_other_origins(client: TestClient) -> None:
    index = client.get("/")
    assert index.status_code == 200
    assert "default-src 'none'" in index.headers["content-security-policy"]
    assert index.headers["cache-control"] == "no-store"
    for name in ("index.html", "app.js", "style.css"):
        text = (STATIC_DIR / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://|//cdn|@import|url\(", text), name
        assert client.get(f"/static/{name}").status_code == 200
    # every script and stylesheet the page references is a local /static file
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href)="([^"]+)"', html)
    assert refs and all(r.startswith("/static/") for r in refs)
