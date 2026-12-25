# AGENTS.md: Mapterhorn source coverage

Every claim here is quoted from Mapterhorn's documentation or measured from the
published files. The query below was run against the published catalog; its output is pasted
under it, and `tests/test_doc_queries.py` fails if the two ever differ.

## Files

- `sources.parquet`: `https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet`.
  GeoParquet 1.1, EPSG:4326, one row per source, with a `bbox` covering
  column. Columns are in `table:columns` in `collection.json`.
- `coverage.pmtiles`: `https://download.mapterhorn.com/coverage.pmtiles`,
  Mapterhorn's vector tiles of the same footprints, layer `coverage`,
  attribute `source`.

## Which sources and licences apply to an area

<!-- doc-query: duckdb -->
```sql
INSTALL spatial; LOAD spatial;
SELECT source, resolution_m, license, producer
FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet')
WHERE bbox.xmin <= 7.8 AND bbox.xmax >= 7.5 AND bbox.ymin <= 46.1 AND bbox.ymax >= 45.9
  AND ST_Intersects(geometry, ST_MakeEnvelope(7.5, 45.9, 7.8, 46.1))
ORDER BY resolution_m;
```

Output:

```text
source      | resolution_m | license | producer
swissalti3d | 0.5  | Open Government Data | Federal Office of Topography swisstopo
itaosta     | 2.0  | CC BY 4.0 | Dati estratti dal Modello Digitale del Terreno (DTM) della Regione Autonoma Valle d'Aosta
tinitaly    | 10.0 | Creative Commons Namensnennung 4.0 International (CC BY 4.0) | Istituto Nazionale di Geofisica e Vulcanologia (INGV)
glo30       | 30.0 | COPERNICUS full, free and open license | DLR e.V. 2010-2014, Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA. All rights reserved. Accessed via OpenTopography and AWS Open Data.
```

The finest source wins where sources overlap: Mapterhorn orders sources "such
that higher maxzoom is more important than lower"
([pipelines/README.md](https://github.com/mapterhorn/mapterhorn/blob/main/pipelines/README.md)),
and fills gaps from the next one.

## Join keys

`source` joins to `mapterhorn:sources` on the terrain items, to the `source`
attribute in coverage.pmtiles, and to the `source` field of Mapterhorn's
attribution.json. It is unique in this file.
<!-- claim-check: SELECT source, count(*) FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet') GROUP BY source HAVING count(*) > 1 -->

## Quirks that produce silently wrong answers

- `glo30` (Copernicus GLO-30) covers nearly all land, so it intersects almost
  any area: its footprint spans every longitude and is the largest in the
  file. Every other source sits on top of it.
  <!-- claim-check: INSTALL spatial; LOAD spatial; SELECT source FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet') WHERE source = 'glo30' AND (bbox.xmax - bbox.xmin < 359 OR ST_Area(geometry) < (SELECT max(ST_Area(geometry)) FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet'))) UNION ALL SELECT 'glo30 missing' WHERE NOT EXISTS (SELECT 1 FROM read_parquet('https://data.source.coop/portolan-mirrors/mapterhorn/coverage/sources.parquet') WHERE source = 'glo30') -->
- The footprints are simplified at zoom 6 (about 150 m at the equator). Do
  not clip data to them.
- `license` is free text, written differently for the same licence (for
  example "CC BY 4.0" and "CC-BY-4.0"). Read `license_pdf`, not the string.
- A source added in the latest release can be missing until Mapterhorn
  rebuilds coverage.pmtiles.
- `mapterhorn:source_updated` on the collection is the Last-Modified time of
  `coverage.pmtiles` on the download server, not of the terrain release.
