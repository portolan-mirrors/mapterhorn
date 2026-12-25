"""Render each collection's thumbnail from its default style, over a basemap.

Needs a running chiitiler (MapLibre GL Native) server, the renderer the
portolan-thumbnails skill uses. Start one from a chiitiler checkout:

    CHIITILER_PORT=13597 CHIITILER_PROCESSES=0 CHIITILER_CACHE_METHOD=none npx tsx src/main.ts

then run:

    python tools/render_thumbnails.py [--port 13597] [collection ...]

Each frame is a 3:2 Web Mercator box from the skill's frame.py. A probe of the
data layers alone is compared with a blank render, and a frame that draws no
data fails. Look at every image before you commit it. The build reads the new
bytes for each thumbnail's file:size and file:checksum.

Thumbnails are not rerendered by the scheduled sync: the archives change
detail, not the picture at these frames.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
BASEMAP = ("https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/"
           "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}")
# collection: (style file, 3:2 bbox from frame.py, why)
FRAMES = {
    "terrain": ("hillshade", "5.381250,44.322392,13.818750,48.208676",
                "the Alps at zoom 7, inside the planet archive's range"),
    "coverage": ("default", "-24.797059,33.254384,44.797059,62.974112",
                 "Europe, where most high-resolution sources are"),
}
SIZE = 768
# The catalog icon: a square hillshade of the Matterhorn massif at about
# zoom 9, from the default style.
ICON = ("terrain", "hillshade", "7.36,45.77,7.96,46.19", 128)
# The zoom range in each archive's header. Without it MapLibre asks for tiles
# past the archive's max zoom and draws nothing.
PMTILES_ZOOMS = {
    "https://download.mapterhorn.com/planet.pmtiles": {"minzoom": 0, "maxzoom": 12},
    "https://download.mapterhorn.com/coverage.pmtiles": {"minzoom": 0, "maxzoom": 14},
}


def with_basemap(style: dict, data: bool = True, basemap: bool = True) -> dict:
    s = copy.deepcopy(style)
    for key in ("terrain", "sky", "center", "zoom", "pitch", "bearing"):
        s.pop(key, None)
    # chiitiler reads a PMTiles archive only as a tiles template, so the
    # style's pmtiles:// url becomes one, with the archive's zoom range.
    for src in s["sources"].values():
        url = src.get("url", "")
        if url.startswith("pmtiles://"):
            del src["url"]
            src["tiles"] = [f"{url}/{{z}}/{{x}}/{{y}}"]
            src.update(PMTILES_ZOOMS[url.removeprefix("pmtiles://")])
    layers = [{"id": "background", "type": "background", "paint": {"background-color": "#ffffff"}}]
    if basemap:
        s["sources"]["basemap"] = {"type": "raster", "tiles": [BASEMAP], "tileSize": 256,
                                   "maxzoom": 16}
        layers.append({"id": "basemap", "type": "raster", "source": "basemap",
                       "paint": {"raster-opacity": 0.8}})
    s["layers"] = layers + (s["layers"] if data else [])
    return s


def render(port: int, style: dict, bbox: str, size: int) -> bytes:
    req = urllib.request.Request(
        f"http://localhost:{port}/clip.png?bbox={bbox}&size={size}",
        data=json.dumps({"style": style}).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        if resp.status != 200:
            raise SystemExit(f"render failed: HTTP {resp.status}")
        return resp.read()


def draws_something(port: int, style: dict, bbox: str) -> bool:
    """The blank gate: the data layers change the image."""
    probe = render(port, with_basemap(style, basemap=False), bbox, 256)
    blank = render(port, with_basemap(style, data=False, basemap=False), bbox, 256)
    return hashlib.sha256(probe).digest() != hashlib.sha256(blank).digest() \
        and len(probe) >= len(blank) * 1.15


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=13597)
    ap.add_argument("collections", nargs="*", default=[*FRAMES, "icon"])
    args = ap.parse_args()
    failed = []
    for cid in args.collections:
        if cid == "icon":
            coll, name, bbox, size = ICON
            out, basemap, why = CATALOG / "_assets" / "icon.png", False, "the catalog icon"
        else:
            name, bbox, why = FRAMES[cid]
            coll, size, out, basemap = cid, SIZE, CATALOG / cid / "thumbnail.png", True
        style = json.loads((CATALOG / coll / "styles" / f"{name}.json").read_text())
        if not draws_something(args.port, style, bbox):
            failed.append(cid)
            print(f"FAIL {cid}: the data layers drew nothing at {bbox}; {out.name} kept")
            continue
        png = render(args.port, with_basemap(style, basemap=basemap), bbox, size)
        out.write_bytes(png)
        print(f"ok   {cid}: {len(png)} bytes, {why}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
