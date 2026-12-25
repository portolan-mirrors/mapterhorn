#!/usr/bin/env python3
"""Upload the state the published catalog was built from.

Writes work/state/state.json to <write_prefix>/sync/state.json, beside the
catalog. tools/sync.py compares the next probe with it, and
tools/build_catalog.py --from-published rebuilds the tree from it. Run it
only after tools/publish.py --confirm succeeded: the state must never get
ahead of the published catalog, or the next sync would see no change and
skip a republish.

Run: python tools/publish_state.py [--via-proxy] --confirm
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import build_catalog
import publish

STATE = build_catalog.STATE


def checked_state(path: Path = STATE) -> Path:
    """The state file, after it is shown to be the one the tree was built from."""
    if not path.exists():
        sys.exit(f"missing {path}; run tools/sync.py first")
    state = json.loads(path.read_text())
    problems = build_catalog.state_problems(state)
    if problems:
        sys.exit(f"{path} is unusable: " + "; ".join(problems))
    root = json.loads((build_catalog.CATALOG / "catalog.json").read_text())
    if root.get("updated") != state["fetched"]:
        sys.exit("catalog/catalog.json was not built from this state; rebuild and publish first")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually upload")
    parser.add_argument("--via-proxy", action="store_true",
                        help="write through data.source.coop (see publish.py)")
    args = parser.parse_args()
    config = publish.load_config()
    if args.via_proxy:
        config = publish.via_proxy(config)
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    path = checked_state(STATE)
    key = f"{prefix}/sync/state.json" if prefix else "sync/state.json"
    print(f"  {'upload' if args.confirm else 'would upload'}  s3://{bucket}/{key}")
    if not args.confirm:
        print("dry run. re-run with --confirm to upload.")
        return 0
    client = publish.s3_client(publish.aws_session(config), config)
    client.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": "application/json"})
    print("uploaded sync/state.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
