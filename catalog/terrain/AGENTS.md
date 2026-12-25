# AGENTS.md: Mapterhorn Terrain

Every claim here is quoted from Mapterhorn's documentation or measured from the
published files. The recipes below were run against the published catalog;
their output is pasted under each, and `tests/test_doc_queries.py` fails if a
result ever differs from it. Claims about the data carry a hidden
`claim-check` query that the same test runs.

## Files

- `planet.pmtiles` (asset `planet`): `https://download.mapterhorn.com/planet.pmtiles`,
  zoom 0 to 12, the whole planet.
- Subpyramids (one item each, asset `data`):
  `https://download.mapterhorn.com/6-<x>-<y>.pmtiles`. Each covers the zoom-6
  Web Mercator tile `6/<x>/<y>` from zoom 13 up to its own max zoom
  (`mapterhorn:max_zoom`). Where no subpyramid exists, zoom 12 is the finest
  data.
- `items.parquet`: `https://data.source.coop/portolan-mirrors/mapterhorn/terrain/items.parquet`,
  one row per subpyramid (stac-geoparquet).
  Every subpyramid starts at zoom 13 and stops at 13 to 18.
  <!-- claim-check: SELECT id FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/terrain/items.parquet') WHERE "mapterhorn:min_zoom" <> 13 OR "mapterhorn:max_zoom" NOT BETWEEN 13 AND 18 -->
- `elevation-z6.tif`: `https://data.source.coop/portolan-mirrors/mapterhorn/terrain/elevation-z6.tif`,
  int16 metres in EPSG:3857, nodata -32768, decoded by this mirror from every
  zoom-6 tile of `planet.pmtiles`.

Mapterhorn also serves every archive as one zoom 0 to 18 tileset at
`https://tiles.mapterhorn.com/{z}/{x}/{y}.webp`
([TileJSON](https://tiles.mapterhorn.com/tilejson.json)). For bulk downloads
Mapterhorn's [FAQ](https://mapterhorn.com/faq) recommends "the PMTiles archives
together with for example the pmtiles extract cli tool".

## Decode one pixel's elevation

Tiles are 512 x 512 lossless WebP. Terrarium:
`elevation_m = R * 256 + G + B / 256 - 32768`. This reads the tile that holds
the Matterhorn summit at zoom 12 from `planet.pmtiles` with HTTP range
requests, and decodes one pixel. It needs `pip install pmtiles pillow requests`.

<!-- doc-query: python -->
```python
import io
import math

import requests
from PIL import Image
from pmtiles.reader import Reader

session = requests.Session()


def elevation(url, lat, lon, z):
    def get_bytes(offset, length):
        r = session.get(url, headers={"Range": f"bytes={offset}-{offset + length - 1}"})
        r.raise_for_status()
        return r.content

    n = 2 ** z
    fx = (lon + 180) / 360 * n
    fy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    x, y = int(fx), int(fy)
    tile = Reader(get_bytes).get(z, x, y)
    if tile is None:  # open ocean, or above the archive's max zoom
        raise SystemExit(f"no tile {z}/{x}/{y} in {url}: no stored elevation here")
    img = Image.open(io.BytesIO(tile)).convert("RGB")
    r, g, b = img.getpixel((int((fx - x) * img.width), int((fy - y) * img.height)))
    print(f"tile {z}/{x}/{y} pixel RGB {(r, g, b)}: {r * 256 + g + b / 256 - 32768} m")


BASE = "https://download.mapterhorn.com"
lat, lon = 45.97639, 7.65861  # the Matterhorn summit
elevation(f"{BASE}/planet.pmtiles", lat, lon, 12)  # zoom 12 is planet's max
elevation(f"{BASE}/6-33-22.pmtiles", lat, lon, 17)  # the subpyramid the next query finds
```

Output:

```text
tile 12/2135/1457 pixel RGB (145, 116, 128): 4468.5 m
tile 17/68324/46642 pixel RGB (145, 123, 84): 4475.328125 m
```

The summit is 4,478 m; a zoom-12 pixel is about 13 m across at this latitude,
so the value is the pixel's height, not the peak's. The second line reads the
same point at zoom 17 from the subpyramid the next query names. A subpyramid
holds zooms `mapterhorn:min_zoom` (13) to `mapterhorn:max_zoom`; read zooms 0
to 12 from `planet.pmtiles`.

## Find the subpyramid for a place

<!-- doc-query: duckdb -->
```sql
SELECT id, "mapterhorn:max_zoom" AS max_zoom, "mapterhorn:sources" AS sources,
       assets.data.href AS href
FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/terrain/items.parquet')
WHERE bbox.xmin <= 7.65861 AND bbox.xmax > 7.65861
  AND bbox.ymin < 45.97639 AND bbox.ymax >= 45.97639;
```

Output:

```text
id      | max_zoom | sources | href
6-33-22 | 18 | ['at1', 'at10', 'chzh', 'debayern', 'debw', 'debw025', 'frhd2154b', 'frhd2154d', 'frrgealti1metro', 'frrgealti5metro', 'glo30', 'itaosta', 'itbozen', 'itlombardia', 'itpiemonte', 'ittrentino', 'swissalti3d', 'tinitaly'] | https://download.mapterhorn.com/6-33-22.pmtiles
```

The bounds are half-open like XYZ tiles (west and north edges in, east and
south edges out), so a point on a shared edge matches one archive, the one
the pixel recipe reads.

`mapterhorn:sources` lists the source ids that coverage.pmtiles places in the
archive's zoom-6 tile.
<!-- claim-check: SELECT id, src FROM (SELECT id, unnest("mapterhorn:sources") AS src FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/terrain/items.parquet')) WHERE src NOT IN (SELECT source FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet')) --> Join them to [attribution.md](../attribution.md) or to
`coverage/sources.parquet` for the licences.

## Sample the elevation overview

The overview is an ordinary cloud-optimized GeoTIFF, so GDAL and rasterio read
it over HTTPS without decoding tiles. It needs `pip install rasterio`.

<!-- doc-query: python -->
```python
import rasterio
from rasterio.warp import transform

URL = "https://data.source.coop/portolan-mirrors/mapterhorn/terrain/elevation-z6.tif"
with rasterio.open(URL) as ds:
    xs, ys = transform("EPSG:4326", ds.crs, [7.65861, 86.925], [45.97639, 27.98806])
    print(ds.crs, ds.res, [int(v[0]) for v in ds.sample(zip(xs, ys))])
```

Output:

```text
EPSG:3857 (1222.99245256282, 1222.99245256282) [3819, 8309]
```

The points are the Matterhorn (4,478 m) and Everest (8,849 m). At zoom 6 a
pixel is about 1.2 km across at the equator, and each holds one pixel of the
zoom-6 tile, so peaks come out low. Use the overview for continental analysis or to find where to look.

## In MapLibre

```json
{
  "type": "raster-dem",
  "url": "pmtiles://https://download.mapterhorn.com/planet.pmtiles",
  "encoding": "terrarium",
  "tileSize": 512
}
```

This needs the [pmtiles protocol](https://docs.protomaps.com/pmtiles/maplibre)
registered. The styles in `styles/` use it for hillshade and 3D terrain.

## Quirks that produce silently wrong answers

- Terrarium, not Mapbox terrain-RGB. Decoding with the Mapbox formula
  (`-10000 + (R * 65536 + G * 256 + B) * 0.1`) gives wrong heights with no
  error. The archives' own metadata does not name the encoding (it holds only
  an attribution string), so set it yourself.
- Do not assume one vertical datum. Mapterhorn's pipeline documentation
  describes no vertical transformation, so heights are most likely in each
  source's own datum; Mapterhorn does not say so outright. Copernicus GLO-30,
  the base, is relative to the EGM2008 geoid. See [README.md](README.md).
- Heights are rounded by zoom: to 1 m at zoom 11 and coarser, 50 cm at 12,
  25 cm at 13, and halving per zoom above. The table is in
  [README.md](README.md).
- Pixel sizes are Web Mercator metres. Multiply by the cosine of the latitude
  for ground metres.
- An archive returns no tile above its max zoom, and the pmtiles reader
  returns `None`, not an error. `planet.pmtiles` stops at 12.
- There is no bathymetry. Sea inside a stored tile reads 0 m, and tiles of
  open ocean are absent from the archive: the reader returns `None` for them,
  and the overview holds -32768 (nodata) there. The collection's `elevation`
  render sets `nodata: 0`, so the 0 m sea is transparent. rio-tiler, and so
  titiler, uses a nodata it is given in place of the file's
  (`nodata = nodata if nodata is not None else src_dst.nodata` in
  `rio_tiler/reader.py`), so with this render the absent tiles draw as
  the ramp's low end. In such a client pass `nodata=-32768` instead, which
  leaves the 0 m sea coloured.
- `datetime` on an item is when Mapterhorn wrote the archive, not when its
  sources were surveyed. `mapterhorn:etag` is the archive's ETag on the
  download server at the last sync; a different ETag means Mapterhorn
  replaced the file. `mapterhorn:source_updated` on the collection is the
  latest Last-Modified time across `planet.pmtiles` and every subpyramid.
- `mapterhorn:sources` comes from coverage.pmtiles at zoom 6, which
  Mapterhorn builds separately from the terrain archives. A source added in
  the latest release can be missing from it until Mapterhorn rebuilds that
  file; attribution.md marks each source that no subpyramid lists.
