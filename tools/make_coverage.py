"""Turn Mapterhorn's coverage.pmtiles into a GeoParquet of source footprints.

coverage.pmtiles is a vector tileset (layer ``coverage``, one attribute,
``source``) that Mapterhorn draws on its coverage map. This reads every
zoom-6 tile of it, converts the polygons to longitude and latitude, merges
them per source, and joins each source's row of attribution.json. The result
is one row per source: its footprint, producer, licence, licence PDF and
resolution.

The footprints carry zoom 6's simplification (a tile is 4,096 units across,
so about 150 m at the equator) and are an index of where a source is used,
not a survey boundary.

    python tools/make_coverage.py --state work/state/state.json --out work/coverage/sources.parquet
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import upstream  # noqa: E402

ZOOM = 6
EXTENT = 4096


def tile_to_lonlat(z: int, x: int, y: int):
    """A shapely.transform function from tile units to longitude, latitude."""
    import numpy as np

    n = 2 ** z

    def f(coords):
        # mapbox_vector_tile decodes with y up (0 at the tile's bottom edge).
        gx = (x + coords[:, 0] / EXTENT) / n
        gy = (y + 1 - coords[:, 1] / EXTENT) / n
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * gy))))
        return np.column_stack([gx * 360 - 180, lat])
    return f


def footprints(zoom: int = ZOOM) -> dict:
    import mapbox_vector_tile
    from pmtiles.reader import Reader
    import shapely
    from shapely.geometry import shape

    reader = Reader(upstream._RangeReader(upstream.COVERAGE))
    reader.header()
    n = 2 ** zoom

    def one(xy):
        x, y = xy
        data = reader.get(zoom, x, y)
        if not data:
            return []
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        layer = mapbox_vector_tile.decode(data).get("coverage", {})
        if layer.get("extent", EXTENT) != EXTENT:
            raise SystemExit(f"tile {zoom}/{x}/{y} has extent {layer.get('extent')}")
        to_ll = tile_to_lonlat(zoom, x, y)
        out = []
        for feat in layer.get("features", []):
            geom = shape(feat["geometry"])
            if geom.geom_type in ("Polygon", "MultiPolygon"):
                # Tiles carry a buffer past their edges: clip to the tile, so the
                # merged footprint does not overhang the antimeridian or the poles.
                geom = shapely.clip_by_rect(geom.buffer(0), 0, 0, EXTENT, EXTENT)
                if not geom.is_empty:
                    ll = shapely.make_valid(shapely.transform(geom, to_ll))
                    polys = [g for g in getattr(ll, "geoms", [ll])
                             if g.geom_type in ("Polygon", "MultiPolygon")]
                    if polys:
                        out.append((feat["properties"].get("source"), shapely.union_all(polys)))
        return out

    parts: dict[str, list] = {}
    with ThreadPoolExecutor(upstream.WORKERS) as pool:
        for found in pool.map(one, [(x, y) for y in range(n) for x in range(n)]):
            for sid, geom in found:
                parts.setdefault(sid, []).append(geom)
    # A fixed precision grid (about 1 cm) keeps GEOS's union robust where
    # pieces from neighbouring tiles meet along a shared edge.
    return {sid: shapely.union_all(geoms, grid_size=1e-7) for sid, geoms in parts.items()}


def build(state: dict, out: Path) -> dict:
    import geopandas as gpd

    sources = {s["source"]: s for s in state["attribution"]["doc"]}
    geoms = footprints()
    unknown = sorted(set(geoms) - set(sources))
    if unknown:
        raise SystemExit(f"coverage.pmtiles names sources attribution.json lacks: {unknown}")
    rows = []
    for sid in sorted(geoms):
        s = sources[sid]
        rows.append({"source": sid, "name": s["name"], "producer": s["producer"],
                     "license": s["license"], "license_pdf": s["license_pdf"],
                     "website": s["website"], "resolution_m": float(s["resolution"]),
                     "access_year": int(s["access_year"]), "geometry": geoms[sid]})
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    out.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_parquet(out, compression="zstd", write_covering_bbox=True,
                   schema_version="1.1.0", index=False)
    b = gdf.total_bounds
    return {"rows": len(gdf), "bbox": [round(float(v), 6) for v in b],
            "missing": sorted(set(sources) - set(geoms))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(build(json.loads(args.state.read_text()), args.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
