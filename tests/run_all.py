#!/usr/bin/env python3
"""Run every offline gate. Exit non-zero if any fails.

The documented queries need the network and the published files, so they run
in their own step (tests/test_doc_queries.py), not here.

    python3 tests/run_all.py
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

TESTS = [
    "test_links.py",
    "test_publish.py",
    "test_sync.py",
    "test_generated.py",
    "test_preflight.py",
    "test_overview.py",
    "test_stac_valid.py",
    "test_conformance.py",
]

failed = []
for name in TESTS:
    print(f"\n=== {name} " + "=" * (60 - len(name)), flush=True)
    if subprocess.run([sys.executable, str(HERE / name)]).returncode != 0:
        failed.append(name)

print()
if failed:
    print("FAILED: " + ", ".join(failed))
    raise SystemExit(1)
print("all gates passed")
