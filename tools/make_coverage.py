"""Turn Mapterhorn's coverage.pmtiles into a GeoParquet of source footprints.

coverage.pmtiles is a vector tileset (layer ``coverage``, one attribute,
``source``) that Mapterhorn draws on its coverage map. This reads every
zoom-6 tile of the copy tools/upstream.py fetched, converts the polygons to longitude and latitude, merges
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
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import upstream  # noqa: E402

ZOOM = 6
EXTENT = upstream.COVERAGE_EXTENT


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


def footprints(path: Path = upstream.COVERAGE_LOCAL, zoom: int = ZOOM) -> dict:
    """Every source's footprint, from the zoom-``zoom`` tiles of the local
    coverage.pmtiles that fetch_state() checksummed."""
    import shapely

    reader, handle = upstream.coverage_reader(path)
    n = 2 ** zoom
    parts: dict[str, list] = {}
    with handle:
        for y in range(n):
            for x in range(n):
                data = reader.get(zoom, x, y)
                if not data:
                    continue
                to_ll = tile_to_lonlat(zoom, x, y)
                for sid, geom in upstream.tile_polygons(data):
                    ll = shapely.make_valid(shapely.transform(geom, to_ll))
                    polys = [g for g in getattr(ll, "geoms", [ll])
                             if g.geom_type in ("Polygon", "MultiPolygon")]
                    if polys:
                        parts.setdefault(sid, []).append(shapely.union_all(polys))
    # A fixed precision grid (about 1 cm) keeps GEOS's union robust where
    # pieces from neighbouring tiles meet along a shared edge.
    return {sid: shapely.union_all(geoms, grid_size=1e-7) for sid, geoms in parts.items()}


def build(state: dict, out: Path) -> dict:
    import geopandas as gpd

    sources = {s["source"]: s for s in state["attribution"]["doc"]}
    geoms = footprints(upstream.ensure_coverage(state["coverage"]["checksum"]))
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
    gdf["access_year"] = gdf["access_year"].astype("int32")  # as table:columns declares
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
