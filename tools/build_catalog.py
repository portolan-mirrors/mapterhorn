"""Build the catalog tree from one upstream state.

The state (``work/state/state.json``) is what tools/sync.py read from
Mapterhorn's download server (the release manifest, the attribution list,
the mirror status, a HEAD of every archive, the sources in coverage.pmtiles
per subpyramid) plus the size, checksum and statistics of the two files this
mirror derives (``overview`` and ``footprints``). The build reads nothing else
from the network, except ``--from-published``, which first downloads the
state the published catalog was built from. The same state always gives the
same tree.

Written by the build and tracked in git:

* ``catalog/catalog.json``, ``catalog/attribution.md``;
* ``catalog/{terrain,coverage}/collection.json``;
* ``catalog/coverage/styles/default.json`` and ``licence.json`` (their
  colours follow the sources);
* the block between ``<!-- generated:facts -->`` markers in
  ``catalog/terrain/README.md`` and ``catalog/coverage/README.md``.

Written by the build, published, and git-ignored:

* ``catalog/terrain/<z2>/<z4>/<id>/<id>.json``, one item per subpyramid, and
  the two levels of subcatalogs (each with a README.md and an AGENTS.md);
* ``catalog/terrain/items.parquet``, the stac-geoparquet index of the items.

Hand-written and tracked: the other README.md and AGENTS.md files, the
terrain styles and the thumbnails.

Built by tools/sync.py and git-ignored, uploaded beside the tree:
``catalog/terrain/elevation-z6.tif`` (tools/make_overview.py) and
``catalog/coverage/sources.parquet`` (tools/make_coverage.py).

    python tools/build_catalog.py                    # from work/state/state.json
    python tools/build_catalog.py --from-published   # CI: the published state
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import upstream  # noqa: E402

CATALOG = ROOT / "catalog"
STATE_DIR = ROOT / "work" / "state"
STATE = STATE_DIR / "state.json"
PUBLIC = "https://data.source.coop/portolan-mirrors/mapterhorn"
HUMAN = "https://source.coop/portolan-mirrors/mapterhorn"
REPO = "https://github.com/portolan-mirrors/mapterhorn"
CONTACT = "nissim@radiant.earth"
PMTILES = "application/vnd.pmtiles"
STYLE = "application/vnd.mapbox.style+json"
COG = "image/tiff; application=geotiff; profile=cloud-optimized"
PARQUET = "application/vnd.apache.parquet"
TILEJSON = "https://tiles.mapterhorn.com/tilejson.json"
ATTRIBUTION_PAGE = "https://mapterhorn.com/attribution/"
DATA_ACCESS = "https://mapterhorn.com/data-access/"
COVERAGE_PAGE = "https://mapterhorn.com/coverage/"
OVERVIEW_FILE = "elevation-z6.tif"
FOOTPRINTS_FILE = "sources.parquet"
GROUP_ZOOMS = (2, 4)
# Web Mercator: the equator's length in metres, and Mapterhorn's tile size.
EQUATOR_M = 2 * math.pi * 6378137
TILE_PX = 512
ROOT_TITLE = "Mapterhorn terrain tiles"
TERRAIN_TITLE = "Mapterhorn Terrain"

EXT = {
    "portolan": "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "raster": "https://stac-extensions.github.io/raster/v2.0.0/schema.json",
    "alternate": "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json",
    "web-map-links": "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json",
    "item-assets": "https://stac-extensions.github.io/item-assets/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
    "table": "https://stac-extensions.github.io/table/v1.2.0/schema.json",
    "render": "https://stac-extensions.github.io/render/v2.0.0/schema.json",
}

# How portolan-browser colours the int16 overview. The sea is stored as 0 m
# inside stored tiles (about a third of the valid pixels), so 0 is the
# render's nodata and the basemap shows through; land at exactly 0 m is lost
# with it. The browser also keeps the file's own nodata (-32768, the open
# ocean where planet.pmtiles has no tile) transparent. titiler replaces the
# file nodata with the render's, so a titiler client gets the absent tiles as
# the ramp's low end; it should pass nodata=-32768 itself (0 m sea is then
# coloured). The range's low end sits a quarter of the ramp below 1 m
# (lo = -(0.25/0.75) * hi), so 1 m is teal rather than viridis's near-black
# purple and land below sea level (to -432 m) is darker; heights above
# 3,000 m (the ice domes, Tibet, the Andes) share its top colour.
OVERVIEW_RENDER_MAX = 3000
OVERVIEW_RENDER_MIN = -OVERVIEW_RENDER_MAX / 3

HOST = {
    "name": "Portolan Mirrors",
    "roles": ["host"],
    "url": HUMAN,
    "email": CONTACT,
    "description": "Maintains this mirror's STAC metadata, item index, derived overview and "
                   "footprints, styles and documentation. The PMTiles archives stay on "
                   "Mapterhorn's download server.",
}
MAPTERHORN = {
    "name": "Mapterhorn",
    "roles": ["producer", "processor"],
    "url": "https://mapterhorn.com",
    "description": "Open-source project that merges open digital elevation models into terrain "
                   "tiles, reprojects them to Web Mercator and bundles them as PMTiles. Each "
                   "source dataset keeps its own producer and licence; see attribution.md.",
}
CONTACTS = [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors",
             "roles": ["maintainer"], "emails": [{"value": CONTACT}]}]


def nav(rel_json: str) -> list[dict]:
    """The four navigation links every catalog, subcatalog and collection carries."""
    host_path = f"{PUBLIC}/{rel_json}".removeprefix("https://")
    return [
        link("alternate", f"https://browser.portolan-sdi.org/#/external/{host_path}",
             "text/html", "Open in the data browser"),
        link("vcs", REPO, "text/html", "Source repository"),
        link("issues", f"{REPO}/issues", "text/html", "Report a problem"),
        link("about", HUMAN, "text/html", "Hosting repository on Source Cooperative"),
    ]


def nav_line(rel_json: str) -> str:
    """The navigation links as one Markdown line, for a README under its title."""
    return " · ".join(f"[{lk['title']}]({lk['href']})" for lk in nav(rel_json))


def md(path: str, rel: str, title: str) -> dict:
    return {"rel": rel, "href": path, "type": "text/markdown", "title": title}


def link(rel: str, href: str, type_: str, title: str, **extra) -> dict:
    return {"rel": rel, "href": href, "type": type_, "title": title, **extra}


def sha256_file(path: Path) -> str:
    return "1220" + hashlib.sha256(path.read_bytes()).hexdigest()


def md5_multihash(hexdigest: str) -> str:
    """md5 as a multihash: code 0xd5 (varint d501), length 16 (10)."""
    if len(hexdigest) != 32 or any(c not in "0123456789abcdef" for c in hexdigest):
        raise SystemExit(f"not an md5 hex digest: {hexdigest!r}")
    return "d50110" + hexdigest


def pixel_size_m(z: int) -> float:
    """Nominal Web Mercator pixel size at zoom z (at the equator)."""
    return EQUATOR_M / (TILE_PX * 2 ** z)


def tile_bbox(z: int, x: int, y: int) -> list[float]:
    def lat(t):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * t / 2 ** z))))
    return [x / 2 ** z * 360 - 180, lat(y + 1), (x + 1) / 2 ** z * 360 - 180, lat(y)]


def write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


class State:
    def __init__(self, doc: dict):
        problems = state_problems(doc)
        if problems:
            raise SystemExit("the state is unusable: " + "; ".join(problems))
        self.doc = doc
        self.fetched = doc["fetched"]
        self.version = doc["manifest"]["doc"]["version"]
        self.archives = {i["name"]: i for i in doc["manifest"]["doc"]["items"]}
        self.heads = doc["heads"]
        self.sources = {s["source"]: s for s in doc["attribution"]["doc"]}
        mirrors = doc["mirrors"]["doc"]
        self.mirror_bases = {name: m["base_url"] for name, m in mirrors.get("mirrors", {}).items()}
        self.mirrored = mirrors.get("items", {})
        self.coverage = doc["coverage"]["sources"]
        self.overview = doc["overview"]
        self.footprints = doc["footprints"]

    def alternates(self, name: str) -> dict:
        """Mirror copies the mirror status lists for one archive."""
        out = {}
        for mirror in sorted(self.mirrored.get(name, [])):
            base = self.mirror_bases.get(mirror)
            if base:
                key = "-".join("".join(c if c.isalnum() else " " for c in mirror.lower()).split())
                out[key] = {"href": urllib.parse.urljoin(base, name),
                            "title": f"Copy on the {mirror} mirror listed by Mapterhorn"}
        return out


DERIVED = ("overview", "footprints")


def state_problems(doc: object, derived: bool = True) -> list[str]:
    """Why a state cannot be built from, or [] when it can.

    ``derived=False`` skips every check of the derived-file records, for a
    forced sync that rebuilds both files and replaces those records.
    """
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    out = []
    if doc.get("schema") != upstream.STATE_SCHEMA:
        out.append(f"schema {doc.get('schema')!r} is not {upstream.STATE_SCHEMA}")
    for key in ("fetched", "signals", "manifest", "attribution", "mirrors", "coverage", "heads",
                *(DERIVED if derived else ())):
        if key not in doc:
            out.append(f"no {key!r}")
    if out:
        return out
    items = (doc["manifest"].get("doc") or {}).get("items") or []
    names = {i.get("name") for i in items}
    if "planet.pmtiles" not in names:
        out.append("the manifest lists no planet.pmtiles")
    if names != set(doc["heads"]):
        out.append("the HEAD results do not cover exactly the manifest's archives")
    subs = {f"{t[0]}-{t[1]}-{t[2]}" for t in map(upstream.subpyramid_tile, names) if t}
    if len(subs) != len(names) - 1:
        out.append("the manifest lists an archive that is neither planet nor a 6-x-y subpyramid")
    if subs != set(doc["coverage"].get("sources", {})):
        out.append("the coverage sources do not cover exactly the subpyramids")
    if not doc["attribution"].get("doc"):
        out.append("the attribution list is empty")
    if not derived:
        return out
    for key in DERIVED:
        if not all(doc[key].get(k) for k in ("size", "checksum", "s3_etag",
                                             "planet_etag" if key == "overview"
                                             else "coverage_etag")):
            out.append(f"{key} lacks its size, checksum, S3 ETag or upstream ETag")
    if doc["overview"].get("planet_etag") != doc["signals"]["planet"]["etag"]:
        out.append("the overview was built from another planet.pmtiles than the state describes")
    if doc["footprints"].get("coverage_etag") != doc["signals"]["coverage"]["etag"]:
        out.append("the footprints were built from another coverage.pmtiles")
    return out


def load_state(from_published: bool) -> State:
    if from_published:
        download_published()
    if not STATE.exists():
        raise SystemExit(f"no state at {STATE}; run tools/sync.py or pass --from-published")
    return State(json.loads(STATE.read_text()))


def download_published(missing_ok: bool = False, rebuild: bool = False) -> dict | None:
    """Replace the local state with the one the published catalog was built from.

    Checked in memory first, so a bad download leaves the local state alone.
    Returns the state, or None (and removes the local state) when nothing is
    published yet and ``missing_ok`` is set. With ``rebuild`` (a forced sync,
    which rebuilds both derived files) the derived-file records are not
    checked, so a state from an older generator can be replaced, and the
    local state is left alone: the sync writes its new state only once the
    build succeeds.
    """
    try:
        body = urllib.request.urlopen(f"{PUBLIC}/sync/state.json", timeout=120).read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and missing_ok:
            if not rebuild:
                STATE.unlink(missing_ok=True)
            return None
        raise
    doc = json.loads(body.decode("utf-8"))
    problems = state_problems(doc, derived=not rebuild)
    if problems:
        raise SystemExit("the published sync/state.json is unusable: " + "; ".join(problems))
    if not rebuild:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_bytes(body)
    return doc


# --- shared pieces ----------------------------------------------------------

def licence_links(prefix: str) -> list[dict]:
    return [
        link("license", ATTRIBUTION_PAGE, "text/html",
             "Mapterhorn attribution: every source dataset and its licence"),
        link("license", f"{prefix}attribution.md", "text/markdown",
             "Per-source licence table in this catalog"),
    ]


def thumbnail(cdir: Path, what: str) -> dict:
    path = cdir / "thumbnail.png"
    if not path.exists():
        raise SystemExit(f"{path} is missing; run tools/render_thumbnails.py")
    return {"href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
            "title": "Thumbnail", "description": what,
            "file:size": path.stat().st_size, "file:checksum": sha256_file(path)}


def styles(cdir: Path, entries: dict[str, tuple[str, str]], default: str) -> dict:
    out = {}
    for key, (title, description) in entries.items():
        path = cdir / "styles" / f"{key}.json"
        if not path.exists():
            raise SystemExit(f"{path} is missing")
        json.loads(path.read_text())
        out[f"style-{key}"] = {
            "href": f"./styles/{key}.json", "type": STYLE,
            "roles": ["style", "default"] if key == default else ["style"],
            "title": title, "description": description,
            "file:size": path.stat().st_size, "file:checksum": sha256_file(path)}
    return out


def metadata_assets(state: State) -> dict:
    d = state.doc
    return {
        "attribution": {
            "href": upstream.ATTRIBUTION, "type": "application/json", "roles": ["metadata"],
            "title": "attribution.json (Mapterhorn)",
            "description": "Mapterhorn's list of source datasets: id, name, producer, licence, "
                           "licence PDF, resolution and source tarball. Linked in place.",
            "file:size": d["signals"]["attribution"]["size"],
            "file:checksum": d["attribution"]["checksum"]},
        "manifest": {
            "href": upstream.MANIFEST, "type": "application/json", "roles": ["metadata"],
            "title": "download_urls.json (Mapterhorn)",
            "description": "Mapterhorn's list of the release's PMTiles archives with version, "
                           "size, md5sum, bounds and zoom range. Linked in place.",
            "file:size": d["signals"]["manifest"]["size"],
            "file:checksum": d["manifest"]["checksum"]},
    }


def base_collection(cid: str, title: str, description: str, keywords: list[str],
                    bbox: list[float], interval: list, extensions: list[str]) -> dict:
    return {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [EXT[e] for e in extensions],
        "id": cid,
        "title": title,
        "description": description,
        "keywords": keywords,
        "license": "other",
        "providers": [MAPTERHORN, HOST],
        "contacts": CONTACTS,
        "extent": {"spatial": {"bbox": [bbox]}, "temporal": {"interval": [interval]}},
    }


def collection_links(cid: str, via: str, via_title: str) -> list[dict]:
    return [
        link("root", "../catalog.json", "application/json", ROOT_TITLE),
        link("parent", "../catalog.json", "application/json", ROOT_TITLE),
        md("./README.md", "describedby", "Collection README"),
        md("./AGENTS.md", "agents", "Collection agent guide"),
        *licence_links("../"),
        link("via", via, "text/html", via_title),
        *nav(f"{cid}/collection.json"),
    ]


def absolute_links(item: dict, rel_path: str) -> dict:
    """A copy of ``item`` for items.parquet with every link absolute, plus self."""
    base = f"{PUBLIC}/{rel_path}"
    row = dict(item)
    row["links"] = [{"rel": "self", "href": base, "type": "application/geo+json"}] + [
        dict(lk, href=urllib.parse.urljoin(base, lk["href"])) for lk in item["links"]]
    return row


# --- terrain: items -------------------------------------------------------------

def parent_at(z6: tuple[int, int, int], z: int) -> tuple[int, int, int]:
    _, x, y = z6
    shift = upstream.SUBPYRAMID_ZOOM - z
    return z, x >> shift, y >> shift


def tname(t: tuple[int, int, int]) -> str:
    return f"{t[0]}-{t[1]}-{t[2]}"


def archive_asset(state: State, name: str, description: str) -> dict:
    a = state.archives[name]
    asset = {
        "href": a["url"], "type": PMTILES, "roles": ["data", "source"],
        "title": f"{name}: terrarium-encoded WebP terrain tiles, zoom {a['min_zoom']} "
                 f"to {a['max_zoom']}",
        "description": description,
        "file:size": a["size"], "file:checksum": md5_multihash(a["md5sum"]),
    }
    alts = state.alternates(name)
    if alts:
        asset["alternate"] = alts
    return asset


def item_for(state: State, name: str) -> dict:
    a = state.archives[name]
    h = state.heads[name]
    tid = tname(upstream.subpyramid_tile(name))
    bbox = [a["min_lon"], a["min_lat"], a["max_lon"], a["max_lat"]]
    lat_mid = (bbox[1] + bbox[3]) / 2
    srcs = state.coverage[tid]
    licences = [
        link("license", s["license_pdf"], "text/html",
             f"{sid}: {s['license']} ({s['producer']})")
        for sid in srcs if (s := state.sources.get(sid))
    ]
    w, s_, e, n = bbox
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [EXT["file"], EXT["proj"], EXT["alternate"]],
        "id": tid,
        "collection": "terrain",
        "bbox": bbox,
        "geometry": {"type": "Polygon",
                     "coordinates": [[[w, s_], [e, s_], [e, n], [w, n], [w, s_]]]},
        "properties": {
            "title": f"Subpyramid {tid} (zoom {a['min_zoom']} to {a['max_zoom']})",
            "datetime": h["last_modified"],
            "updated": state.fetched,
            "license": "other",
            "proj:code": "EPSG:3857",
            "gsd": round(pixel_size_m(a["max_zoom"]) * math.cos(math.radians(lat_mid)), 3),
            "mapterhorn:encoding": "terrarium",
            "mapterhorn:min_zoom": a["min_zoom"],
            "mapterhorn:max_zoom": a["max_zoom"],
            "mapterhorn:sources": srcs,
            "mapterhorn:etag": h["etag"],
        },
        "assets": {"data": archive_asset(
            state, name,
            f"Mapterhorn's subpyramid for the zoom-6 Web Mercator tile {tid}: 512 px lossless "
            "WebP tiles, terrarium-encoded, linked in place on the download server.")},
        "links": licences + [link("license", ATTRIBUTION_PAGE, "text/html",
                                  "Mapterhorn attribution: every source dataset and its licence")],
    }


def group_title(t: tuple[int, int, int], count: int) -> str:
    w, s, e, n = tile_bbox(*t)
    return (f"Zoom-{t[0]} tile {tname(t)} ({w:g} to {e:g} lon, {s:.2f} to {n:.2f} lat; "
            f"{count} subpyramid{'s' if count != 1 else ''})")


def group_docs(gdir: Path, title: str, depth: int, rel_json: str) -> None:
    """The README.md and AGENTS.md every subcatalog folder carries.

    ``depth`` counts the folders between this one and the terrain collection:
    1 for a zoom-2 group, 2 for a zoom-4 group.
    """
    up = "../" * depth
    gdir.mkdir(parents=True, exist_ok=True)
    (gdir / "README.md").write_text(
        f"# {title}\n\n{nav_line(rel_json)}\n\n"
        "A folder that groups Mapterhorn Terrain subpyramids by the Web Mercator tile they "
        "fall in. It holds no data of its own. See the "
        f"[terrain collection]({up}README.md) and its licence table, "
        f"[attribution.md]({up}../attribution.md). Agents: read [AGENTS.md](AGENTS.md).\n")
    (gdir / "AGENTS.md").write_text(
        f"# {title}\n\n"
        "This folder only groups items. Do not walk the folders to find an archive: query "
        f"the collection's [items.parquet]({PUBLIC}/terrain/items.parquet) instead, as the "
        f"[terrain agent guide]({up}AGENTS.md) shows.\n")


def subcatalog(t, depth: int, children: list[dict], count: int, rel_json: str,
               updated: str) -> dict:
    up = "../" * depth
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [EXT["portolan"]],
        "id": f"terrain-{tname(t)}",
        "updated": updated,
        "title": group_title(t, count),
        "description": f"Mapterhorn Terrain subpyramids inside the zoom-{t[0]} Web Mercator "
                       f"tile {tname(t)}. This folder only groups items; query the "
                       "collection's items.parquet instead of walking it.",
        "links": [
            link("root", f"{up}../catalog.json", "application/json", ROOT_TITLE),
            link("parent", "../collection.json" if depth == 1 else "../catalog.json",
                 "application/json", TERRAIN_TITLE if depth == 1 else "Parent group"),
            md("./README.md", "describedby", "Group README"),
            md("./AGENTS.md", "agents", "Group agent guide"),
            *nav(rel_json),
            *children,
        ],
    }


def write_items(state: State, cdir: Path) -> tuple[list[str], list[tuple[int, int, int]]]:
    import rustac

    for old in cdir.glob("[0-9]-*-*"):
        shutil.rmtree(old)
    (cdir / "items.parquet").unlink(missing_ok=True)
    names = sorted((n for n in state.archives if n != "planet.pmtiles"),
                   key=lambda n: upstream.subpyramid_tile(n))
    tiles = {n: upstream.subpyramid_tile(n) for n in names}
    z2s = sorted({parent_at(t, GROUP_ZOOMS[0]) for t in tiles.values()})
    rows = []
    for g2 in z2s:
        in2 = [n for n in names if parent_at(tiles[n], GROUP_ZOOMS[0]) == g2]
        kids2 = []
        for g4 in sorted({parent_at(tiles[n], GROUP_ZOOMS[1]) for n in in2}):
            in4 = [n for n in in2 if parent_at(tiles[n], GROUP_ZOOMS[1]) == g4]
            kids4 = []
            for n in in4:
                item = item_for(state, n)
                iid = item["id"]
                item["links"] = [
                    link("root", "../../../../catalog.json", "application/json", ROOT_TITLE),
                    link("parent", "../catalog.json", "application/json", "Parent group"),
                    link("collection", "../../../collection.json", "application/json",
                         TERRAIN_TITLE),
                    *item["links"],
                ]
                rel = f"terrain/{tname(g2)}/{tname(g4)}/{iid}/{iid}.json"
                write(CATALOG / rel, item)
                rows.append(absolute_links(item, rel))
                kids4.append(link("item", f"./{iid}/{iid}.json", "application/geo+json",
                                  item["properties"]["title"]))
            gdir = cdir / tname(g2) / tname(g4)
            group_docs(gdir, group_title(g4, len(in4)), 2,
                       f"terrain/{tname(g2)}/{tname(g4)}/catalog.json")
            write(gdir / "catalog.json", subcatalog(g4, 2, kids4, len(in4),
                                                f"terrain/{tname(g2)}/{tname(g4)}/catalog.json",
                                                state.fetched))
            kids2.append(link("child", f"./{tname(g4)}/catalog.json", "application/json",
                              group_title(g4, len(in4))))
        group_docs(cdir / tname(g2), group_title(g2, len(in2)), 1,
                   f"terrain/{tname(g2)}/catalog.json")
        write(cdir / tname(g2) / "catalog.json",
              subcatalog(g2, 1, kids2, len(in2), f"terrain/{tname(g2)}/catalog.json",
                         state.fetched))
    rustac.write_sync(str(cdir / "items.parquet"), rows)
    return names, z2s


# --- terrain: collection ----------------------------------------------------------

def overview_asset(state: State) -> dict:
    o = state.overview
    res = pixel_size_m(o["zoom"])
    return {
        "href": f"./{OVERVIEW_FILE}", "type": COG, "roles": ["data", "overview"],
        "title": f"Elevation overview, zoom {o['zoom']} (about {res:.0f} m, int16 metres)",
        "description": (
            f"Derived by this mirror, not by Mapterhorn: every zoom-{o['zoom']} tile of "
            "planet.pmtiles decoded from terrarium RGB to metres and written as one Web "
            f"Mercator cloud-optimized GeoTIFF of {o['width']} x {o['width']} pixels "
            f"({res:.1f} m at the equator), with overviews. Use it for analysis at that "
            "resolution or to find where to look; read the PMTiles for detail."),
        "datetime": state.heads["planet.pmtiles"]["last_modified"],
        "file:size": o["size"], "file:checksum": o["checksum"],
        "proj:code": "EPSG:3857",
        "proj:shape": [o["width"], o["width"]],
        "proj:bbox": [-EQUATOR_M / 2, -EQUATOR_M / 2, EQUATOR_M / 2, EQUATOR_M / 2],
        "bands": [{
            "name": "elevation", "data_type": "int16", "nodata": -32768, "unit": "m",
            "raster:spatial_resolution": round(res, 3),
            "statistics": o["statistics"],
            "description": "Height in metres, rounded to 1 m as Mapterhorn stores it at "
                           "this zoom. Mapterhorn describes no vertical transformation, so "
                           "heights are most likely in each source's own vertical datum "
                           "(unverified)."}],
    }


def terrain(state: State) -> dict:
    cdir = CATALOG / "terrain"
    names, z2s = write_items(state, cdir)
    a = state.archives["planet.pmtiles"]
    lms = sorted([state.heads[n]["last_modified"] for n in names]
                 + [state.heads["planet.pmtiles"]["last_modified"]])
    zmax = max(state.archives[n]["max_zoom"] for n in names)
    bbox = [a["min_lon"], a["min_lat"], a["max_lon"], a["max_lat"]]
    coll = base_collection(
        "terrain",
        f"{TERRAIN_TITLE} {state.version}",
        f"[Mapterhorn](https://mapterhorn.com) Terrain {state.version}: open elevation merged "
        f"from {len(state.sources)} datasets, national lidar surveys over the Copernicus "
        "GLO-30 base, as terrarium-encoded lossless WebP tiles of 512 x 512 pixels in Web "
        f"Mercator. `planet.pmtiles` holds zoom {a['min_zoom']} to {a['max_zoom']} for the "
        f"whole planet. {len(names)} subpyramids, one item each, hold zoom 13 up to {zmax} "
        "(about "
        f"{pixel_size_m(zmax):.2f} m pixels at the equator) where a source that fine exists. "
        "Every archive is linked in place on Mapterhorn's download server; nothing is "
        "copied. `items.parquet` indexes the subpyramids with the sources that cover each, "
        f"and `{OVERVIEW_FILE}` is an elevation GeoTIFF this mirror decoded from the planet "
        "archive. The licence is per source: see [attribution.md](../attribution.md). Read "
        "the [agent guide](AGENTS.md) for how to decode a pixel's elevation.",
        ["terrain", "elevation", "DEM", "DTM", "lidar", "terrain-RGB", "terrarium",
         "PMTiles", "hillshade", "global", "Mapterhorn"],
        bbox, [lms[0], lms[-1]],
        ["portolan", "file", "proj", "raster", "alternate", "item-assets", "web-map-links",
         "contacts", "render"])
    coll["renders"] = {"elevation": {
        "title": f"Elevation, viridis, up to {OVERVIEW_RENDER_MAX:,} m (0 m transparent)",
        "assets": ["overview"],
        "rescale": [[OVERVIEW_RENDER_MIN, OVERVIEW_RENDER_MAX]],
        "colormap_name": "viridis",
        "nodata": 0,
    }}
    coll["updated"] = state.fetched
    coll["mapterhorn:version"] = state.version
    coll["mapterhorn:source_updated"] = lms[-1]
    coll["summaries"] = {
        "mapterhorn:max_zoom": sorted({state.archives[n]["max_zoom"] for n in names}),
        "mapterhorn:min_zoom": sorted({state.archives[n]["min_zoom"] for n in names}),
        "mapterhorn:encoding": ["terrarium"],
        "proj:code": ["EPSG:3857"],
    }
    coll["item_assets"] = {"data": {
        "type": PMTILES, "roles": ["data", "source"],
        "title": "Subpyramid archive",
        "description": "Terrarium-encoded WebP tiles from zoom 13, linked in place."}}
    pq = cdir / "items.parquet"
    planet = archive_asset(
        state, "planet.pmtiles",
        f"The whole planet at zoom {a['min_zoom']} to {a['max_zoom']}: 512 px lossless WebP "
        "tiles, terrarium-encoded, linked in place on Mapterhorn's download server.")
    planet.update({"proj:code": "EPSG:3857", "mapterhorn:encoding": "terrarium",
                   "mapterhorn:min_zoom": a["min_zoom"], "mapterhorn:max_zoom": a["max_zoom"]})
    coll["assets"] = {
        "planet": planet,
        "overview": overview_asset(state),
        "items": {"href": "./items.parquet", "type": PARQUET, "roles": ["collection-mirror"],
                  "title": "Item index (stac-geoparquet)",
                  "description": "One row per subpyramid item: bbox, geometry, zoom range, "
                                 "sources and the archive asset.",
                  "file:size": pq.stat().st_size, "file:checksum": sha256_file(pq)},
        **metadata_assets(state),
        "thumbnail": thumbnail(cdir, "Hillshade of the Alps at zoom 7 from planet.pmtiles, "
                                     "over a light grey basemap."),
        **styles(cdir, {
            "hillshade": ("Hillshade (default)",
                          "MapLibre hillshade from planet.pmtiles as a raster-dem source."),
            "terrain-3d": ("3D terrain",
                           "MapLibre 3D terrain and hillshade from planet.pmtiles, "
                           "exaggerated 1.5 times."),
            "elevation": ("Elevation colours",
                          "MapLibre colour-relief from planet.pmtiles: a hypsometric "
                          "ramp from sea level to 5,000 m, under the hillshade. Needs a "
                          "MapLibre with the color-relief layer (GL JS 5.6 or later)."),
            "hillshade-all-zooms": (
                "Hillshade at every zoom",
                "MapLibre hillshade from Mapterhorn's tile endpoint, which serves the "
                "planet archive and every subpyramid as one zoom 0 to 18 tileset."),
        }, "hillshade"),
    }
    coll["links"] = [
        *collection_links("terrain", DATA_ACCESS, "Mapterhorn data access page"),
        link("pmtiles", a["url"], PMTILES, "planet.pmtiles (raster, terrarium WebP)",
             **{"pmtiles:layers": ["terrain"]}),
        link("tilejson", TILEJSON, "application/json",
             "Mapterhorn's tile endpoint (TileJSON): every archive as one tileset"),
        link("related", "../coverage/collection.json", "application/json",
             "Mapterhorn source coverage"),
        link("related", "https://source.coop/portolan-mirrors/copernicus-dem", "text/html",
             "Copernicus DEM GLO-30, the global base layer, as COGs (Portolan mirror)"),
        *[link("child", f"./{tname(g)}/catalog.json", "application/json",
               group_title(g, sum(parent_at(upstream.subpyramid_tile(n), 2) == g
                                  for n in names)))
          for g in z2s],
    ]
    write(cdir / "collection.json", coll)
    return coll


# --- coverage -----------------------------------------------------------------

RES_CLASSES = [(0.5, "0.5 m or finer"), (2.5, "1 to 2.5 m"), (10, "5 to 10 m"),
               (math.inf, "20 m or coarser")]
COVERAGE_COLORS = {"0.5 m or finer": "#7B2CBF", "1 to 2.5 m": "#2A9D8F",
                   "5 to 10 m": "#E9C46A", "20 m or coarser": "#BDBDBD"}
ATTRIBUTION_HTML = '<a href="https://mapterhorn.com/attribution">&copy; Mapterhorn</a>'
FOOTPRINT_COLUMNS = [
    ("source", "string", "Mapterhorn's source id; the key of attribution.json and of "
                         "`mapterhorn:sources` on the terrain items."),
    ("name", "string", "The source dataset's name, from attribution.json."),
    ("producer", "string", "Who produced the source dataset, from attribution.json."),
    ("license", "string", "The source's licence as Mapterhorn names it (free text, not SPDX)."),
    ("license_pdf", "string", "Mapterhorn's copy of the source's licence terms."),
    ("website", "string", "The source dataset's own page."),
    ("resolution_m", "double", "The source's resolution in metres, from attribution.json."),
    ("access_year", "int32", "The year Mapterhorn downloaded the source."),
    ("geometry", "binary", "Footprint (WKB, EPSG:4326), from coverage.pmtiles at zoom 6."),
    ("bbox", "struct", "The footprint's bounding box (GeoParquet 1.1 covering)."),
]


def res_class(resolution: float) -> str:
    return next(label for limit, label in RES_CLASSES if resolution <= limit)


LICENCE_FAMILIES = [
    # (label, colour, test on Mapterhorn's free-text licence name). The first
    # match wins. A grouping made by this mirror to draw the map, not a legal
    # reading: the licence PDF of each source governs.
    ("Public domain or zero", "#1B9E77",
     lambda t: re.search(r"public domain|\bcc0\b|cczero|\bzero\b", t)),
    ("Creative Commons Attribution", "#D95F02",
     lambda t: re.search(r"\bcc[ -]by\b|creative commons|attribution \d", t)),
    ("National open licence", "#7570B3",
     lambda t: re.search(r"open (government|licen[cs]e|data)|licence ouverte|datenlizenz|"
                         r"dl-de|opendata|free reuse", t)),
    ("Other terms", "#E7298A", lambda t: True),
]


def licence_family(licence: str) -> str:
    text = licence.lower()
    return next(label for label, _, test in LICENCE_FAMILIES if test(text))


def drawn_sources(state: State) -> dict[str, dict]:
    """The sources the coverage styles can draw: those with a footprint in
    coverage.pmtiles at zoom 6. A source without one is left out of every
    legend and filter."""
    missing = set(state.footprints.get("missing", []))
    return {sid: s for sid, s in state.sources.items() if sid not in missing}


def coverage_layers(state: State, expr: list) -> list[dict]:
    """Fill and outline of the sources with a footprint, less the GLO-30 base.

    The filter lists the sources by id, so a source coverage.pmtiles has only
    at other zooms, or gains before the next sync, is not drawn under a wrong
    class.
    """
    known = sorted(sid for sid in drawn_sources(state) if sid != "glo30")
    not_base = ["in", ["get", "source"], ["literal", known]]
    return [
        {"id": "coverage-fill", "type": "fill", "source": "coverage",
         "source-layer": "coverage", "filter": not_base,
         "paint": {"fill-color": expr, "fill-opacity": 0.6}},
        {"id": "coverage-line", "type": "line", "source": "coverage",
         "source-layer": "coverage", "filter": not_base,
         "paint": {"line-color": "#333333", "line-width": 0.5}},
    ]


def coverage_source() -> dict:
    return {"coverage": {"type": "vector", "url": f"pmtiles://{upstream.COVERAGE}",
                         "attribution": ATTRIBUTION_HTML}}


def licence_style(state: State) -> None:
    """The coverage style coloured by licence family."""
    expr: list = ["match", ["get", "source"]]
    for label, colour, _ in LICENCE_FAMILIES[:-1]:
        members = sorted(sid for sid, s in drawn_sources(state).items()
                         if licence_family(s["license"]) == label)
        if members:
            expr += [members, colour]
    expr.append(LICENCE_FAMILIES[-1][1])
    description = (
        "Source footprints coloured by licence family, grouped by this mirror from "
        "Mapterhorn's licence names: " + "; ".join(f"{c} = {lb}" for lb, c, _ in
                                                    LICENCE_FAMILIES)
        + ". The grouping is a reading aid, not legal advice. Copernicus GLO-30, the base "
          "under every other source, is not drawn.")
    write(CATALOG / "coverage" / "styles" / "licence.json", {
        "version": 8,
        "name": "Mapterhorn source coverage by licence family",
        "metadata": {"description": description, "portolan:description": description},
        "sources": coverage_source(),
        "layers": coverage_layers(state, expr),
    })


def coverage_style(state: State) -> None:
    """The coverage style, coloured by each source's resolution class.

    Generated, so a source Mapterhorn adds is placed in its class by the next
    sync instead of falling to the fallback colour.
    """
    expr: list = ["match", ["get", "source"]]
    for _, label in RES_CLASSES:
        members = sorted(sid for sid, s in drawn_sources(state).items()
                         if res_class(float(s["resolution"])) == label)
        if members:
            expr += [members, COVERAGE_COLORS[label]]
    expr.append(COVERAGE_COLORS["20 m or coarser"])
    description = (
        "Source footprints coloured by the source's resolution class, from "
        "attribution.json: " + "; ".join(f"{COVERAGE_COLORS[lb]} = {lb}"
                                         for _, lb in RES_CLASSES)
        + ". Copernicus GLO-30 (30 m), the base under every other source, is not drawn.")
    style = {
        "version": 8,
        "name": "Mapterhorn source coverage by resolution",
        "metadata": {"description": description, "portolan:description": description},
        "sources": coverage_source(),
        "layers": coverage_layers(state, expr),
    }
    write(CATALOG / "coverage" / "styles" / "default.json", style)


def coverage(state: State) -> dict:
    cdir = CATALOG / "coverage"
    coverage_style(state)
    licence_style(state)
    sig = state.doc["signals"]["coverage"]
    cov = state.doc["coverage"]
    fp = state.footprints
    coll = base_collection(
        "coverage",
        "Mapterhorn source coverage",
        "Where each source dataset of [Mapterhorn](https://mapterhorn.com) Terrain is used. "
        f"`{FOOTPRINTS_FILE}` is a GeoParquet with one footprint per source, joined to its "
        "producer, licence, licence PDF and resolution from Mapterhorn's attribution.json; "
        "this mirror derived it from Mapterhorn's `coverage.pmtiles` (vector, layer "
        "`coverage`, attribute `source`), which is linked in place and drives the map. Use it "
        "to find the licences that apply to an area. Read the [agent guide](AGENTS.md) "
        "before you query.",
        ["terrain", "elevation", "coverage", "attribution", "licence", "footprints",
         "GeoParquet", "PMTiles", "Mapterhorn"],
        fp["bbox"], [sig["last_modified"], sig["last_modified"]],
        ["portolan", "file", "table", "web-map-links", "contacts"])
    coll["updated"] = state.fetched
    coll["mapterhorn:version"] = state.version
    coll["mapterhorn:source_updated"] = sig["last_modified"]
    coll["table:columns"] = [{"name": n, "type": t, "description": d}
                             for n, t, d in FOOTPRINT_COLUMNS]
    coll["table:row_count"] = fp["rows"]
    coll["table:primary_geometry"] = "geometry"
    coll["assets"] = {
        "data": {"href": f"./{FOOTPRINTS_FILE}", "type": PARQUET, "roles": ["data"],
                 "title": "Source footprints (GeoParquet)",
                 "description": "One row per source: footprint and attribution. Derived by "
                                "this mirror from coverage.pmtiles at zoom 6 and "
                                "attribution.json.",
                 "file:size": fp["size"], "file:checksum": fp["checksum"]},
        "coverage-pmtiles": {
            "href": upstream.COVERAGE, "type": PMTILES, "roles": ["source", "visual"],
            "title": "coverage.pmtiles (Mapterhorn)",
            "description": "Mapterhorn's vector tileset of source footprints, "
                           "layer coverage with the attribute source. Linked in place.",
            "file:size": cov["size"], "file:checksum": cov["checksum"]},
        **metadata_assets(state),
        "thumbnail": thumbnail(cdir, "Source footprints over Europe, coloured by resolution "
                                     "class, over a light grey basemap."),
        **styles(cdir, {"default": ("Sources by resolution (default)",
                                    "Footprints from coverage.pmtiles coloured by the "
                                    "source's resolution class. GLO-30 is not drawn."),
                        "licence": ("Sources by licence family",
                                    "Footprints coloured by a licence family this mirror "
                                    "groups Mapterhorn's licence names into (public domain or "
                                    "zero, Creative Commons Attribution, national open "
                                    "licence, other). A reading aid, not legal advice.")},
                 "default"),
    }
    coll["links"] = [
        *collection_links("coverage", COVERAGE_PAGE, "Mapterhorn coverage map"),
        link("pmtiles", upstream.COVERAGE, PMTILES, "coverage.pmtiles",
             **{"pmtiles:layers": ["coverage"]}),
        link("related", "../terrain/collection.json", "application/json", TERRAIN_TITLE),
    ]
    write(cdir / "collection.json", coll)
    return coll


# --- attribution and root -------------------------------------------------------

def cell(text: object) -> str:
    """Upstream text made inert in a Markdown table cell: no pipes, line
    breaks, code fences or HTML comments survive."""
    out = str(text).replace("|", "\\|").replace("\n", " ").replace("\r", " ")
    return out.replace("`", "'").replace("<", "&lt;").replace(">", "&gt;")


def url(text: object) -> str:
    """An upstream URL made safe for a Markdown link: http(s) only (else '#'),
    with the characters Markdown or HTML would read percent-encoded."""
    u = str(text).strip()
    if not re.fullmatch(r"https?://\S+", u):
        return "#"
    for ch, enc in (("(", "%28"), (")", "%29"), ("<", "%3C"), (">", "%3E"), ("`", "%60"),
                    ("[", "%5B"), ("]", "%5D")):
        u = u.replace(ch, enc)
    return u


def attribution_md(state: State) -> None:
    used = {s for srcs in state.coverage.values() for s in srcs}
    missing = set(state.footprints.get("missing", []))
    lines = [
        "# Mapterhorn sources and licences",
        "",
        "Generated by `tools/build_catalog.py` from Mapterhorn's "
        f"[attribution.json]({upstream.ATTRIBUTION}) for release {state.version}. "
        f"Mapterhorn's own page is [mapterhorn.com/attribution]({ATTRIBUTION_PAGE}).",
        "",
        "Mapterhorn adds no licence of its own. Each source keeps its licence, and most require "
        "attribution. Mapterhorn's [FAQ](https://mapterhorn.com/faq) says it aims \"to only "
        "include source datasets that are licensed similar to CC-BY or are less restrictive\" "
        "and to exclude non-commercial and share-alike sources. That is the project's aim, not "
        "a legal review: read the licence PDF of each source you use. A tile at zoom 12 or "
        "coarser can mix several sources. Each terrain item lists the sources that cover it in "
        "`mapterhorn:sources`, and the coverage collection maps the footprint of every source "
        "that coverage.pmtiles has at zoom 6, the zoom this mirror reads.",
        "",
        *([f"coverage.pmtiles has no footprint at zoom 6 for {len(missing)} source(s): "
           + ", ".join(f"`{cell(m)}`" for m in sorted(missing))
           + ". They are in Mapterhorn's attribution list and may be in the tiles, but this "
             "catalog cannot say where, so no item lists them and the coverage collection has "
             "no row for them. Check their licences by hand for any area they might cover."]
          if missing else []),
        "",
        "Resolution is the source's own, in metres, as Mapterhorn lists it. Accessed is the "
        "year Mapterhorn downloaded the source (`access_year`). The high-zoom "
        "column says whether coverage.pmtiles places the source in any subpyramid "
        "(zoom 13 and finer). The footprint column says whether coverage.pmtiles has the "
        "source at zoom 6, the zoom this mirror reads.",
        "",
        "| Source | Name | Producer | Licence | Resolution (m) | Accessed | High-zoom | Footprint | Licence PDF |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for sid in sorted(state.sources):
        s = state.sources[sid]
        lines.append(
            f"| `{cell(sid)}` | [{cell(s['name'])}]({url(s['website'])}) | {cell(s['producer'])} | "
            f"{cell(s['license'])} | {cell(s['resolution'])} | {cell(s.get('access_year', ''))} | "
            f"{'yes' if sid in used else 'no'} | "
            f"{'no' if sid in missing else 'yes'} | [PDF]({url(s['license_pdf'])}) |")
    (CATALOG / "attribution.md").write_text("\n".join(lines) + "\n")


def root(state: State, colls: list[dict]) -> dict:
    doc = {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [EXT["portolan"]],
        "id": "mapterhorn",
        "title": ROOT_TITLE,
        "description": "A Portolan mirror of [Mapterhorn](https://mapterhorn.com) Terrain: "
                       "open global elevation merged from national lidar surveys and "
                       "Copernicus GLO-30, as terrarium-encoded WebP tiles in PMTiles archives "
                       "on Mapterhorn's download server, linked in place. The terrain "
                       "collection catalogs the planet archive and every high-zoom subpyramid, "
                       "with an item index and a decoded elevation overview; the coverage "
                       "collection maps which source is used where. The licence is per source; "
                       "see [attribution.md](attribution.md). Read the "
                       "[agent guide](AGENTS.md) before you query.",
        "updated": state.fetched,
        "links": [
            link("root", "./catalog.json", "application/json", ROOT_TITLE),
            link("self", f"{PUBLIC}/catalog.json", "application/json", ROOT_TITLE),
            md("./README.md", "describedby", "Catalog README"),
            md("./AGENTS.md", "agents", "Catalog agent guide"),
            *licence_links("./"),
            *[link("child", f"./{c['id']}/collection.json", "application/json", c["title"])
              for c in colls],
            *nav("catalog.json"),
            link("icon", "./_assets/icon.png", "image/png",
                 "Catalog icon: hillshade of the Matterhorn massif from Mapterhorn Terrain "
                 "(tools/render_thumbnails.py)"),
        ],
    }
    write(CATALOG / "catalog.json", doc)
    return doc


FACTS = re.compile(r"(<!-- generated:facts -->\n).*?(<!-- /generated:facts -->)", re.S)


def day(stamp: str) -> str:
    return stamp[:10]


def readme_facts(path: Path, text: str) -> None:
    """Replace the generated block of a hand-written README with ``text``."""
    doc = path.read_text()
    if not FACTS.search(doc):
        raise SystemExit(f"{path} has no <!-- generated:facts --> block")
    path.write_text(FACTS.sub(lambda m: m.group(1) + text.strip() + "\n" + m.group(2), doc))


def write_facts(state: State) -> None:
    def zoom(value: object) -> int:
        # Upstream values enter a README: only a plain integer zoom may.
        if type(value) is not int or not 0 <= value <= 30:
            raise SystemExit(f"download_urls.json has a zoom that is not an integer: {value!r}")
        return value

    planet = state.archives["planet.pmtiles"]
    subs = sorted(n for n in state.archives if n != "planet.pmtiles")
    written = sorted(state.heads[n]["last_modified"] for n in subs)
    zooms = sorted({zoom(state.archives[n]["max_zoom"]) for n in subs})
    version = cell(state.version)
    readme_facts(CATALOG / "terrain" / "README.md", (
        f"Release {version}, synced {day(state.fetched)}: `planet.pmtiles` "
        f"(zoom {zoom(planet['min_zoom'])} to {zoom(planet['max_zoom'])}, "
        f"{state.archives['planet.pmtiles']['size'] / 1e9:,.0f} GB, written "
        f"{day(state.heads['planet.pmtiles']['last_modified'])}) and {len(subs)} subpyramids, "
        f"written {day(written[0])} to {day(written[-1])}, with max zooms {zooms[0]} to "
        f"{zooms[-1]}. Mapterhorn does not date its sources' surveys here; each source's "
        "access year is in [attribution.md](../attribution.md). _Generated by "
        "`tools/build_catalog.py`._"))
    fp = state.footprints
    missing = fp.get("missing", [])
    readme_facts(CATALOG / "coverage" / "README.md", (
        f"Release {version}, synced {day(state.fetched)}: {fp['rows']} of the "
        f"{len(state.sources)} sources in `attribution.json` have a footprint, from the "
        f"`coverage.pmtiles` written {day(state.doc['signals']['coverage']['last_modified'])}"
        + (f"; {', '.join(f'`{cell(m)}`' for m in missing)} has none" if missing else "")
        + ". _Generated by `tools/build_catalog.py`._"))


def build(from_published: bool = False) -> State:
    state = load_state(from_published)
    attribution_md(state)
    colls = [terrain(state), coverage(state)]
    root(state, colls)
    write_facts(state)
    print(f"built Mapterhorn {state.version}: {len(state.archives) - 1} subpyramids, "
          f"{len(state.sources)} sources, state fetched {state.fetched}")
    return state


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true",
                    help="build from the state the published catalog was built from")
    build(ap.parse_args().from_published)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
