#!/usr/bin/env python3
"""build_navigation must not link to chapters that have not been generated.

chapters.yaml lists a chapter before its README exists (the PCI, ACPI and
LinuxKPI chapters were added on 2026-12-06 and generated later). Before
this fix every sidebar and See Also linked them anyway: `--nav-only` would
have put dead links into each related chapter that had already shipped.

What is pinned here:
  1. sidebar Related and All chapters skip a missing chapter;
  2. the See Also injection skips it too;
  3. a See Also link to it left by an earlier nav run is stripped;
  4. the Up breadcrumb skips a missing ancestor chapter;
  5. once the missing README exists, the links come back.

Run: `python3 test_nav_missing_chapters.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import shutil
import sys
import tempfile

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


CHAPTERS = [
    {"title": "Kernel Core", "output_file": "sys/README.md",
     "related": ["Locking", "PCI"]},
    {"title": "Locking", "output_file": "sys/kern/README_locking.md",
     "related": ["Kernel Core", "PCI"]},
    {"title": "PCI", "output_file": "sys/dev/pci/README.md",
     "related": ["Locking"]},
]

# The stale line is what an earlier nav run inserted when PCI was linked
# unconditionally; it must be stripped, not kept.
LOCKING = (
    "# Locking\n\n"
    "## Quick Summary\n\nMutexes.\n\n"
    "## See Also\n"
    "- [PCI](../dev/pci/README.md)\n"
    "- `sys/kern/kern_mutex.c`\n"
)
CORE = "# Kernel Core\n\n## Quick Summary\n\nThe kernel.\n\n## See Also\n"


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(root, rel):
    with open(os.path.join(root, rel)) as f:
        return f.read()


root = tempfile.mkdtemp(prefix="nav-missing-")
saved_root = mod.SRC_ROOT
mod.SRC_ROOT = root
try:
    write(root, "sys/README.md", CORE)
    write(root, "sys/kern/README_locking.md", LOCKING)
    mod.build_navigation(CHAPTERS)
    locking = read(root, "sys/kern/README_locking.md")
    core = read(root, "sys/README.md")

    check("1. no link to the missing PCI chapter anywhere in Locking",
          "dev/pci/README.md" not in locking, locking)
    check("1. no link to the missing PCI chapter anywhere in Kernel Core",
          "dev/pci/README.md" not in core, core)
    check("2. existing related chapter still linked in See Also",
          "- [Kernel Core](../README.md)" in locking, locking)
    check("3. writer's own See Also content kept",
          "`sys/kern/kern_mutex.c`" in locking, locking)
    check("4. Up breadcrumb links the existing ancestor",
          "**Up:** [Kernel Core](../README.md)" in locking, locking)

    # Ancestor missing: Locking must lose its Up breadcrumb.
    os.remove(os.path.join(root, "sys/README.md"))
    write(root, "sys/kern/README_locking.md", LOCKING)
    mod.build_navigation(CHAPTERS)
    locking = read(root, "sys/kern/README_locking.md")
    check("4. no Up breadcrumb to a missing ancestor",
          "**Up:**" not in locking and "../README.md" not in locking,
          locking)

    # Generate PCI: the links must appear.
    write(root, "sys/README.md", CORE)
    write(root, "sys/dev/pci/README.md",
          "# PCI\n\n## Quick Summary\n\nBuses.\n\n## See Also\n")
    mod.build_navigation(CHAPTERS)
    locking = read(root, "sys/kern/README_locking.md")
    check("5. PCI linked in See Also once its README exists",
          "- [PCI](../dev/pci/README.md)" in locking, locking)
    check("5. PCI link appears exactly once in See Also",
          locking.count("- [PCI](../dev/pci/README.md)") == 1, locking)
finally:
    mod.SRC_ROOT = saved_root
    shutil.rmtree(root, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
