"""Compare every tracked, publishable catalog file with its published copy.

The tracked files are the ones `git ls-files catalog/` lists, less the
dotfiles tools/publish.py never uploads. A missing or different published
copy is reported; the exit code is 1 if any. Used by the sync's verify job
and by the weekly docs check.

    python tools/compare_published.py
"""
from __future__ import annotations

import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from build_catalog import PUBLIC  # noqa: E402


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "catalog/"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout.split()
    return [p for p in out if not any(part.startswith(".") for part in Path(p).parts)]


def main() -> int:
    files = tracked()
    if not files:
        sys.exit("git lists no file under catalog/")
    stale = []
    for path in files:
        rel = path.removeprefix("catalog/")
        try:
            published = urllib.request.urlopen(f"{PUBLIC}/{rel}", timeout=60).read()
        except urllib.error.HTTPError as exc:
            stale.append(f"{rel}: HTTP {exc.code}")
            continue
        if published != (ROOT / path).read_bytes():
            stale.append(f"{rel}: the published copy differs from main")
    for line in stale:
        print(f"FAIL {line}")
    print(f"{len(files) - len(stale)}/{len(files)} published copies equal main")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
