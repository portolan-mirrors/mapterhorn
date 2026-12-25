"""Decode planet.pmtiles at one zoom into an elevation COG.

Reads every tile of Mapterhorn's ``planet.pmtiles`` at ``ZOOM`` (4,096 tiles
at zoom 6, a few hundred MB, read with byte ranges and a few requests at a
time), decodes the terrarium RGB to metres, and writes one Web Mercator
GeoTIFF of 512 x 2^ZOOM pixels a side as a cloud-optimized GeoTIFF:

* int16 metres. Mapterhorn rounds heights to 1 m at zoom 11 and coarser
  (pipelines/README.md, "Vertical Resolution"), so int16 loses nothing;
* -32768 where the archive holds no tile (beyond the data at the poles);
* DEFLATE with the horizontal predictor, 512 px blocks, overviews by
  averaging, and band statistics.

The result is the ``overview`` asset of the terrain collection: the whole
planet as one raster that GDAL, rasterio or xarray can read without decoding
tiles. It is a derived product of this mirror, not something Mapterhorn
publishes.

    python tools/make_overview.py --out work/overview/elevation-z6.tif

Prints the size and sha256 multihash, which tools/build_catalog.py records
in the state (``overview``).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import upstream  # noqa: E402

ZOOM = 6
TILE = 512
NODATA = -32768
HALF = math.pi * 6378137


def decode(webp: bytes):
    import numpy as np
    from PIL import Image

    rgb = np.asarray(Image.open(io.BytesIO(webp)).convert("RGB")).astype(np.float64)
    if rgb.shape != (TILE, TILE, 3):
        raise SystemExit(f"unexpected tile shape {rgb.shape}")
    elev = rgb[..., 0] * 256 + rgb[..., 1] + rgb[..., 2] / 256 - 32768
    return np.round(elev).astype("int16")


def build(out: Path, zoom: int = ZOOM, reader=None) -> dict:
    """Decode every zoom-``zoom`` tile of planet.pmtiles (or of ``reader``, a
    pmtiles Reader, in tests) into an int16 COG at ``out``."""
    import numpy as np
    import rasterio
    from pmtiles.reader import Reader
    from rasterio.shutil import copy as rio_copy
    from rasterio.transform import from_origin

    reader = reader or Reader(upstream._RangeReader(upstream.PLANET))
    header = reader.header()
    if not header["min_zoom"] <= zoom <= header["max_zoom"]:
        raise SystemExit(f"planet.pmtiles holds zoom {header['min_zoom']} to "
                         f"{header['max_zoom']}, not {zoom}")
    n = 2 ** zoom
    size = n * TILE
    res = 2 * HALF / size
    profile = {"driver": "GTiff", "width": size, "height": size, "count": 1,
               "dtype": "int16", "nodata": NODATA, "crs": "EPSG:3857",
               "transform": from_origin(-HALF, HALF, res, res), "tiled": True,
               "blockxsize": TILE, "blockysize": TILE, "compress": "deflate",
               "predictor": 2, "BIGTIFF": "IF_SAFER"}
    tiles = [(x, y) for y in range(n) for x in range(n)]
    missing = 0
    # The scratch raster stays outside catalog/, so a crash never leaves it
    # where the publisher would upload it.
    scratch = ROOT / "work" / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        raw = Path(tmp) / "raw.tif"
        with rasterio.open(raw, "w", **profile) as dst:
            def fetch(xy):
                return xy, reader.get(zoom, *xy)
            with ThreadPoolExecutor(upstream.WORKERS) as pool:
                for done, ((x, y), data) in enumerate(pool.map(fetch, tiles), 1):
                    if data:
                        block = decode(data)
                    else:
                        missing += 1
                        block = np.full((TILE, TILE), NODATA, dtype="int16")
                    dst.write(block, 1, window=((y * TILE, (y + 1) * TILE),
                                                (x * TILE, (x + 1) * TILE)))
                    if done % 512 == 0:
                        print(f"  {done}/{len(tiles)} tiles", flush=True)
        out.unlink(missing_ok=True)
        rio_copy(raw, out, driver="COG", compress="DEFLATE", predictor="2",
                 blocksize=TILE, overview_resampling="average", resampling="average",
                 BIGTIFF="IF_SAFER", STATISTICS="YES")
    with rasterio.open(out) as ds:
        stats = ds.stats(approx=False)[0]
    digest = hashlib.sha256()
    with out.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return {"zoom": zoom, "size": out.stat().st_size, "checksum": "1220" + digest.hexdigest(),
            "width": size, "missing_tiles": missing,
            "statistics": {"minimum": float(stats.min), "maximum": float(stats.max),
                           "mean": round(float(stats.mean), 3),
                           "stddev": round(float(stats.std), 3)}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--zoom", type=int, default=ZOOM)
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    print(json.dumps(build(args.out, args.zoom)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
