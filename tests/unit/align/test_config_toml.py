"""``AlignConfig.from_toml`` and the committed ``config/align.toml`` (task 1.10)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from filinglens.align import AlignConfig
from filinglens.versions import ALIGNER_VERSION

REPO = Path(__file__).resolve().parents[3]


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "align.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_committed_config_holds_the_spec_defaults() -> None:
    # SPEC §6.3 defaults; thresholds unchanged, so the aligner version stays "2"
    cfg = AlignConfig.from_toml(REPO / "config" / "align.toml")
    assert (cfg.tau, cfg.move_threshold, cfg.split_gain, cfg.split_containment) == (
        0.50,
        0.80,
        0.10,
        0.80,
    )
    # `fl align run` uses the AlignConfig() defaults, not this file. If tuning rewrites
    # config/align.toml, this fails on purpose: bump ALIGNER_VERSION, make `fl align run`
    # read the file (or update the defaults) and re-align, in one change.
    assert cfg == AlignConfig(), "config/align.toml differs from the aligner defaults"
    assert ALIGNER_VERSION == "2"


def test_empty_file_gives_defaults(tmp_path: Path) -> None:
    assert AlignConfig.from_toml(write(tmp_path, "")) == AlignConfig()


def test_every_field_can_be_set(tmp_path: Path) -> None:
    text = (
        "tau = 0.4\nmove_threshold = 0.9\nsplit_gain = 0.15\nsplit_containment = 0.7\n"
        "max_gap_cells = 100\nband = 3\nmax_sim_cells = 1000\n"
        "enable_moves = false\nenable_splitmerge = false\n"
    )
    cfg = AlignConfig.from_toml(write(tmp_path, text))
    assert cfg == AlignConfig(0.4, 0.9, 0.15, 0.7, 100, 3, 1000, False, False)
    # the test covers every field of the dataclass
    assert len(dataclasses.fields(AlignConfig)) == 9


def test_integer_accepted_for_a_float(tmp_path: Path) -> None:
    assert AlignConfig.from_toml(write(tmp_path, "tau = 1\n")).tau == 1.0


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("tua = 0.5\n", "unknown setting 'tua'"),
        ('tau = "0.5"\n', "tau must be float"),
        ("band = 2.5\n", "band must be int"),
        ("enable_moves = 1\n", "enable_moves must be bool"),
        ("band = true\n", "band must be int"),
        ("tau = 1.5\n", r"tau must be in \[0, 1\]"),
        ("split_gain = -0.1\n", r"split_gain must be in \[0, 1\]"),
    ],
)
def test_bad_values_raise(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        AlignConfig.from_toml(write(tmp_path, text))
