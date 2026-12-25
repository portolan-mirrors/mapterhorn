# Mapterhorn Terrain

[Open in the data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/mapterhorn/terrain/collection.json) · [Source repository](https://github.com/portolan-mirrors/mapterhorn) · [Report a problem](https://github.com/portolan-mirrors/mapterhorn/issues) · [Hosting repository on Source Cooperative](https://source.coop/portolan-mirrors/mapterhorn)

[Mapterhorn](https://mapterhorn.com) Terrain is open elevation for the whole
planet, merged from open digital elevation models: national lidar surveys
where they exist, over the Copernicus GLO-30 base. Mapterhorn reprojects every
source to Web Mercator, merges overlapping sources "with smooth edge blending",
and stores the result as terrarium-encoded lossless WebP tiles of 512 x 512
pixels in PMTiles archives
([pipelines/README.md](https://github.com/mapterhorn/mapterhorn/blob/main/pipelines/README.md)).

This collection links those archives in place on
`https://download.mapterhorn.com/` and copies none of them.

| Asset | What it is |
|---|---|
| `planet` | `planet.pmtiles`, the whole planet at zoom 0 to 12. |
| items | One item per high-zoom subpyramid `6-<x>-<y>.pmtiles`: one zoom-6 Web Mercator tile, from zoom 13 up to the zoom its best source resolves. |
| `items` | `items.parquet`, a stac-geoparquet index of the items, with each archive's zoom range and the sources that cover it. |
| `overview` | `elevation-z6.tif`, an int16 elevation GeoTIFF (metres, about 1.2 km pixels at the equator) that this mirror decoded from every zoom-6 tile of the planet archive. Derived here, not published by Mapterhorn. |
| `attribution`, `manifest` | Mapterhorn's `attribution.json` and `download_urls.json`, linked in place. |
| styles | Hillshade (default) and 3D terrain over `planet.pmtiles`, and a hillshade over Mapterhorn's tile endpoint, which serves every archive as one tileset. |

The release version is `mapterhorn:version` in `collection.json`. The item
count, zoom ranges and dates are in `collection.json` and `items.parquet`.

## Quickstart

Decode a pixel's elevation in Python, find the subpyramid for a place with
DuckDB, or sample the overview with rasterio: the recipes, with their output,
are in [AGENTS.md](AGENTS.md). To cut an area out for offline use, Mapterhorn's
[data access page](https://mapterhorn.com/data-access/) gives this example
for Interlaken, with the [pmtiles CLI](https://github.com/protomaps/go-pmtiles/releases):

```bash
pmtiles extract --bbox=7.74,46.60,7.96,46.75 \
  https://download.mapterhorn.com/planet.pmtiles planet.pmtiles
pmtiles extract --bbox=7.74,46.60,7.96,46.75 \
  https://download.mapterhorn.com/6-33-22.pmtiles 6-33-22.pmtiles
pmtiles merge planet.pmtiles 6-33-22.pmtiles interlaken.pmtiles
```

## Known limitations

- Heights are not on one vertical datum (see below).
- No bathymetry: open-ocean tiles are absent, and sea reads 0 m.
- Detail varies by place. Outside the subpyramids the finest data is zoom 12,
  from whatever source covers the area, often Copernicus GLO-30 at 30 m.
- The archives' PMTiles metadata names no encoding; clients must be told it
  is terrarium.
- Mapterhorn's `coverage.pmtiles`, which gives each item's sources, is built
  separately and can lag a release.

## Encoding and resolution

Terrarium: `elevation_m = R * 256 + G + B / 256 - 32768`. Mapterhorn chose it
"since it has a finer resolution than mapbox encoding", and the archives are
not Mapbox terrain-RGB. Horizontal pixel size halves with each zoom, and
Mapterhorn rounds heights to a vertical step that depends on the zoom. The
table is Mapterhorn's (pipelines/README.md). Pixel sizes are in Web Mercator
metres, which equal ground metres only at the equator: multiply by the cosine
of the latitude.

| Zoom | Pixel size | Vertical step | Archive |
|---|---|---|---|
| 0 | 78.3 km | 1 m | planet |
| 5 | 2.45 km | 1 m | planet |
| 6 | 1.22 km | 1 m | planet |
| 8 | 306 m | 1 m | planet |
| 10 | 76.4 m | 1 m | planet |
| 11 | 38.2 m | 1 m | planet |
| 12 | 19.1 m | 50 cm | planet |
| 13 | 9.55 m | 25 cm | subpyramids |
| 14 | 4.78 m | 12.5 cm | subpyramids |
| 15 | 2.39 m | 6.3 cm | subpyramids |
| 16 | 1.19 m | 3.1 cm | subpyramids |
| 17 | 0.597 m | 1.6 cm | subpyramids |
| 18 | 0.299 m | 7.8 mm | subpyramids |

## Vertical datum

Mapterhorn reprojects each source horizontally and does not convert vertical
datums: its pipeline documentation describes no vertical transformation.
Heights are in each source's own vertical reference. Copernicus GLO-30, the
global base, gives heights relative to the EGM2008 geoid
([Copernicus DEM product handbook](https://dataspace.copernicus.eu/sites/default/files/media/files/2026-10/geo1988-copernicusdem-spe-002_producthandbook_i6.1.pdf)).
National sources use their national height systems; see each source's page
in [attribution.md](../attribution.md). Where two sources meet, Mapterhorn
applies "a gaussian blur along the pixel boundary line", so seams are
smoothed, not corrected.

## Licence

Per source; see [attribution.md](../attribution.md) and
[mapterhorn.com/attribution](https://mapterhorn.com/attribution/). Each item
lists the sources that cover it in `mapterhorn:sources` and links their
licence PDFs.

## Provenance

The catalog is built by
[tools/build_catalog.py](https://github.com/portolan-mirrors/mapterhorn/blob/main/tools/build_catalog.py)
from Mapterhorn's `download_urls.json` (archive names, bounds, zoom ranges,
sizes and md5sums), a HEAD request per archive (ETag and Last-Modified),
`attribution.json`, `mirrorstatus.json` (the `alternate` copies) and
`coverage.pmtiles` (each item's sources). An item's `datetime` is the
archive's Last-Modified time on the download server: when Mapterhorn built
it, not when its sources were surveyed. The overview is built by
[tools/make_overview.py](https://github.com/portolan-mirrors/mapterhorn/blob/main/tools/make_overview.py).
