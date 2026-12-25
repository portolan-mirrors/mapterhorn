#!/usr/bin/env python3
"""Run every documented query and claim check in the hand-written guides.

The Markdown under catalog/ is the only copy of the queries. Only the guides
in GUIDES are read: generated Markdown (attribution.md, the group folders, the
generated block of a README) carries upstream text and is never executed.

* A fence preceded by ``<!-- doc-query: duckdb -->`` runs in DuckDB (with
  httpfs and spatial) and must return rows. One preceded by
  ``<!-- doc-query: python -->`` runs in a subprocess with this interpreter
  and must exit 0 and print something.
* If the fence is followed by ``Output:`` and a ``text`` fence, the result
  must equal it (cells compared with their padding stripped), so a pasted
  output cannot go stale.
* ``<!-- claim-check: SELECT ... -->`` beside a claim is a DuckDB query for
  rows that contradict the claim. It fails if it returns any.

    python tests/test_doc_queries.py                       # published URLs
    DOCS_BASE=catalog python tests/test_doc_queries.py     # the local tree
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
PUBLIC = "https://data.source.coop/portolan-mirrors/mapterhorn"
LOCAL = os.environ.get("DOCS_BASE")
FENCE = re.compile(r"<!-- doc-query: (duckdb|python) -->\s*```(?:sql|python)\n(.*?)```"
                   r"(?:\s*Output:\s*```text\n(.*?)```)?", re.S)
CLAIM = re.compile(r"<!-- claim-check:\s*(.*?)-->", re.S)
# Greedy: everything from the first opening marker to the last closing one is
# dropped, so text inside a generated block cannot close it early.
GENERATED = re.compile(r"<!-- generated:facts -->.*<!-- /generated:facts -->", re.S)
# The hand-written guides, the only Markdown whose code runs.
GUIDES = ["README.md", "AGENTS.md", "terrain/README.md", "terrain/AGENTS.md",
          "coverage/README.md", "coverage/AGENTS.md"]


def localize(code: str) -> str:
    if not LOCAL:
        return code
    return code.replace(PUBLIC, str((ROOT / LOCAL).resolve()))


def run_sql(code: str) -> str:
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    cols, rows = query(con, code)
    if not rows:
        raise RuntimeError("the query returned no rows")
    return "\n".join([" | ".join(cols)] + [" | ".join(map(str, r)) for r in rows])


def query(con, code: str):
    rows, cols = [], []
    for stmt in (s.strip() for s in code.split(";")):
        if not stmt:
            continue
        rel = con.sql(stmt)
        if rel is not None:
            cols, rows = rel.columns, rel.fetchall()
    return cols, rows


def run_claim(code: str) -> str:
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    _, rows = query(con, code)
    if rows:
        raise RuntimeError(f"{len(rows)} row(s) contradict the claim, e.g. {rows[0]}")
    return "no contradicting rows"


def normal(text: str) -> list[list[str]]:
    return [[c.strip() for c in line.split("|")] for line in text.strip().splitlines()]


def run_python(code: str) -> str:
    env = dict(os.environ)
    env.pop("AWS_PROFILE", None)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=env, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-2000:])
    if not proc.stdout.strip():
        raise RuntimeError("the program printed nothing")
    return proc.stdout.strip()


failures, ran = [], 0
for rel in GUIDES:
    doc = CATALOG / rel
    text = GENERATED.sub("", doc.read_text())
    for i, (lang, code, expected) in enumerate(FENCE.findall(text), 1):
        ran += 1
        where = f"{doc.relative_to(ROOT)} #{i} ({lang})"
        try:
            out = (run_sql if lang == "duckdb" else run_python)(localize(code))
            if expected and normal(out) != normal(expected):
                raise RuntimeError(f"the output differs from the pasted one:\n{out}")
            print(f"ok   {where}\n{out}\n")
        except Exception as exc:  # noqa: BLE001 - every failure is reported
            failures.append(where)
            print(f"FAIL {where}: {exc}\n")
    for i, code in enumerate(CLAIM.findall(text), 1):
        ran += 1
        where = f"{doc.relative_to(ROOT)} claim #{i}"
        try:
            print(f"ok   {where}: {run_claim(localize(code))}")
        except Exception as exc:  # noqa: BLE001 - every failure is reported
            failures.append(where)
            print(f"FAIL {where}: {exc}\n")

if ran == 0:
    failures.append("no documented query found")
print(f"{ran - len(failures)}/{ran} documented queries and claim checks passed")
raise SystemExit(1 if failures else 0)
