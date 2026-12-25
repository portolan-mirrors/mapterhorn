#!/usr/bin/env python3
"""tools/make_overview.py decodes terrarium tiles to the right heights, in the
right place, with nodata where a tile is absent.

Builds a zoom-1 overview from four synthetic lossless WebP tiles: +1000.5 m
(rounds to 1000, top left), 0 m (top right), -50 m (bottom left) and an
absent tile (bottom right), then reads the COG back.
"""
import io
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_overview  # noqa: E402

failures = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


def terrarium(height: float) -> bytes:
    v = height + 32768
    r, g, b = int(v // 256), int(v % 256), int(round((v % 1) * 256))
    img = Image.fromarray(np.full((512, 512, 3), (r, g, b), dtype=np.uint8))
    buf = io.BytesIO()
    img.save(buf, format="WEBP", lossless=True)
    return buf.getvalue()


TILES = {(0, 0): terrarium(1000.5), (1, 0): terrarium(0), (0, 1): terrarium(-50)}


class FakeReader:
    def header(self):
        return {"min_zoom": 0, "max_zoom": 1}

    def get(self, z, x, y):
        return TILES.get((x, y))


check(make_overview.decode(terrarium(4468.5))[0, 0] == 4468, "4468.5 m decodes and rounds to 4468")

with tempfile.TemporaryDirectory() as t:
    out = Path(t) / "z1.tif"
    record = make_overview.build(out, zoom=1, reader=FakeReader())
    check(record["missing_tiles"] == 1, "one absent tile counted")
    with rasterio.open(out) as ds:
        check(ds.crs.to_string() == "EPSG:3857", "EPSG:3857")
        check(ds.nodata == -32768, "nodata -32768")
        band = ds.read(1)
        check(band.shape == (1024, 1024), "zoom 1 is 1024 x 1024")
        check(band[10, 10] == 1000, "top-left tile (north-west) is 1000 m")
        check(band[10, 1000] == 0, "top-right tile is 0 m")
        check(band[1000, 10] == -50, "bottom-left tile is -50 m")
        check(band[1000, 1000] == -32768, "the absent tile is nodata")
        nw = list(ds.sample([(-1e7, 1e7)]))[0][0]
        check(nw == 1000, "a north-western point samples the north-western tile")
        check(ds.overviews(1) != [], "the COG has overviews")

if failures:
    raise SystemExit(1)
print("OK: the overview decodes, places and masks tiles correctly")
