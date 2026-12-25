"""Refuse to publish a catalog tree that is not complete and self-consistent.

tools/publish.py calls ``problems()`` before any upload, dry run included:

* the root is the Mapterhorn catalog and links the terrain and coverage
  collections, and no ``TODO(setup)`` survives in the root documents;
* the local state can be built from and is the one the tree was built from
  (the root's ``updated`` equals the state's ``fetched``);
* the terrain collection has its generated ``items.parquet``, and the items
  reachable from it through child and item links are exactly the state's
  subpyramids, each Feature's ``id`` matching, and the index's rows;
* every local asset under ``catalog/`` (index, overview, footprints,
  thumbnails, styles) matches the size and sha256 its collection declares.
  The overview and the footprints may be absent only at their generated
  path, when the published state records the same checksum for them and the
  object served there has the S3 ETag and size that state records: then the
  published file is the one the metadata describes. A new or changed
  derived file must be local.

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
DERIVED_HREF = {("terrain", "overview"): "./elevation-z6.tif",
                ("coverage", "data"): "./sources.parquet"}


def sha256_multihash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "1220" + digest.hexdigest()


def reachable_items(cpath: Path) -> tuple[dict[str, str], list[str]]:
    """Every item reachable from a collection through its child and item links.

    Returns {Feature id: path} and the problems met on the way (a dangling
    link, an id twice, a Feature whose id is not its file's name).
    """
    items: dict[str, str] = {}
    out: list[str] = []
    todo, seen = [cpath.resolve()], set()
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        for lk in json.loads(path.read_text()).get("links", []):
            if lk.get("rel") not in ("child", "item") or "://" in lk.get("href", ""):
                continue
            target = (path.parent / lk["href"]).resolve()
            if not target.is_file():
                out.append(f"{path.relative_to(cpath.parent.parent)} links a missing {lk['href']}")
            elif lk["rel"] == "child":
                todo.append(target)
            else:
                doc = json.loads(target.read_text())
                fid = doc.get("id") if isinstance(doc, dict) else None
                if not isinstance(doc, dict) or doc.get("type") != "Feature" \
                        or not isinstance(fid, str):
                    out.append(f"{target.name} is not a STAC Item (a Feature with a string id)")
                    continue
                if fid != target.stem:
                    out.append(f"{target.name} holds the Feature {fid!r}")
                if fid in items:
                    out.append(f"the item {fid} is linked twice")
                items[fid] = str(target)
    return items, out


def published_state() -> dict | None:
    """The state the bucket says the published catalog was built from."""
    import urllib.request

    import build_catalog

    try:
        with urllib.request.urlopen(f"{build_catalog.PUBLIC}/sync/state.json", timeout=60) as r:
            return json.loads(r.read())
    except Exception:  # noqa: BLE001 - absent or unreadable both mean "no baseline"
        return None


def served_matches(url: str, record: dict) -> bool:
    """The object at ``url`` has the ETag and size the state recorded for it."""
    import urllib.request

    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as r:
            etag = (r.headers.get("ETag") or "").strip('"')
            size = int(r.headers.get("Content-Length") or -1)
    except Exception:  # noqa: BLE001 - unverifiable counts as not matching
        return False
    return bool(record.get("s3_etag")) and etag == record["s3_etag"] \
        and size == record.get("size")


def problems(base: Path, state_path: Path | None = None,
             published: dict | None | bool = False) -> list[str]:
    """``published`` is the published state, None when there is none, or
    False (the default) to fetch it only if a derived file is absent."""
    import build_catalog
    import pyarrow.parquet as pq
    import upstream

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
    state_ok = False
    if not state_path.exists():
        out.append(f"no state at {state_path}; build the tree first")
    else:
        state = json.loads(state_path.read_text())
        bad = build_catalog.state_problems(state)
        out += [f"state: {p}" for p in bad]
        state_ok = not bad
        if state.get("fetched") != root.get("updated"):
            out.append("the tree was not built from the local state; rebuild it")
    index = base / "terrain" / "items.parquet"
    if not index.exists():
        out.append("terrain/items.parquet is missing; build the tree first")
    elif state_ok and (base / "terrain" / "collection.json").exists():
        tiles = [upstream.subpyramid_tile(i["name"]) for i in state["manifest"]["doc"]["items"]
                 if i["name"] != "planet.pmtiles"]
        expected = sorted(f"{z}-{x}-{y}" for z, x, y in (t for t in tiles if t))
        items, walk = reachable_items(base / "terrain" / "collection.json")
        out += [f"terrain: {p}" for p in walk]
        if sorted(items) != expected:
            out.append(f"terrain: {len(items)} reachable items, the state has {len(expected)} "
                       "subpyramids; rebuild the tree")
        if sorted(pq.read_table(index, columns=["id"]).column("id").to_pylist()) != expected:
            out.append("terrain: items.parquet rows differ from the state's subpyramids")
    for cid in COLLECTIONS:
        cpath = base / cid / "collection.json"
        if not cpath.exists():
            out.append(f"{cid}/collection.json is missing")
            continue
        coll = json.loads(cpath.read_text())
        for (dcid, dkey), dhref in DERIVED_HREF.items():
            if dcid == cid and dkey not in coll.get("assets", {}):
                out.append(f"{cid}: no {dkey} asset; it must be at {dhref}")
        for key, asset in coll.get("assets", {}).items():
            href = asset.get("href", "")
            if (cid, key) in DERIVED_HREF and href != DERIVED_HREF[(cid, key)]:
                out.append(f"{cid}: the {key} asset must be at {DERIVED_HREF[(cid, key)]}, "
                           f"where the generator writes it, not {href}")
                continue
            if "://" in href:
                continue
            path = (cpath.parent / href).resolve()
            if not path.is_file():
                if (cid, key) not in OPTIONAL_LOCAL:
                    out.append(f"{cid}: the {key} asset {href} is missing")
                    continue
                if published is False:
                    published = published_state()
                record = (published or {}).get("overview" if cid == "terrain" else "footprints")
                declared = asset.get("file:checksum")
                if not declared or (record or {}).get("checksum") != declared \
                        or asset.get("file:size") != (record or {}).get("size") \
                        or not served_matches(f"{build_catalog.PUBLIC}/{cid}/{href[2:]}", record):
                    out.append(f"{cid}: {href} is absent and the published one is not the file "
                               "the metadata describes; build it locally before publishing")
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
