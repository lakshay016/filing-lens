"""Write source-only copies of stored filings for a blind reader.

For each accession: the stored original HTML (decompressed, byte-identical to the stored
raw document) and a plain-text copy of one Item, cut from the raw text without the parser
(same rules as ``check_extraction.py``: one block-level line per line, nothing reordered).
Prints a manifest with SHA-256 hashes. Does not touch the database.

    uv run python scripts/make_source_copies.py --out DIR --item 1A CIK/ACCESSION ...
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_extraction import raw_bounds, raw_text

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--item", required=True)
    p.add_argument("filings", nargs="+", help="CIK/ACCESSION")
    args = p.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for ref in args.filings:
        (path,) = (RAW / ref).glob("*.zst")
        doc = zstandard.ZstdDecompressor().decompress(path.read_bytes())
        name = path.name.removesuffix(".zst")
        (args.out / name).write_bytes(doc)
        raw = raw_text(doc)
        bounds = raw_bounds(raw, args.item)
        if isinstance(bounds, str):
            print(f"{ref}: FAIL {bounds}", file=sys.stderr)
            return 1
        a, b = bounds[0], bounds[1]
        lines, offset = [], 0
        for line in raw.lines:
            if a <= offset < b:
                lines.append(line)
            offset += len(line) + 1
        txt = name.removesuffix(".htm") + f"-item{args.item.lower()}.txt"
        (args.out / txt).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(
            f"{ref}\t{name}\tsha256={hashlib.sha256(doc).hexdigest()}\t"
            f"{txt}\t{len(lines)} lines\t{b - a} chars"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
