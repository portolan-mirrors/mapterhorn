# Mapterhorn source coverage

[Open in the data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/mapterhorn/coverage/collection.json) · [Source repository](https://github.com/portolan-mirrors/mapterhorn) · [Report a problem](https://github.com/portolan-mirrors/mapterhorn/issues) · [Hosting repository on Source Cooperative](https://source.coop/portolan-mirrors/mapterhorn)

Which source dataset [Mapterhorn](https://mapterhorn.com) Terrain uses where.
Mapterhorn publishes `coverage.pmtiles`, a vector tileset of source
footprints (layer `coverage`, one attribute, `source`), and draws it on its
[coverage map](https://mapterhorn.com/coverage/). This collection links that
file in place and adds `sources.parquet`, a GeoParquet with one row per
source: its footprint, joined to the source's name, producer, licence,
licence PDF, website and resolution from Mapterhorn's `attribution.json`.

Use it to answer "which licences apply to this area?" before you show or
ship terrain tiles for it.

| Asset | What it is |
|---|---|
| `data` | `sources.parquet`, derived by this mirror. The footprints come from every zoom-6 tile of coverage.pmtiles, merged per source. |
| `coverage-pmtiles` | Mapterhorn's `coverage.pmtiles`, zoom 0 to 14, linked in place. |
| `attribution`, `manifest` | Mapterhorn's `attribution.json` and `download_urls.json`, linked in place. |
| `style-default` | Footprints coloured by the source's resolution class. Copernicus GLO-30, the base under everything, is not drawn. |

The columns are described in `table:columns` in `collection.json`, and the row
count is `table:row_count`.

## Limits

- The footprints carry zoom 6's simplification, about 150 m at the equator.
  They index where a source is used; they are not survey boundaries.
- Mapterhorn builds coverage.pmtiles separately from the terrain archives,
  so a source added in the latest release can be missing from it until
  Mapterhorn rebuilds the file. Such a source has no row here.

## Licence

Per source; see [attribution.md](../attribution.md). The `license` column is
Mapterhorn's free-text name for each source's licence, not an SPDX id.

## Provenance

Built by
[tools/make_coverage.py](https://github.com/portolan-mirrors/mapterhorn/blob/main/tools/make_coverage.py)
from `https://download.mapterhorn.com/coverage.pmtiles` and
`https://download.mapterhorn.com/attribution.json`.
