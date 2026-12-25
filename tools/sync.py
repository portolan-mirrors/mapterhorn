"""Detect a new Mapterhorn release and rebuild the catalog from it.

One run:

1. Load the state the published catalog was built from (``--from-published``,
   as CI does: ``sync/state.json`` in the bucket), or the local
   ``work/state/state.json``.
2. Probe: one HEAD request each to download_urls.json, attribution.json,
   mirrorstatus.json, planet.pmtiles and coverage.pmtiles. When every ETag,
   Last-Modified and size equals the state's, stop: nothing changed.
3. Otherwise read the new state (tools/upstream.py fetch_state: the three
   JSON documents, a HEAD of every archive, the coverage sources per
   subpyramid, and one sha256 pass over coverage.pmtiles).
4. Rebuild the elevation overview only if planet.pmtiles changed, and the
   footprints only if coverage.pmtiles or attribution.json changed. Otherwise
   the published files and their recorded checksums are kept.
5. Probe again, and stop without writing anything if the server moved while
   the run read it: the next run retries.
6. Write the state and rebuild the tree.

It writes ``changed=true|false`` to ``$GITHUB_OUTPUT`` and a summary to
``work/sync/summary.json``. It never uploads: tools/publish.py and then
tools/publish_state.py do that.

    python tools/sync.py                    # local state
    python tools/sync.py --from-published   # CI
    python tools/sync.py --force            # rebuild everything
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import make_coverage  # noqa: E402
import make_overview  # noqa: E402
import publish  # noqa: E402
import upstream  # noqa: E402

SUMMARY = ROOT / "work" / "sync" / "summary.json"
OVERVIEW = build_catalog.CATALOG / "terrain" / build_catalog.OVERVIEW_FILE
FOOTPRINTS = build_catalog.CATALOG / "coverage" / build_catalog.FOOTPRINTS_FILE


def signal_changes(old: dict | None, new: dict) -> list[str]:
    """The signal names whose ETag, Last-Modified or size moved."""
    if not old:
        return sorted(new)
    return sorted(k for k in new if old.get(k) != new[k])


def overview_due(baseline: dict | None, signals: dict, force: bool) -> bool:
    return force or not baseline or \
        baseline.get("overview", {}).get("planet_etag") != signals["planet"]["etag"]


def footprints_due(baseline: dict | None, state: dict, force: bool) -> bool:
    if force or not baseline:
        return True
    old = baseline.get("footprints", {})
    return (old.get("coverage_etag") != state["signals"]["coverage"]["etag"]
            or old.get("attribution_checksum") != state["attribution"]["checksum"])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true")
    ap.add_argument("--force", action="store_true", help="rebuild even if nothing changed")
    args = ap.parse_args()

    if args.from_published:
        # A forced sync keeps the published baseline in memory: it rebuilds
        # everything, and the local state changes only once that succeeds.
        found = build_catalog.download_published(missing_ok=True, rebuild=args.force)
        print(f"published baseline: {'sync/state.json' if found else 'none'}")
        baseline = found if args.force else (
            json.loads(build_catalog.STATE.read_text()) if build_catalog.STATE.exists() else None)
    else:
        baseline = (json.loads(build_catalog.STATE.read_text())
                    if build_catalog.STATE.exists() else None)
    signals = upstream.probe()
    moved = signal_changes(baseline and baseline.get("signals"), signals)
    print(f"signals that moved: {moved or 'none'}")
    summary = {"changed": False, "moved": moved, "rebuilt": []}
    if moved or args.force:
        state = upstream.fetch_state(signals)
        if overview_due(baseline, signals, args.force):
            record = make_overview.build(OVERVIEW)
            state["overview"] = dict(record, planet_etag=signals["planet"]["etag"],
                                     s3_etag=publish.s3_etag(OVERVIEW))
            summary["rebuilt"].append("overview")
        else:
            state["overview"] = baseline["overview"]
        if footprints_due(baseline, state, args.force):
            record = make_coverage.build(state, FOOTPRINTS)
            record.update(size=FOOTPRINTS.stat().st_size, s3_etag=publish.s3_etag(FOOTPRINTS),
                          checksum=build_catalog.sha256_file(FOOTPRINTS),
                          coverage_etag=signals["coverage"]["etag"],
                          attribution_checksum=state["attribution"]["checksum"])
            state["footprints"] = record
            summary["rebuilt"].append("footprints")
        else:
            state["footprints"] = baseline["footprints"]
        again = upstream.probe()
        if again != signals:
            raise SystemExit("the download server changed during the run "
                             f"({signal_changes(signals, again)}); the next run retries")
        # The new state becomes the local baseline only once the tree built
        # from it is complete; a failed build restores the old one, so the
        # next run sees the change again and retries.
        previous = build_catalog.STATE.read_bytes() if build_catalog.STATE.exists() else None
        upstream.write_json(build_catalog.STATE, state)
        try:
            build_catalog.build()
        except BaseException:
            if previous is None:
                build_catalog.STATE.unlink(missing_ok=True)
            else:
                build_catalog.STATE.write_bytes(previous)
            raise
        summary.update(changed=True, version=state["manifest"]["doc"]["version"])
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=1) + "\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"changed={'true' if summary['changed'] else 'false'}\n")
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
