#!/usr/bin/env python3
"""source_stats.py must read the logs the current pipeline writes.

Found by the 2026-12-06 audit: its default globs matched no file (logs
moved to /tmp/regen-queue/<label>-ch<N>.log), it split chapters on a
"Generating chapter" line nothing prints any more, and it only counted
keyword calls, missing the positional `read_freebsd_source("...")` form.

What is pinned here:
  1. chapters are split on run_chapter's `  Chapter: <title>` banner, and
     the boxed "## Chapter:" prompt echo does not start a segment;
  2. positional and keyword calls are both counted;
  3. with no arguments it scans $REGEN_DIR/*-ch*.log, not <label>.log.

Run: `python3 test_source_stats.py`. Exits non-zero on failure.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPT = os.path.join(REPO, "source_stats.py")

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


LOG = """
======================================================================
  Chapter: Locking Primitives
  Output:  /src/sys/kern/README_locking.md
│         ## Chapter: Locking Primitives                         │
print(read_freebsd_source(path="sys/kern/kern_mutex.c"))
print(read_freebsd_source('sys/sys/mutex.h'))
print(resolve_c_definition("mtx_lock"))
print(search_books(query="adaptive mutex"))
======================================================================
  Chapter: Virtual Memory
print(directory_map("sys/vm"))
print(explore_tree(path="sys/vm"))
"""

d = tempfile.mkdtemp(prefix="srcstats-")
try:
    with open(os.path.join(d, "fw-ch9.log"), "w") as f:
        f.write(LOG)
    with open(os.path.join(d, "fw.log"), "w") as f:
        f.write('read_freebsd_source(path="must/not/count.c")\n')

    out = subprocess.run(
        [sys.executable, SCRIPT, os.path.join(d, "fw-ch9.log")],
        capture_output=True, text=True, check=True).stdout
    per_ch = out.split("=== Per-chapter tool totals ===", 1)[1]
    check("1. two chapter segments, titled from the banner",
          "Locking Primitives: " in per_ch and "Virtual Memory: " in per_ch
          and per_ch.count("\n  [") == 2, per_ch)
    check("2. positional + keyword reads both counted",
          "read_freebsd_source=2" in per_ch, per_ch)
    check("2. positional resolve, keyword search counted",
          "resolve_c_definition=1" in per_ch and "search_books=1" in per_ch,
          per_ch)
    check("2. positional directory_map counted",
          "directory_map=1" in per_ch, per_ch)

    env = dict(os.environ, REGEN_DIR=d)
    out = subprocess.run([sys.executable, SCRIPT], env=env,
                         capture_output=True, text=True, check=True).stdout
    check("3. default scan finds the chapter log only",
          "across 1 log files" in out and "must/not/count.c" not in out, out)
finally:
    shutil.rmtree(d, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
