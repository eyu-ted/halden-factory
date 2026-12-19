"""Putting the chassis into a product, and proving later that nobody changed it.

- install(dest): copy the harness's chassis/ into a product (replacing what was there).
- digest(folder): one sha256 over every chassis file (name and bytes, sorted; caches skipped).
- verify(dest): (same?, what differs). The gate refuses a build whose chassis differs from the harness's copy.

The digest is computed here, by the harness, never by code inside the product.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

CHASSIS = Path(__file__).resolve().parent.parent / "chassis"
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def files_of(folder: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or p.suffix in SKIP_SUFFIXES or any(part in SKIP_DIRS for part in p.parts):
            continue
        # line endings are normalised so a git checkout on Windows gives the same digest
        out[p.relative_to(folder).as_posix()] = p.read_bytes().replace(b"\r\n", b"\n")
    return out


def digest(folder: Path = CHASSIS) -> str:
    h = hashlib.sha256()
    for name, data in files_of(Path(folder)).items():
        h.update(name.encode() + b"\x00" + hashlib.sha256(data).digest())
    return h.hexdigest()


def install(dest: Path) -> str:
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(CHASSIS, dest, ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", "*.pyo"))
    return digest(dest)


def verify(dest: Path) -> tuple[bool, list[str]]:
    """Is the product's chassis the harness's chassis? Returns (same, the files that differ)."""
    ours, theirs = files_of(CHASSIS), files_of(Path(dest)) if Path(dest).exists() else {}
    differ = sorted(n for n in set(ours) | set(theirs) if ours.get(n) != theirs.get(n))
    return not differ, differ
