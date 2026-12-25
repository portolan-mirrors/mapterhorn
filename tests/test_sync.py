#!/usr/bin/env python3
"""Offline checks of the sync's decisions and the build's encodings."""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import sync  # noqa: E402
import upstream  # noqa: E402

failures = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


SIG = {k: {"etag": f"e-{k}", "last_modified": "2026-09-11T14:58:22Z", "size": 1}
       for k in upstream.SIGNALS}

# Change detection
check(sync.signal_changes(None, SIG) == sorted(SIG), "no baseline: every signal moved")
check(sync.signal_changes(SIG, copy.deepcopy(SIG)) == [], "same signals: nothing moved")
moved = copy.deepcopy(SIG)
moved["manifest"]["etag"] = "new"
check(sync.signal_changes(SIG, moved) == ["manifest"], "a new manifest ETag is a change")
moved = copy.deepcopy(SIG)
moved["planet"]["last_modified"] = "2026-12-01T00:00:00Z"
check(sync.signal_changes(SIG, moved) == ["planet"], "a new planet Last-Modified is a change")

# What a change rebuilds
base = {"overview": {"planet_etag": "e-planet"},
        "footprints": {"coverage_etag": "e-coverage", "attribution_checksum": "a"}}
check(not sync.overview_due(base, SIG, False), "same planet: overview kept")
check(sync.overview_due(base, moved | {"planet": {"etag": "x"}}, False), "new planet: overview rebuilt")
check(sync.overview_due(base, SIG, True), "force: overview rebuilt")
check(sync.overview_due(None, SIG, False), "no baseline: overview built")
st = {"signals": SIG, "attribution": {"checksum": "a"}}
check(not sync.footprints_due(base, st, False), "same coverage and attribution: footprints kept")
check(sync.footprints_due(base, dict(st, attribution={"checksum": "b"}), False),
      "new attribution: footprints rebuilt")

# Names and checksums
check(upstream.subpyramid_tile("6-33-22.pmtiles") == (6, 33, 22), "6-33-22.pmtiles parses")
for bad in ("planet.pmtiles", "7-1-1.pmtiles", "6-64-1.pmtiles", "6-1-1.tif", "6-a-1.pmtiles"):
    check(upstream.subpyramid_tile(bad) is None, f"{bad} is not a subpyramid")
check(build_catalog.md5_multihash("4bf586b043f7619d9a9442b43c163f36")
      == "d501104bf586b043f7619d9a9442b43c163f36", "md5 multihash prefix d50110")
try:
    build_catalog.md5_multihash("abc")
    check(False, "a short digest is refused")
except SystemExit:
    check(True, "a short digest is refused")
check(build_catalog.parent_at((6, 33, 22), 4) == (4, 8, 5), "zoom-4 parent of 6-33-22")
check(build_catalog.parent_at((6, 33, 22), 2) == (2, 2, 1), "zoom-2 parent of 6-33-22")
check(build_catalog.res_class(0.25) == "0.5 m or finer" and build_catalog.res_class(30)
      == "20 m or coarser", "resolution classes")

# The state guard
state_path = build_catalog.STATE
if state_path.exists():
    good = json.loads(state_path.read_text())
    check(build_catalog.state_problems(good) == [], "the local state is buildable")
    bad = copy.deepcopy(good)
    bad["heads"].pop("planet.pmtiles")
    check(build_catalog.state_problems(bad) != [], "a state missing a HEAD is refused")
    bad = copy.deepcopy(good)
    bad["overview"]["planet_etag"] = "stale"
    check(build_catalog.state_problems(bad) != [], "an overview of another planet is refused")
    bad = copy.deepcopy(good)
    bad["coverage"]["sources"].pop(next(iter(bad["coverage"]["sources"])))
    check(build_catalog.state_problems(bad) != [], "coverage sources missing a tile are refused")
else:
    check(False, f"no state at {state_path}; build the tree first")

# --- coverage tiles: the buffer is not the tile ----------------------------
import mapbox_vector_tile  # noqa: E402
from shapely.geometry import box  # noqa: E402

tile = mapbox_vector_tile.encode([{"name": "coverage", "features": [
    {"geometry": box(100, 100, 2000, 2000).wkt, "properties": {"source": "inside"}},
    {"geometry": box(4000, 100, 4200, 300).wkt, "properties": {"source": "crossing"}},
    {"geometry": box(4100, 100, 4200, 300).wkt, "properties": {"source": "buffer-only"}},
]}], default_options={"extents": 4096, "quantize_bounds": None, "on_invalid_geometry": None})
found = dict(upstream.tile_polygons(tile))
check(set(found) == {"inside", "crossing"}, "a polygon only in the tile buffer is dropped")
check(found["crossing"].bounds[2] <= 4096, "a polygon crossing the edge is clipped to the tile")

# --- a failed build leaves the local baseline as it was --------------------
import tempfile  # noqa: E402
import make_coverage  # noqa: E402
import make_overview  # noqa: E402
import publish  # noqa: E402

with tempfile.TemporaryDirectory() as t:
    tmp = Path(t)
    saved = (build_catalog.STATE, sync.FOOTPRINTS, upstream.probe, upstream.fetch_state,
             make_overview.build, make_coverage.build, build_catalog.build, sys.argv)
    try:
        build_catalog.STATE = tmp / "state.json"
        sync.FOOTPRINTS = tmp / "sources.parquet"
        sync.FOOTPRINTS.write_bytes(b"x")
        sync.SUMMARY = tmp / "summary.json"
        old = {"signals": SIG, "overview": {"planet_etag": "e-planet"},
               "footprints": {"coverage_etag": "e-coverage", "attribution_checksum": "a"}}
        build_catalog.STATE.write_text(json.dumps(old))
        publish_s3_etag = publish.s3_etag
        publish.s3_etag = lambda path: "e"
        new_sig = copy.deepcopy(SIG)
        new_sig["manifest"]["etag"] = "new"
        upstream.probe = lambda: copy.deepcopy(new_sig)
        upstream.fetch_state = lambda s: {"signals": s, "attribution": {"checksum": "a"},
                                          "manifest": {"doc": {"version": "x"}}}

        make_overview.build = lambda out: {"checksum": "o"}
        make_coverage.build = lambda state, out: {"rows": 0}

        def boom():
            raise RuntimeError("write failed")
        build_catalog.build = boom
        sys.argv = ["sync.py"]
        try:
            sync.main()
            check(False, "a failed build raises")
        except RuntimeError:
            pass
        check(json.loads(build_catalog.STATE.read_text()) == old,
              "a failed build restores the previous local state")
        build_catalog.STATE.unlink()
        try:
            sync.main()
        except RuntimeError:
            pass
        check(not build_catalog.STATE.exists(), "a failed first build leaves no state")
    finally:
        publish.s3_etag = publish_s3_etag
        (build_catalog.STATE, sync.FOOTPRINTS, upstream.probe, upstream.fetch_state,
         make_overview.build, make_coverage.build, build_catalog.build, sys.argv) = saved

# --- the footprints read only the coverage bytes the state records ----------
with tempfile.TemporaryDirectory() as t:
    cached = Path(t) / "coverage.pmtiles"
    cached.write_bytes(b"recorded")
    recorded = upstream.sha256_file(cached)
    fetched = []
    real_download = upstream.download

    def fake_download(url, path, payload=b"newer"):
        fetched.append(url)
        path.write_bytes(payload)
        return upstream.sha256_file(path), len(payload)
    try:
        upstream.download = fake_download
        check(upstream.ensure_coverage(recorded, cached) == cached and fetched == [],
              "a cached archive with the recorded checksum is used as is")
        cached.write_bytes(b"stale")
        try:
            upstream.ensure_coverage(recorded, cached)
            check(False, "a stale archive the server no longer serves is refused")
        except SystemExit:
            check(fetched == [upstream.COVERAGE],
                  "a stale archive is fetched again, and refused when it still differs")
    finally:
        upstream.download = real_download

# --- a forced sync can replace a state from an older generator -------------
import io  # noqa: E402

if state_path.exists():
    older = copy.deepcopy(good)
    older["overview"].pop("s3_etag")
    with tempfile.TemporaryDirectory() as t:
        saved = (build_catalog.STATE, build_catalog.urllib.request.urlopen)
        try:
            build_catalog.STATE = Path(t) / "state.json"
            build_catalog.urllib.request.urlopen = \
                lambda url, timeout=0: io.BytesIO(json.dumps(older).encode())
            try:
                build_catalog.download_published()
                check(False, "a published state without an S3 ETag is refused")
            except SystemExit:
                check(not build_catalog.STATE.exists(),
                      "a published state without an S3 ETag is refused")
            build_catalog.STATE.write_text("{}")
            check(build_catalog.download_published(rebuild=True) == older
                  and build_catalog.STATE.read_text() == "{}",
                  "a forced sync accepts it in memory and leaves the local state alone")
            older.pop("footprints")
            older["overview"] = {}
            check(build_catalog.download_published(rebuild=True) == older,
                  "a forced sync accepts missing or empty derived records")
        finally:
            build_catalog.STATE, build_catalog.urllib.request.urlopen = saved

# --- publish_state: the guard, the dry run, the one upload ------------------
import publish_state  # noqa: E402

if state_path.exists():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        uploads = []

        class FakeClient:
            def upload_file(self, path, bucket, key, **kw):
                uploads.append((path, bucket, key))

        saved = (build_catalog.CATALOG, publish_state.STATE, publish.s3_client,
                 publish.aws_session, sys.argv)
        try:
            build_catalog.CATALOG = tmp
            publish_state.STATE = state_path
            publish.s3_client = lambda session, config: FakeClient()
            publish.aws_session = lambda config: None
            (tmp / "catalog.json").write_text(json.dumps({"updated": "1999-01-01T00:00:00Z"}))
            try:
                publish_state.checked_state(state_path)
                check(False, "a state the root was not built from is refused")
            except SystemExit:
                check(True, "a state the root was not built from is refused")
            (tmp / "catalog.json").write_text(json.dumps({"updated": good["fetched"]}))
            sys.argv = ["publish_state.py"]
            publish_state.main()
            check(uploads == [], "a dry run uploads nothing")
            sys.argv = ["publish_state.py", "--confirm"]
            real_config = publish.load_config
            try:
                publish.load_config = lambda: dict(real_config(), write_prefix="s3://bucket/a/b")
                uploads.clear()
                publish_state.main()
                check(uploads == [(str(state_path), "bucket", "a/b/sync/state.json")],
                      "a confirmed run uploads the state once, to <prefix>/sync/state.json")
                publish.load_config = lambda: dict(real_config(), write_prefix="s3://bucket")
                uploads.clear()
                publish_state.main()
                check(uploads == [(str(state_path), "bucket", "sync/state.json")],
                      "a bucket-only prefix uploads to sync/state.json, no leading slash")
            finally:
                publish.load_config = real_config
        finally:
            (build_catalog.CATALOG, publish_state.STATE, publish.s3_client,
             publish.aws_session, sys.argv) = saved

raise SystemExit(1 if failures else 0)
