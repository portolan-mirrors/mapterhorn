"""Read what Mapterhorn publishes on its download server.

Mapterhorn (https://mapterhorn.com) serves its terrain release from
https://download.mapterhorn.com/:

* ``download_urls.json``: the release version and every PMTiles archive, with
  its size, md5sum, bounds and zoom range;
* ``attribution.json``: every source dataset, with its licence, producer and
  licence PDF;
* ``mirrorstatus.json``: which archives each listed mirror holds;
* ``planet.pmtiles`` (zoom 0 to 12), the ``6-<x>-<y>.pmtiles`` subpyramids
  (zoom 13 and up), and ``coverage.pmtiles``, the source footprints.

``probe()`` is the cheap change signal: one HEAD request per file in
``SIGNALS``. ``fetch_state()`` reads everything the catalog is built from. It
is run only when the probe moved, and it never downloads an archive except
``coverage.pmtiles`` (about 340 MB), whose sha256 nobody publishes.

Nothing here writes to the catalog. tools/build_catalog.py turns a state into
the tree; tools/sync.py decides when to fetch one.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

BASE = "https://download.mapterhorn.com"
MANIFEST = f"{BASE}/download_urls.json"
ATTRIBUTION = f"{BASE}/attribution.json"
MIRRORS = f"{BASE}/mirrorstatus.json"
PLANET = f"{BASE}/planet.pmtiles"
COVERAGE = f"{BASE}/coverage.pmtiles"
# The files whose ETag and Last-Modified decide whether anything changed. A
# rebuilt subpyramid changes its md5sum in the manifest, so the manifest's own
# ETag moves with it.
SIGNALS = {"manifest": MANIFEST, "attribution": ATTRIBUTION, "mirrors": MIRRORS,
           "planet": PLANET, "coverage": COVERAGE}
USER_AGENT = "portolan-mirrors-mapterhorn-sync (+https://github.com/portolan-mirrors/mapterhorn)"
# Be gentle with a volunteer-run server: a few requests at a time.
WORKERS = 6
# The zoom of the subpyramid tiles: 6-<x>-<y>.pmtiles covers one zoom-6 tile.
SUBPYRAMID_ZOOM = 6
STATE_SCHEMA = 1


def _request(url: str, method: str = "GET", headers: dict | None = None,
             attempts: int = 5):
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    for attempt in range(1, attempts + 1):
        try:
            return urllib.request.urlopen(
                urllib.request.Request(url, method=method, headers=hdrs), timeout=120)
        except Exception:  # noqa: BLE001 - retried, then raised
            if attempt == attempts:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def http_time(value: str | None) -> str | None:
    """An HTTP date as an ISO 8601 UTC timestamp with whole seconds."""
    if not value:
        return None
    return parsedate_to_datetime(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def head(url: str) -> dict:
    """ETag, Last-Modified (ISO) and size of one URL."""
    with _request(url, "HEAD") as resp:
        h = resp.headers
        return {"etag": (h.get("ETag") or "").strip('"') or None,
                "last_modified": http_time(h.get("Last-Modified")),
                "size": int(h["Content-Length"]) if h.get("Content-Length") else None}


def probe() -> dict:
    """The change signal: HEAD of each file in SIGNALS, in a fixed order."""
    return {name: head(url) for name, url in SIGNALS.items()}


def get_json(url: str) -> tuple[object, str]:
    """The parsed document and the sha256 multihash of its bytes."""
    with _request(url) as resp:
        body = resp.read()
    return json.loads(body), "1220" + hashlib.sha256(body).hexdigest()


def sha256_url(url: str) -> tuple[str, int]:
    """Stream a URL once: its sha256 multihash and byte count."""
    digest, size = hashlib.sha256(), 0
    with _request(url) as resp:
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return "1220" + digest.hexdigest(), size


def subpyramid_tile(name: str) -> tuple[int, int, int] | None:
    """(6, x, y) for ``6-x-y.pmtiles``, None for any other name."""
    stem = name.removesuffix(".pmtiles")
    parts = stem.split("-")
    if stem == name or len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    z, x, y = (int(p) for p in parts)
    if z != SUBPYRAMID_ZOOM or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return None
    return z, x, y


class _RangeReader:
    """Byte-range reads of one remote file, for the pmtiles reader."""

    def __init__(self, url: str):
        self.url = url

    def __call__(self, offset: int, length: int) -> bytes:
        with _request(self.url, headers={"Range": f"bytes={offset}-{offset + length - 1}"}) as resp:
            if resp.status != 206:
                raise RuntimeError(f"{self.url}: expected 206 to a range request, got {resp.status}")
            return resp.read()


def coverage_sources(tiles: list[tuple[int, int, int]]) -> dict[str, list[str]]:
    """The source ids in coverage.pmtiles' ``coverage`` layer, per zoom-6 tile.

    Read from the zoom-6 tile with the same address as each subpyramid, which
    holds every source polygon that reaches into it at that zoom's
    simplification. Keys are ``z-x-y``.
    """
    import mapbox_vector_tile
    from pmtiles.reader import Reader

    reader = Reader(_RangeReader(COVERAGE))
    reader.header()  # fail fast on a bad archive, before the pool starts

    def one(tile):
        data = reader.get(*tile)
        if not data:
            return tile, []
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        layers = mapbox_vector_tile.decode(data)
        found = {f["properties"].get("source") for f in layers.get("coverage", {}).get("features", [])}
        return tile, sorted(s for s in found if isinstance(s, str))

    with ThreadPoolExecutor(WORKERS) as pool:
        return {f"{z}-{x}-{y}": srcs for (z, x, y), srcs in pool.map(one, tiles)}


def fetch_state(signals: dict | None = None) -> dict:
    """Everything the catalog is built from, read now.

    Refuses a release that is not self-consistent: an archive the manifest
    lists that the server does not serve at the listed size, a manifest
    without the planet archive, or one whose version is missing.
    """
    signals = signals or probe()
    manifest, manifest_sha = get_json(MANIFEST)
    attribution, attribution_sha = get_json(ATTRIBUTION)
    mirrors, mirrors_sha = get_json(MIRRORS)
    if not isinstance(manifest, dict) or not manifest.get("version"):
        raise SystemExit("download_urls.json carries no version")
    items = manifest.get("items") or []
    names = [i["name"] for i in items]
    if "planet.pmtiles" not in names:
        raise SystemExit("download_urls.json lists no planet.pmtiles")
    if len(set(names)) != len(names):
        raise SystemExit("download_urls.json lists an archive twice")
    unknown = [n for n in names if n != "planet.pmtiles" and subpyramid_tile(n) is None]
    if unknown:
        raise SystemExit(f"download_urls.json lists archives this mirror cannot place: {unknown[:5]}")
    for i in items:
        if i["url"] != f"{BASE}/{i['name']}":
            raise SystemExit(f"{i['name']}: unexpected url {i['url']}")
    with ThreadPoolExecutor(WORKERS) as pool:
        heads = dict(zip(names, pool.map(head, [i["url"] for i in items])))
    wrong = [n for n in names if heads[n]["size"] != next(i["size"] for i in items if i["name"] == n)]
    if wrong:
        raise SystemExit(f"the server's sizes disagree with download_urls.json for {len(wrong)} "
                         f"archive(s), e.g. {wrong[:3]}; the release is probably still uploading")
    tiles = [subpyramid_tile(n) for n in names if n != "planet.pmtiles"]
    coverage_sha, coverage_size = sha256_url(COVERAGE)
    if coverage_size != signals["coverage"]["size"]:
        raise SystemExit("coverage.pmtiles changed while it was being read; retry")
    return {
        "schema": STATE_SCHEMA,
        "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "signals": signals,
        "manifest": {"checksum": manifest_sha, "doc": manifest},
        "attribution": {"checksum": attribution_sha, "doc": attribution},
        "mirrors": {"checksum": mirrors_sha, "doc": mirrors},
        "coverage": {"checksum": coverage_sha, "size": coverage_size,
                     "sources": coverage_sources([t for t in tiles if t])},
        "heads": heads,
    }


def write_json(path: Path, doc: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
