#!/usr/bin/env python3
"""Build the standalone ZIP accepted by AstrBot's local plugin installer."""
from __future__ import annotations

import argparse
import re
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "extensions" / "astrbot_plugin_chazhang_tap"


def plugin_version() -> str:
    metadata = (SOURCE / "metadata.yaml").read_text(encoding="utf-8")
    match = re.search(r'^version:\s*["\']?([^"\'\s]+)', metadata, flags=re.MULTILINE)
    if not match:
        raise SystemExit("metadata.yaml has no version")
    return match.group(1)


def build(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"EveryTokenAstrBotPlugin-{plugin_version()}.zip"
    files = sorted(
        path
        for path in SOURCE.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    )
    root = SOURCE.name
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, (Path(root) / path.relative_to(SOURCE)).as_posix())
        for extra in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            path = ROOT / extra
            if path.is_file():
                archive.write(path, (Path(root) / extra).as_posix())
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        assert f"{root}/metadata.yaml" in names
        assert all("__pycache__" not in name and not name.endswith(".pyc") for name in names)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=ROOT / "release")
    args = parser.parse_args()
    print(build(args.outdir))


if __name__ == "__main__":
    main()
