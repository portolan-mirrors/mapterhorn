#!/usr/bin/env python3
"""tools/preflight.py refuses an incomplete or inconsistent tree.

Runs on a copy of the built catalog/ (without the large derived files) and
damages it one way at a time: a removed item, a removed subcatalog, a Feature
whose id disagrees with its file, and a derived file that is absent while the
published state describes another one.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import preflight  # noqa: E402

failures = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


state = json.loads(build_catalog.STATE.read_text())
published = {"overview": state["overview"], "footprints": state["footprints"]}
# The served objects are checked with a HEAD request; here, a fake server
# that serves what the state records unless SERVED says otherwise.
SERVED = {}
preflight.served_matches = lambda url, record: SERVED.get(url.rsplit("/", 1)[-1], True)
skip = shutil.ignore_patterns("elevation-z6.tif", "sources.parquet")


def fresh(tmp: Path) -> Path:
    base = tmp / "catalog"
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(build_catalog.CATALOG, base, ignore=skip)
    return base


def found(base: Path, pub=published) -> list[str]:
    return preflight.problems(base, build_catalog.STATE, published=pub)


with tempfile.TemporaryDirectory() as t:
    tmp = Path(t)
    base = fresh(tmp)
    check(found(base) == [], "the built tree passes, its derived files published")

    item = next((base / "terrain").rglob("6-*-*.json"))
    item.unlink()
    check(any("missing" in p for p in found(base)), "a removed item is refused")

    base = fresh(tmp)
    group = next(p for p in (base / "terrain").iterdir() if p.is_dir() and p.name[0] == "2")
    shutil.rmtree(group)
    check(any("missing" in p for p in found(base)), "a removed subcatalog is refused")

    base = fresh(tmp)
    item = next((base / "terrain").rglob("6-*-*.json"))
    doc = json.loads(item.read_text())
    doc["id"] = "6-0-0-wrong"
    item.write_text(json.dumps(doc))
    check(any("holds the Feature" in p for p in found(base)), "a mismatched Feature id is refused")

    base = fresh(tmp)
    item = next((base / "terrain").rglob("6-*-*.json"))
    item.write_text(json.dumps({"id": item.stem}))
    check(any("not a STAC Item" in p for p in found(base)), "an id-only object is refused")

    base = fresh(tmp)
    coll = base / "coverage" / "collection.json"
    doc = json.loads(coll.read_text())
    doc["assets"]["data"]["href"] = "./renamed.parquet"
    coll.write_text(json.dumps(doc))
    check(any("must be at ./sources.parquet" in p for p in found(base)),
          "a derived file moved to a new path is refused")
    doc["assets"]["data"]["href"] = build_catalog.PUBLIC + "/coverage/renamed.parquet"
    coll.write_text(json.dumps(doc))
    check(any("must be at ./sources.parquet" in p for p in found(base)),
          "a derived file moved to an absolute URL is refused")

    doc = json.loads(coll.read_text())
    doc["assets"]["moved"] = doc["assets"].pop("data")
    coll.write_text(json.dumps(doc))
    check(any("no data asset" in p for p in found(base)),
          "a derived asset under another key is refused")

    base = fresh(tmp)
    coll = base / "coverage" / "collection.json"
    doc = json.loads(coll.read_text())
    doc["assets"]["data"]["file:size"] += 1
    coll.write_text(json.dumps(doc))
    check(any("sources.parquet is absent" in p for p in found(base)),
          "an absent derived file with a wrong declared size is refused")

    base = fresh(tmp)
    check(any("elevation-z6.tif is absent" in p for p in found(base, None)),
          "an absent overview with no published state is refused")
    other = json.loads(json.dumps(published))
    other["footprints"]["checksum"] = "1220" + "0" * 64
    check(any("sources.parquet is absent" in p for p in found(base, other)),
          "an absent footprints file the published state does not describe is refused")
    SERVED["elevation-z6.tif"] = False
    check(any("elevation-z6.tif is absent" in p for p in found(base)),
          "an absent overview whose served object differs from the state is refused")
    SERVED.clear()

if failures:
    raise SystemExit(1)
print("OK: preflight refuses incomplete trees")
