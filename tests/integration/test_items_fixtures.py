"""Item segmentation on the four fixture filings (task 1.4). No network, no database."""

from __future__ import annotations

from datetime import date

import pytest

from filinglens.parse.html import extract_blocks
from filinglens.parse.items import segment
from tests.fixtures.filings.load import load_fixture
from tests.snapshot import assert_snapshot

PERIODS = {
    "aapl-fy2022": date(2022, 9, 24),
    "aapl-fy2023": date(2023, 9, 30),
    "xom-fy2022": date(2022, 12, 31),
    "xom-fy2023": date(2023, 12, 31),
}


@pytest.mark.parametrize("name", sorted(PERIODS))
def test_fixture_segmentation(name: str) -> None:
    blocks = extract_blocks(load_fixture(name))
    seg = segment(blocks, PERIODS[name])
    assert (seg.status, seg.notes["status_reasons"]) == ("ok", [])
    assert segment(blocks, PERIODS[name]) == seg  # deterministic

    by_item = {s.item: s for s in seg.sections if s.heading_index is not None}
    assert by_item["1A"].chars > 20_000
    assert by_item["7"].chars > 15_000
    if name.startswith("xom"):
        for item in ("7", "8"):
            assert seg.notes["items"][item]["relocated_ranges"]
            assert by_item[item].chars > 80_000
    else:
        top_two = sorted((s.chars for s in seg.sections), reverse=True)[:2]
        assert by_item["8"].chars in top_two  # largest or second largest
    assert all(by_item[i].chars >= 2_000 for i in ("1", "1A"))

    item_1 = by_item["1"]
    assert item_1.heading_index is not None
    assert item_1.heading_index > 0.05 * len(blocks)  # not the table of contents

    assert_snapshot(
        f"items_{name}",
        [
            [
                s.item,
                blocks[s.heading_index].text if s.heading_index is not None else None,
                s.chars,
                s.end - s.start,
                list(s.combined),
            ]
            for s in seg.sections
        ],
    )
