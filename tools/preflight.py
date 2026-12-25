"""Refuse to publish a catalog tree that is not complete and self-consistent.

tools/publish.py calls ``problems()`` before any upload, dry run included:

* the root is the Mapterhorn catalog and links the terrain and coverage
  collections, and no ``TODO(setup)`` survives in the root documents;
* the local state can be built from and is the one the tree was built from
  (the root's ``updated`` equals the state's ``fetched``);
* the terrain collection has its generated ``items.parquet``;
* every local asset under ``catalog/`` (index, overview, footprints,
  thumbnails, styles) matches the size and sha256 its collection declares.
  The overview and the footprints may be absent: a tree built from the
  published state has no local copy, nothing is uploaded for them, and the
  published files are the ones the state describes.

    python tools/preflight.py      # prints the problems, exits 1 if any
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
COLLECTIONS = ("terrain", "coverage")
OPTIONAL_LOCAL = {("terrain", "overview"), ("coverage", "data")}


def sha256_multihash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "1220" + digest.hexdigest()


def problems(base: Path, state_path: Path | None = None) -> list[str]:
    import build_catalog

    out = []
    root_path = base / "catalog.json"
    if not root_path.exists():
        return [f"{root_path} is missing"]
    root = json.loads(root_path.read_text())
    if root.get("id") != "mapterhorn":
        out.append(f"the root catalog is {root.get('id')!r}, not 'mapterhorn'")
    for name in ("catalog.json", "README.md", "AGENTS.md"):
        path = base / name
        if path.exists() and "TODO(setup)" in path.read_text():
            out.append(f"{name} still holds TODO(setup)")
    children = sorted(lk["href"] for lk in root.get("links", []) if lk.get("rel") == "child")
    expected = sorted(f"./{c}/collection.json" for c in COLLECTIONS)
    if children != expected:
        out.append(f"the root's children are {children}, expected {expected}")
    state_path = state_path or build_catalog.STATE
    if not state_path.exists():
        out.append(f"no state at {state_path}; build the tree first")
    else:
        state = json.loads(state_path.read_text())
        out += [f"state: {p}" for p in build_catalog.state_problems(state)]
        if state.get("fetched") != root.get("updated"):
            out.append("the tree was not built from the local state; rebuild it")
    if not (base / "terrain" / "items.parquet").exists():
        out.append("terrain/items.parquet is missing; build the tree first")
    for cid in COLLECTIONS:
        cpath = base / cid / "collection.json"
        if not cpath.exists():
            out.append(f"{cid}/collection.json is missing")
            continue
        coll = json.loads(cpath.read_text())
        for key, asset in coll.get("assets", {}).items():
            href = asset.get("href", "")
            if "://" in href:
                continue
            path = (cpath.parent / href).resolve()
            if not path.is_file():
                if (cid, key) not in OPTIONAL_LOCAL:
                    out.append(f"{cid}: the {key} asset {href} is missing")
                continue
            if path.stat().st_size != asset.get("file:size") \
                    or sha256_multihash(path) != asset.get("file:checksum"):
                out.append(f"{cid}: the local {href} does not match its declared size and "
                           "checksum; rebuild the tree")
    return out


if __name__ == "__main__":
    found = problems(ROOT / "catalog")
    for p in found:
        print(f"  {p}")
    raise SystemExit(1 if found else 0)
