#!/usr/bin/env python3
"""Right-but-unverifiable path claims must not be reported as missing.

Full regen 2026-12-07: each class below cost chapters a banner, and in ch4
fact-fix "corrected" real tools/build/ directories out of the prose.

What is pinned here, against the real ~/freebsd-src tree:
  1. placeholders (`FOO/BAR`, option `FOO`) are not flagged;
  2. bare `machine` (the include alias) is not flagged;
  3. GEOM provider names (`part/da0p2`, `label/gpt/da0p2`) are not flagged;
  4. freebsd-doc sources (`books/.../_index.adoc`) are not flagged;
  5. a bare file name that exists somewhere (`README`) is not flagged; a
     bare directory name (`cross-build`) is accepted only with
     bare_dirs_relative (subdirectory chapters), never for the root chapter;
  6. true catches from the same run are still reported.

Run: `python3 test_path_claim_exemptions.py`. Exits non-zero on failure.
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
if not os.path.isdir(os.path.join(src, "tools/build/cross-build")):
    print(f"SKIP: no FreeBSD tree at {src}")
    sys.exit(0)


def missing(paths, rel=False):
    return [m.split(" → ")[0] for m in
            mod._verify_file_paths(paths, src, bare_dirs_relative=rel)]


check("1. placeholder path", missing(["FOO/BAR"]) == [])
check("1. placeholder option", mod._verify_kernel_options(["FOO"], src) == [])
check("2. bare machine alias", missing(["machine"]) == [])
check("3. GEOM provider names",
      missing(["part/da0p2", "label/gpt/da0p2", "mirror/gpt/da0s1b"]) == [])
if os.path.isdir(mod.FREEBSD_DOC):
    check("4. freebsd-doc source",
          missing(["books/arch-handbook/vm/_index.adoc"]) == [])
check("5. bare file name", missing(["README", "Kyuafile"]) == [])
check("5. bare dir, subdirectory chapter", missing(["cross-build"], True) == [])
check("5. bare dir, root chapter stays strict",
      missing(["cross-build"], False) == ["cross-build"])
tp = ["sys/vm/default_pager.c", "sys/dev/igb", "sys/geom/ccd", "gnu/lib",
      "sys/net/if_mbuf.c", "daemondocs_fake_dir", "label/fake.c"]
check("6. true catches still reported", sorted(missing(tp, True)) == sorted(tp),
      str(missing(tp, True)))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
