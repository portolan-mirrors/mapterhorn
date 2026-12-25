# Mapterhorn terrain tiles (Portolan mirror)

[Open in the data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/mapterhorn/catalog.json) · [Source repository](https://github.com/portolan-mirrors/mapterhorn) · [Report a problem](https://github.com/portolan-mirrors/mapterhorn/issues) · [Hosting repository on Source Cooperative](https://source.coop/portolan-mirrors/mapterhorn)

A [Portolan](https://www.portolan-sdi.org/) catalog of
[Mapterhorn](https://mapterhorn.com) Terrain: open global elevation that
Mapterhorn merges from national lidar surveys and other open elevation models
over the [Copernicus GLO-30](https://source.coop/portolan-mirrors/copernicus-dem)
base, and serves as terrarium-encoded WebP tiles in
[PMTiles](https://docs.protomaps.com/pmtiles/) archives.

This catalog is metadata-first. Every archive is linked in place on
Mapterhorn's download server, `download.mapterhorn.com`; no tile is copied.
The catalog adds STAC metadata, an item index, a decoded elevation overview,
source footprints with their licences, MapLibre styles and documentation.

| Collection | Docs | What it holds |
|---|---|---|
| [terrain](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/mapterhorn/terrain/collection.json) | [README](terrain/README.md) | `planet.pmtiles` (zoom 0 to 12) and one item per high-zoom subpyramid (zoom 13 and finer), the `items.parquet` index, and `elevation-z6.tif`, an elevation GeoTIFF decoded from the planet archive. |
| [coverage](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/mapterhorn/coverage/collection.json) | [README](coverage/README.md) | `sources.parquet`, one footprint per source dataset with its producer and licence, and Mapterhorn's `coverage.pmtiles`. |

## Licence

There is no single licence. Mapterhorn adds none of its own, and each source
keeps its own terms: Creative Commons licences, national open government
licences, public domain works and others. The STAC `license` field is
therefore `other`. [attribution.md](attribution.md) lists every source with
its licence and licence PDF, and Mapterhorn's own list is at
[mapterhorn.com/attribution](https://mapterhorn.com/attribution/). Attribute
the sources you show; Mapterhorn asks for, but does not require, a credit to
the project itself ([FAQ](https://mapterhorn.com/faq)).

## Provenance

- Producer: [Mapterhorn](https://mapterhorn.com), an open-source project
  ([code](https://github.com/mapterhorn/mapterhorn), BSD-3-Clause) that
  builds the tiles from the sources in [attribution.md](attribution.md).
- Host of this catalog: Portolan Mirrors, nissim@radiant.earth. The metadata
  is built by the scripts in the
  [source repository](https://github.com/portolan-mirrors/mapterhorn) from
  Mapterhorn's `download_urls.json`, `attribution.json`, `mirrorstatus.json`
  and `coverage.pmtiles`.
- Checksums: each terrain archive's `file:checksum` is the md5sum Mapterhorn
  publishes in `download_urls.json`, as a multihash; this mirror did not
  download those archives to check them. `coverage.pmtiles` has no published
  checksum, so the sync downloads it (about 340 MB) and records its sha256.
  The derived files carry the sha256 of the bytes this mirror built.
- Updates: a weekly job probes the download server and rebuilds the catalog
  when a new release appears. Each collection's `updated` is the time of the
  last sync, and `mapterhorn:version` names the release.

## Start here

Read the [agent guide](AGENTS.md). It shows how to decode a pixel's
elevation, find the archive for a place, and find the licences that apply to
an area.
