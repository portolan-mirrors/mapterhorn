#!/usr/bin/env python3
"""Run every documented query in the published guides; fail on an error or an
empty result.

The Markdown under catalog/ is the only copy of the queries. A fence preceded
by ``<!-- doc-query: duckdb -->`` runs in DuckDB (with httpfs and spatial) and
must return rows. One preceded by ``<!-- doc-query: python -->`` runs in a
subprocess with this interpreter and must exit 0 and print something. Each
result is printed, so its output can be pasted under the query.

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
FENCE = re.compile(r"<!-- doc-query: (duckdb|python) -->\s*```(?:sql|python)\n(.*?)```", re.S)


def localize(code: str) -> str:
    if not LOCAL:
        return code
    return code.replace(PUBLIC, str((ROOT / LOCAL).resolve()))


def run_sql(code: str) -> str:
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs;")
    rows, cols = [], []
    for stmt in (s.strip() for s in code.split(";")):
        if not stmt:
            continue
        rel = con.sql(stmt)
        if rel is not None:
            cols, rows = rel.columns, rel.fetchall()
    if not rows:
        raise RuntimeError("the query returned no rows")
    return "\n".join([" | ".join(cols)] + [" | ".join(map(str, r)) for r in rows])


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
for doc in sorted(CATALOG.rglob("*.md")):
    if any(part[0].isdigit() for part in doc.relative_to(CATALOG).parts[:-1]):
        continue  # generated group folders carry no queries
    for i, (lang, code) in enumerate(FENCE.findall(doc.read_text()), 1):
        ran += 1
        where = f"{doc.relative_to(ROOT)} #{i} ({lang})"
        try:
            out = (run_sql if lang == "duckdb" else run_python)(localize(code))
            print(f"ok   {where}\n{out}\n")
        except Exception as exc:  # noqa: BLE001 - every failure is reported
            failures.append(where)
            print(f"FAIL {where}: {exc}\n")

if ran == 0:
    failures.append("no documented query found")
print(f"{ran - len(failures)}/{ran} documented queries passed")
raise SystemExit(1 if failures else 0)
