# AGENTS.md: Mapterhorn terrain tiles

Guidance for agents and scripts using this catalog. Every claim here is quoted
from Mapterhorn's documentation or measured from the published files.

Catalog root: `https://data.source.coop/portolan-mirrors/mapterhorn/catalog.json`.

## What this catalog holds

- [terrain](terrain/AGENTS.md): Mapterhorn Terrain. `planet.pmtiles` covers
  the planet at zoom 0 to 12. High-zoom subpyramids (`6-<x>-<y>.pmtiles`, one
  per zoom-6 Web Mercator tile, zoom 13 and finer) exist only where a source
  holds more detail than zoom 12 can show. Each subpyramid is one item.
  `items.parquet` indexes them. `elevation-z6.tif` is an elevation GeoTIFF
  this mirror decoded from the planet archive.
- [coverage](coverage/AGENTS.md): which source dataset is used where.
  `sources.parquet` has one footprint per source with its licence.

All archives are on `https://download.mapterhorn.com/`. This catalog links
them and copies nothing.

## The encoding, in one line

Tiles are 512 x 512 lossless WebP, terrarium-encoded:
`elevation_m = R * 256 + G + B / 256 - 32768`. This is not Mapbox
terrain-RGB. In MapLibre set `"encoding": "terrarium"` and `"tileSize": 512`
on the `raster-dem` source. The terrain guide has a decoding script.

## Licences

The licence is per source (`license: other`). Before you show or ship tiles
for an area, find the sources there: query `coverage/sources.parquet` (see
the coverage guide), or read `mapterhorn:sources` on the terrain items, then
read [attribution.md](attribution.md). Mapterhorn's FAQ says it adds no
licence of its own.

## Quirks that produce silently wrong answers

- Do not assume one vertical datum. Mapterhorn reprojects horizontally to
  Web Mercator and its pipeline documentation describes no vertical
  transformation, so heights are most likely in each source's own datum;
  Mapterhorn does not say so outright. See the terrain guide.
- Vertical precision depends on zoom. Mapterhorn rounds heights to 1 m at
  zoom 11 and coarser, and to finer steps above that. See the terrain guide's
  table.
- `planet.pmtiles` stops at zoom 12. A tile request past an archive's max
  zoom returns nothing, not an error. Read higher zooms from the subpyramid
  the terrain index names.

## Structure

Structural links are relative. The root has an absolute `self` link. The
terrain items sit in two levels of folders, grouped by their zoom-2 and
zoom-4 parent tiles. The folders only group: query `items.parquet` instead of
walking them.
