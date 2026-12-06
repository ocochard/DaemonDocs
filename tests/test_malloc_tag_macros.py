#!/usr/bin/env python3
"""`M_FOO` that is a real #define must not be reported as a missing malloc tag.

Canary 5 (2026-12-06) failed ch36 (mbuf) on Accuracy because the reviewer
was handed M_EXTPG, M_COPYFLAGS, M_PROTOFLAGS and M_PROTO11 as "missing
tags": the malloc-tag extractor collects every backticked `M_FOO`, and its
hand-kept ignore list (26 names) cannot cover the ~8.8k `#define M_*`
macros in sys/.

What is pinned here, against the real ~/freebsd-src tree:
  1. real mbuf flag macros outside the ignore list are not reported;
  2. real malloc tags (MALLOC_DEFINE) still verify;
  3. an invented tag is still reported missing.

Run: `python3 test_malloc_tag_macros.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location(
    "gendoc", os.path.join(REPO, "generate-doc.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


src = mod.SRC_ROOT
if not os.path.isfile(os.path.join(src, "sys/sys/mbuf.h")):
    print(f"SKIP: no FreeBSD tree at {src}")
    sys.exit(0)

flags = ["M_EXTPG", "M_COPYFLAGS", "M_PROTOFLAGS", "M_PROTO11"]
real_tags = ["M_DEVBUF", "M_TEMP"]
bogus = ["M_DAEMONDOCS_NOT_A_TAG"]
missing = mod._verify_malloc_tags(flags + real_tags + bogus, src)
check("1. real mbuf flag macros are not reported",
      not set(flags) & set(missing), str(missing))
check("2. real malloc tags verify", not set(real_tags) & set(missing),
      str(missing))
check("3. an invented tag is still reported", missing == bogus, str(missing))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
