"""Build isolated, offline packets for the R2 human study from frozen local inputs."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import zstandard

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs/reviews/R2-sessions"
PAIRS = {
    "Apple": (
        "apple-1a.html",
        "320193/0000320193-22-000108/aapl-20220924.htm",
        "320193/0000320193-23-000106/aapl-20230930.htm",
    ),
    "Microsoft": (
        "msft-1a.html",
        "789019/0001564590-22-026876/msft-10k_20220630.htm",
        "789019/0000950170-23-035122/msft-20230630.htm",
    ),
}
WORKFLOWS = {
    "usual": "Use your usual workflow with the two original filings.",
    "lens": "Use the Filing Lens comparison (.html) and the two original filings (.htm).",
}


def frozen_hashes() -> dict[str, str]:
    pilot = (GUIDE.parent / "R2-pilot.md").read_text(encoding="utf-8")
    matches = re.findall(r"^([a-f0-9]{64})  (\S+)$", pilot, re.MULTILINE)
    return {name: digest for digest, name in matches}


def prepare(data: Path, hashes: dict[str, str]) -> Path:
    destination = data / "r2/sessions"
    if destination.exists():
        raise FileExistsError(f"Preserving existing session files in {destination}")

    def verify(name: str, content: bytes) -> bytes:
        if hashlib.sha256(content).hexdigest() != hashes.get(name):
            raise ValueError(f"Frozen SHA-256 check failed for {name}")
        return content

    task = (GUIDE / "task.md").read_text(encoding="utf-8")
    with TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)
        with ZipFile(folder / "reference.zip", "w", ZIP_DEFLATED) as ref:
            ref.write(GUIDE / "reference.md", "reference.md")
            for company, (page, earlier, later) in PAIRS.items():
                comparison = verify(f"lens/{page}", (data / "r2" / page).read_bytes())
                originals = {}
                for source in (earlier, later):
                    raw = (data / "raw" / f"{source}.zst").read_bytes()
                    name = Path(source).name
                    doc = zstandard.ZstdDecompressor().decompress(raw)
                    originals[name] = verify(f"reference/{name}", doc)
                    ref.writestr(name, doc)

                for workflow, instruction in WORKFLOWS.items():
                    archive = folder / f"{company.lower()}-{workflow}.zip"
                    with ZipFile(archive, "w", ZIP_DEFLATED) as packet:
                        sheet = task.replace("{{company}}", company)
                        packet.writestr("task.md", sheet.replace("{{workflow}}", instruction))
                        for name, doc in originals.items():
                            packet.writestr(name, doc)
                        if workflow == "lens":
                            packet.writestr(page, comparison)

        (folder / "observations.md").write_bytes((GUIDE / "observations.md").read_bytes())
        folder.rename(destination)
    return destination


if __name__ == "__main__":
    try:
        print(prepare(ROOT / "data", frozen_hashes()))
    except (OSError, ValueError, zstandard.ZstdError) as exc:
        raise SystemExit(str(exc)) from exc
