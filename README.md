# Mapterhorn terrain tiles: a Portolan mirror

A git-backed [Portolan](https://www.portolan-sdi.org/) catalog of
[Mapterhorn](https://mapterhorn.com) Terrain, the open global terrain tiles
(terrarium-encoded WebP in PMTiles) that Mapterhorn merges from national lidar
surveys and Copernicus GLO-30.

- Catalog: <https://data.source.coop/portolan-mirrors/mapterhorn/catalog.json>
- On Source Cooperative: <https://source.coop/portolan-mirrors/mapterhorn>
- In the data browser: <https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/mapterhorn/catalog.json>
- Contact: nissim@radiant.earth

The catalog is metadata-first: every PMTiles archive stays on Mapterhorn's
download server and is linked in place. This repository publishes the STAC
metadata, an item index, an elevation GeoTIFF decoded from the planet archive,
source footprints with their licences, MapLibre styles and documentation. The
published landing page is [catalog/README.md](catalog/README.md), and the
guide for agents is [catalog/AGENTS.md](catalog/AGENTS.md).

The data has no single licence: each Mapterhorn source keeps its own. See
[catalog/attribution.md](catalog/attribution.md). The code in this
repository is under the [LICENSE](LICENSE) file.

## How this mirror stays current

[`.github/workflows/sync.yml`](.github/workflows/sync.yml) runs every Monday
at 06:17 UTC, with no agent in the loop:

1. It downloads `sync/state.json`, the state the published catalog was built
   from, and sends five HEAD requests to `download.mapterhorn.com`
   (`download_urls.json`, `attribution.json`, `mirrorstatus.json`,
   `planet.pmtiles`, `coverage.pmtiles`). If every ETag, Last-Modified and
   size is unchanged, it rebuilds and publishes nothing. The upstream probe of
   a quiet week is those five requests; the run still verifies the
   publication (step 4).
2. On a change it reads the three JSON documents and a HEAD of every archive,
   and refuses a release whose archive sizes disagree with
   `download_urls.json` (an upload in progress). It rebuilds the elevation
   overview only when `planet.pmtiles` changed, and the footprints only when
   `coverage.pmtiles` or `attribution.json` changed.
3. It rebuilds the whole tree, runs the gates, publishes the catalog with the
   organization's OIDC role, and uploads the new state last. A failure
   before that point leaves the old state, so the next run retries.
4. A second job commits the tracked files the rebuild changed. A third
   checks that the publication matches `main` and that the documented
   queries run, and opens or closes a "Scheduled sync failed" issue.

Run it by hand from the Actions tab: `force` rebuilds everything, `dry_run`
publishes and commits nothing. Thumbnails and the hand-written docs are not
rebuilt; the "Sync published a change" issue says when to check them.
GitHub turns off a schedule after 60 days with no repository activity, so
re-enable it if Mapterhorn is quiet that long.

## Working on it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt 'rashid>=0.5.2,<0.6.0'
source .venv/bin/activate                      # puts rashid on PATH for the gates
python tools/sync.py                 # probe, and rebuild if anything changed
python tests/run_all.py              # offline gates (needs stac-node-validator)
python tests/test_doc_queries.py     # the documented queries, against the bucket
```

To rebuild only the metadata of the published tree, without the derived
files, run `python tools/build_catalog.py --from-published` and then
`CI_LIGHT=1 python tests/run_all.py`: `CI_LIGHT` exempts the overview and
footprints hrefs, which have no local copy. With the derived files present,
run the gates without it.

See [AGENTS.md](AGENTS.md) for the pipeline and the publishing rules.
