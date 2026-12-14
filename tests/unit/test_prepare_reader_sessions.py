"""Offline isolation and provenance checks for the human study packets."""

import hashlib
import runpy
from pathlib import Path
from zipfile import ZipFile

import pytest
import zstandard

script = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "scripts/prepare_reader_sessions.py")
)


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, str]:
    hashes = {}
    (tmp_path / "r2").mkdir()
    for page, earlier, later in script["PAIRS"].values():
        (tmp_path / "r2" / page).write_bytes(page.encode())
        hashes[f"lens/{page}"] = hashlib.sha256(page.encode()).hexdigest()
        for source in (earlier, later):
            path = tmp_path / "raw" / f"{source}.zst"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(zstandard.ZstdCompressor().compress(source.encode()))
            hashes[f"reference/{Path(source).name}"] = hashlib.sha256(source.encode()).hexdigest()
    assert hashes.keys() <= script["frozen_hashes"]().keys()
    return hashes


def test_isolation(tmp_path: Path, inputs: dict[str, str]) -> None:
    result = script["prepare"](tmp_path, inputs)
    with ZipFile(result / "reference.zip") as ref:
        assert set(ref.namelist()) == {"reference.md"} | {
            Path(name).name for name in inputs if name.endswith(".htm")
        }
    for company, (page, earlier, later) in script["PAIRS"].items():
        for workflow in ("usual", "lens"):
            with ZipFile(result / f"{company.lower()}-{workflow}.zip") as packet:
                expected = {"task.md", Path(earlier).name, Path(later).name}
                if workflow == "lens":
                    expected.add(page)
                    assert packet.read(page) == page.encode()
                assert set(packet.namelist()) == expected
                assert b"{{" not in packet.read("task.md")
                assert packet.read(Path(later).name) == later.encode()
    with pytest.raises(FileExistsError):
        script["prepare"](tmp_path, inputs)


@pytest.mark.parametrize("name", ["lens/msft-1a.html", "reference/msft-20230630.htm"])
def test_rejects_drift(tmp_path: Path, inputs: dict[str, str], name: str) -> None:
    inputs[name] = "wrong"
    with pytest.raises(ValueError, match="SHA-256"):
        script["prepare"](tmp_path, inputs)
    assert not (tmp_path / "r2/sessions").exists()
