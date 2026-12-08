#!/usr/bin/env python3
"""A struct tag that is only forward-declared is real.

ch20 (VNET, improve pass 2026-12-08) kept a banner for `missing structs:
_hack`. sys/net/vnet.h declares `struct _hack;` inside VNET_DEFINE as a
compile-time trick and never defines it; the struct verifier only
accepted definitions.

What is pinned here, against the real ~/freebsd-src tree:
  1. a forward-declared-only tag (`_hack`) is not reported missing;
  2. a defined tag (`thread`) still verifies;
  3. an invented tag is still reported.

Run: `python3 test_struct_forward_decl.py`. Exits non-zero on failure.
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
if not os.path.isfile(os.path.join(src, "sys/net/vnet.h")):
    print(f"SKIP: no FreeBSD tree at {src}")
    sys.exit(0)

missing = mod._verify_structs(["_hack", "thread", "daemondocs_fake_tag"], src)
check("1. forward-declared-only tag verifies", "_hack" not in missing,
      str(missing))
check("2. defined tag still verifies", "thread" not in missing, str(missing))
check("3. invented tag still reported", missing == ["daemondocs_fake_tag"],
      str(missing))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
