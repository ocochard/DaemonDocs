#!/usr/bin/env python3
"""Functions defined in kobj `.m` CODE blocks are real and must verify.

Canary 6 (2026-12-06) failed ch41 (PCI) on Accuracy because the reviewer
was told `null_route_interrupt` and `pcib_null_ari_enabled` do not exist.
Both are defined in the CODE { } block of sys/dev/pci/pcib_if.m; the
shared fact-check grep searched only *.c and *.h.

What is pinned here, against the real ~/freebsd-src tree:
  1. functions defined only in a .m CODE block verify;
  2. an invented function is still reported missing.

Run: `python3 test_kobj_m_functions.py`. Exits non-zero on failure.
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
if not os.path.isfile(os.path.join(src, "sys/dev/pci/pcib_if.m")):
    print(f"SKIP: no FreeBSD tree at {src}")
    sys.exit(0)

real = ["null_route_interrupt", "pcib_null_ari_enabled"]
bogus = ["daemondocs_not_a_function"]
missing = mod._verify_functions(real + bogus, src)
check("1. functions defined in a .m CODE block verify",
      not set(real) & set(missing), str(missing))
check("2. an invented function is still reported", missing == bogus,
      str(missing))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
