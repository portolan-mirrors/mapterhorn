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

raise SystemExit(1 if failures else 0)
