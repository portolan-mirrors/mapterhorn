#!/usr/bin/env python3
"""The generated tree is complete and matches the state it was built from.

Run after tools/build_catalog.py (CI builds the tree from the published state
first). Checks, for every collection the root links:

* a collection with items has ``items.parquet``, registered with the
  ``collection-mirror`` role, with the stac-geoparquet columns, and one row
  per item. The item ids in the parquet, the item files on disk and the
  Feature ids reachable from the collection through child and item links are
  the same set, and equal the subpyramids in the state;
* a collection with no items carries its data at collection level (the
  single-file layout, PORTO-CORE-017, rashid PTL-COL-001) and is exempt from
  items.parquet. It must then have a data asset of its own.
"""
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import preflight  # noqa: E402
import upstream  # noqa: E402

CATALOG = ROOT / "catalog"
REQUIRED = {"id", "stac_version", "assets", "bbox", "geometry", "collection"}

failures = []


def items_under(cpath: Path) -> tuple[list[str], list[str]]:
    """The item files on disk under a collection, and the Feature ids
    reachable from it through child and item links (read from the Features)."""
    cdir = cpath.parent
    files = sorted(p.stem for p in cdir.rglob("*.json")
                   if p.stem == p.parent.name and p.parent != cdir)
    reached, walk = preflight.reachable_items(cpath)
    failures.extend(f"{cpath.parent.name}: {p}" for p in walk)
    return files, sorted(reached)


state = json.loads(build_catalog.STATE.read_text())
subpyramids = sorted(f"{t[0]}-{t[1]}-{t[2]}" for t in
                     (upstream.subpyramid_tile(i["name"]) for i in state["manifest"]["doc"]["items"])
                     if t)
root = json.loads((CATALOG / "catalog.json").read_text())
for href in [lk["href"] for lk in root["links"] if lk["rel"] == "child"]:
    cpath = (CATALOG / href).resolve()
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    cid = coll["id"]
    files, links = items_under(cpath)
    if not files and not links:
        # Single-file layout: exempt from items.parquet, data at collection level.
        if not any("data" in a.get("roles", []) for a in coll["assets"].values()):
            failures.append(f"{cid}: no items and no collection-level data asset")
        if (cdir / "items.parquet").exists():
            failures.append(f"{cid}: items.parquet without items")
        print(f"{cid}: single-file collection, exempt from items.parquet")
        continue
    parquet = cdir / "items.parquet"
    if not parquet.exists():
        failures.append(f"{cid}: has items but no items.parquet")
        continue
    if coll["assets"].get("items", {}).get("roles") != ["collection-mirror"]:
        failures.append(f"{cid}: no collection-mirror asset for items.parquet")
    table = pq.read_table(parquet)
    missing = REQUIRED - set(table.column_names)
    if missing:
        failures.append(f"{cid}: items.parquet lacks {sorted(missing)}")
    rows = sorted(table.column("id").to_pylist())
    if not (rows == files == links):
        failures.append(f"{cid}: parquet rows ({len(rows)}), item files ({len(files)}) and "
                        f"item links ({len(links)}) disagree")
    if cid == "terrain" and rows != subpyramids:
        failures.append(f"terrain: items differ from the state's {len(subpyramids)} subpyramids")
    print(f"{cid}: {len(rows)} items, items.parquet has every one")

for f in failures:
    print(f"FAIL {f}")
raise SystemExit(1 if failures else 0)
