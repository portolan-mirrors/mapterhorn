<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

## This Repository

The git-backed Portolan mirror of [Mapterhorn](https://mapterhorn.com) Terrain,
published to Source Cooperative at
`https://data.source.coop/portolan-mirrors/mapterhorn/`. The PMTiles archives
stay on `https://download.mapterhorn.com/`; this repository builds and
publishes the metadata, the item index, two derived files (the elevation
overview and the source footprints), styles and docs.

### The pipeline

- `tools/upstream.py` reads Mapterhorn's download server: the cheap probe
  (five HEAD requests) and the full state.
- `tools/sync.py` decides whether anything changed, rebuilds what did, and
  writes `work/state/state.json`.
- `tools/make_overview.py` decodes `planet.pmtiles` at zoom 6 into
  `catalog/terrain/elevation-z6.tif`. `tools/make_coverage.py` turns
  `coverage.pmtiles` into `catalog/coverage/sources.parquet`.
- `tools/build_catalog.py` turns a state into the tree. Edit the generator,
  never its output: `catalog/catalog.json`, `catalog/attribution.md`, both
  `collection.json` files, the two coverage styles and the
  `generated:facts` block of each collection README are generated and
  tracked; the items, the subcatalogs and `items.parquet` are
  generated and git-ignored.
- Hand-written and tracked: every other README.md and AGENTS.md, the terrain
  styles, and the thumbnails (`tools/render_thumbnails.py`, which needs a
  chiitiler server).

### Publishing

Publish on merge: `.github/workflows/publish.yml` rebuilds the tree from the
published state and runs `tools/publish.py --confirm` with the org's OIDC role.
The weekly `.github/workflows/sync.yml` publishes a new release, then
`tools/publish_state.py` uploads the state last, and a second job commits the
tracked files. Both share the `catalog-write` concurrency group. This catalog
uses `tools/publish.py`, never `portolan push`.

Locally, with source-coop CLI credentials:

```bash
eval "$(~/.cargo/bin/source-coop creds --format env)"
python tools/publish.py --via-proxy --confirm \
  && python tools/publish_state.py --via-proxy --confirm
```

The state goes up only after the catalog published without a failure: a
state ahead of the catalog makes the next sync see no change and skip the
retry.

### State

`sync/state.json` in the bucket is the state the published catalog was built
from. `python tools/build_catalog.py --from-published` rebuilds the tree from
it; CI fails when that rebuild changes a tracked file.

### The publish boundary

`catalog/` is the published catalog. Everything in it is published, and
nothing outside it ever is.

### Data never enters git

Never commit a GeoParquet, COG or PMTiles file.

### The conformance allow-list

`ACCEPTED` in `tests/test_conformance.py` ships empty. Never add an entry
without a matching row in `docs/conformance.md` giving the rule, where it
fires, why it is accepted, and the issue tracking its removal.

### Published agent guides

Every claim in a `catalog/**/AGENTS.md` is either quoted from a source or
measured from the data. The queries in them run in
`tests/test_doc_queries.py`; paste each query's real output under it.
